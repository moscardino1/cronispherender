"""One protected Hot send from the exact ordinary preview stored on Render."""
import base64
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

from tools.manual_reel import Held
from tools.manual_reel_stage import binding, require_run_id
from tools.publishing_window import CUTOFF, TZ, in_window
from tools.tech_history_state import HistoryLedger

ROUTE = '/api/one-reel-pilot'
AUDIENCE = 'cronisphere-render-one-reel-pilot'
WORKFLOW = '.github/workflows/send-one-reel-pilot.yml'
ENVIRONMENT = 'cronisphere-reel-first-send'
APPROVAL_PATH = '/contents/manual-reel-pilot/first-approval.json'
STATE_PATH = '/contents/manual-reel-pilot/first-send.json'


def approval(run_id, *, now=None):
    """No default, no wildcard, one local date and one bounded window."""
    require_run_id(run_id)
    now = (now or datetime.now(TZ)).astimezone(TZ)
    if os.getenv('CRONISPHERE_FIRST_REEL_ENABLED') != '1':
        raise Held('pilot_not_armed_for_exact_preview')
    scope = FirstSend().read_approval()
    try:
        if not isinstance(scope, dict) or set(scope) != {'run_id', 'slot', 'date', 'manifest_sha256', 'expires_at'}:
            raise ValueError
        stamp = datetime.fromisoformat(scope['expires_at'])
        if stamp.tzinfo is None:
            raise ValueError
        expiry = stamp.astimezone(TZ)
        if (expiry.time() > CUTOFF
                or scope['run_id'] != run_id or scope['slot'] != 'hot'
                or scope['date'] != now.date().isoformat() or expiry.date() != now.date()
                or not now < expiry <= now + timedelta(hours=2)
                or not in_window(now) or not re.fullmatch(r'[0-9a-f]{64}', scope['manifest_sha256'])):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise Held('pilot_not_armed_for_exact_preview') from None
    return scope


def manifest_digest(manifest):
    return sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def require_exact(folder, run_id, *, now=None):
    scope = approval(run_id, now=now)
    actual = binding(folder, scope['date'], 'hot', run_id)
    if manifest_digest(actual) != scope['manifest_sha256']:
        raise Held('pilot_export_differs_from_approved_preview')
    return scope


def restore_preview(run_id, folder):
    scope = approval(run_id)
    restore_bound_archive(run_id, folder, scope)
    return require_exact(folder, run_id)


def restore_bound_archive(run_id, folder, scope):
    from tools import render_reel_preview as preview

    require_run_id(run_id)
    path = preview.STORAGE / f'{run_id}.zip'
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= preview.MAX_UPLOAD:
        raise Held('pilot_private_preview_unavailable')
    with path.open('rb') as stream:
        manifest = preview.archive_manifest(stream, run_id)
        if manifest_digest(manifest) != scope['manifest_sha256']:
            raise Held('pilot_export_differs_from_approved_preview')
        with ZipFile(stream) as archive:
            for name in preview.LIMITS:
                with archive.open(name) as source, (Path(folder) / name).open('xb') as target:
                    shutil.copyfileobj(source, target, length=256 * 1024)


class FirstSend(HistoryLedger):
    def read_approval(self):
        reply = self._request('GET', APPROVAL_PATH, allowed=(200, 404), params={'ref': self.branch})
        return None if reply.status_code == 404 else json.loads(base64.b64decode(reply.json()['content']))

    def consume(self, scope, action_run_id, job_id):
        """Create-only reservation. Lost response, conflict or unknown state must not send."""
        require_run_id(action_run_id)
        record = {**scope, 'action_run_id': action_run_id, 'job_id': job_id,
                  'state': 'accepted_no_retry', 'accepted_at': datetime.now(TZ).isoformat()}
        data = {'branch': self.branch, 'message': 'Reserve one Cronisphere first Reel send',
                'content': base64.b64encode(json.dumps(record).encode()).decode()}
        reply = self._request('PUT', STATE_PATH, allowed=(201, 409, 422), json=data)
        if reply.status_code != 201:
            raise Held('pilot_already_consumed_or_uncertain')
        return record


def validate(folder, scope, *, verify_bound=None):
    """Check the saved approval and live account before the one-shot reservation."""
    from tools import evening_publish, instagram_graph, manual_reel, render_reel_preview, story_claims
    from tools.delivery_queue import DeliveryQueue
    from tools.tech_drawn_state import TechDrawnLedger
    from tools.reel_pacing import ready_at

    day, run_id = scope['date'], scope['run_id']
    if os.getenv('IG_VIDEO_UPLOAD_MODE', 'url') == 'resumable' or not story_claims.enabled('hot'):
        raise Held('pilot_needs_shared_hot_claim_and_separate_cover')
    account_id = os.getenv('IG_GRAPH_USER_ID', '').strip()
    if (not os.getenv('IG_GRAPH_ACCESS_TOKEN') or not re.fullmatch(r'[0-9]+', account_id)
            or not (os.getenv('RENDER_EXTERNAL_URL') or os.getenv('PUBLIC_URL'))
            or not (os.getenv('PUBLIC_MEDIA_SECRET') or os.getenv('TELEGRAM_WEBHOOK_SECRET'))):
        raise Held('pilot_instagram_sender_unavailable')
    artifact = evening_publish.validate_artifact(folder, day, edition='daily_news', slot='hot')
    manual_reel.require_format(artifact, publish=True)
    script, quality = artifact['script'], artifact['quality']
    if (str(quality.get('render_run_id')) != run_id or not script.get('rotating_photo_card')
            or not artifact.get('cover') or script.get('replay')):
        raise Held('pilot_requires_ordinary_exact_hot_export')
    render_reel_preview.RenderReels.verify_music(folder, artifact)
    token = os.getenv('GITHUB_CONTENT_LOG_TOKEN', '').strip()
    if not token or not (os.getenv('GITHUB_CONTENT_LOG_REPO') or os.getenv('GITHUB_REPOSITORY')):
        raise Held('pilot_durable_state_unavailable')
    # Existing same-slot receipts or uncertain uploads need human review, never a second send.
    existing, _ = evening_publish.ledger_for('daily_news', token, slot='hot').read(day)
    if existing is not None:
        raise Held('pilot_legacy_hot_intent_or_receipt_exists')
    receipts = manual_reel.ledger_preflight(token, day, 'hot')
    now = datetime.now(TZ)
    for stamp in (day, (now.date() - timedelta(days=1)).isoformat()):
        drawn, _ = TechDrawnLedger(token).read(stamp)
        queued, _ = DeliveryQueue(token).read(f'{stamp}-tech_drawn')
        if ((drawn or {}).get('state') == 'publishing' or ((queued or {}).get('state') == 'queued'
                and (queued.get('dispatches') or queued.get('lease_until')))):
            raise Held('pilot_drawn_delivery_requires_reconciliation')
        if stamp == day and (drawn or {}).get('state') == 'published':
            receipts.append(drawn)
    identity = instagram_graph._receipt_request(account_id, {'fields': 'id,username'})
    if identity.get('id') != account_id or identity.get('username') != 'cronispherenews':
        raise Held('pilot_wrong_instagram_account')
    manual_reel.check_account(now, script, durable=receipts)
    if due := ready_at(token, now=now, key=f'{day}-hot'):
        raise Held('minimum_publish_gap', due)
    if verify_bound is None:
        require_exact(folder, run_id)
    else:
        verify_bound()
    return token
