"""Offline-only prototype for a separate, signed, one-post authorization policy.

Not registered with Flask or Actions. All effects are injected by tests. None of
these functions unlock or impersonate the existing protected sender.
"""
from datetime import datetime, timedelta
import json
import re

from cryptography.exceptions import InvalidSignature

from tools.manual_reel import Held
from tools.manual_reel_stage import binding, require_run_id
from tools.one_reel_pilot import manifest_digest
from tools.publishing_window import CUTOFF, TZ, in_window
from tools.render_reel_preview import REPOSITORY_ID, authorized_action

PURPOSE = 'cronisphere-hot-single-post-v1'
ACCOUNT = 'cronispherenews'
AUDIENCE = 'cronisphere-hot-single-post-v1'
WORKFLOW = 'moscardino1/cronispherender/.github/workflows/send-authorized-hot-once.yml@refs/heads/main'
ENVIRONMENT = 'cronisphere-hot-authorized-once'
FIELDS = {'purpose', 'repo_id', 'account', 'consent_ref', 'sender_sha', 'preview_sha',
          'preview_run_id', 'sender_run_id', 'date', 'slot', 'manifest_sha256', 'not_before', 'expires_at'}


def _canonical(permit):
    return json.dumps(permit, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _hash(value, length):
    return re.fullmatch(f'[0-9a-f]{{{length}}}', value) is not None


def _date(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError
    return stamp.astimezone(TZ)


def check_permit(payload, signature, issuer, *, commit, consent_ref, request_run, action_id, now):
    """Issuer key, consent anchor and commit come from trusted host policy, never the request."""
    try:
        if type(payload) is not bytes or len(payload) > 4096 or type(signature) is not bytes or len(signature) != 64:
            raise ValueError
        issuer.verify(signature, payload)
        p = json.loads(payload)
        if (type(p) is not dict or set(p) != FIELDS or not all(type(v) is str for v in p.values())
                or _canonical(p) != payload or now.tzinfo is None):
            raise ValueError
        now = now.astimezone(TZ)
        start, end = _date(p['not_before']), _date(p['expires_at'])
        require_run_id(request_run)
        require_run_id(p['preview_run_id'])
        require_run_id(p['sender_run_id'])
        if (p['purpose'] != PURPOSE or p['repo_id'] != REPOSITORY_ID or p['account'] != ACCOUNT
                or not consent_ref or p['consent_ref'] != consent_ref or p['sender_sha'] != commit
                or p['preview_run_id'] != request_run or p['sender_run_id'] != action_id or p['slot'] != 'hot'
                or p['date'] != now.date().isoformat() or start.date() != now.date() or end.date() != now.date()
                or not in_window(start) or not in_window(now) or end.time() > CUTOFF
                or not start <= now < end or end - start > timedelta(hours=2)
                or not _hash(p['preview_sha'], 40) or not _hash(commit, 40)
                or not _hash(p['manifest_sha256'], 64)):
            raise ValueError
    except (InvalidSignature, ValueError, TypeError, AttributeError, OverflowError):
        raise Held('single_post_permit_invalid') from None
    return p


def exact(permit, folder, provenance):
    """Provenance must be independently verified server-side, not read from the ZIP."""
    required = {'repo_id': REPOSITORY_ID, 'run_id': permit['preview_run_id'], 'commit': permit['preview_sha'],
                'type': 'ordinary_manual_hot_preview', 'same_run_archive_confirmed': True}
    if (type(provenance) is not dict or provenance != required
            or provenance['same_run_archive_confirmed'] is not True):
        raise Held('single_post_preview_provenance_mismatch')
    current = binding(folder, permit['date'], 'hot', permit['preview_run_id'])
    if manifest_digest(current) != permit['manifest_sha256']:
        raise Held('single_post_export_mismatch')


def attempt(*, action_token, action_id, preview_run, folder, commit, consent_ref,
            permit_source, issuer, verified_provenance, preflight, reserve, owns, publish, now):
    """Reference ordering. Adapters must meet the contracts in the design note.

    Production final validation must be wired into the real provider's before-send
    callback; the fake adapter here proves ordering, not provider integration.
    """
    require_run_id(action_id)
    if not authorized_action(action_token, action_id, commit, audience=AUDIENCE, workflow=WORKFLOW,
                             environment=ENVIRONMENT):
        raise Held('single_post_wrong_caller')

    def checked():
        payload, signature = permit_source()
        p = check_permit(payload, signature, issuer, commit=commit, consent_ref=consent_ref,
                         request_run=preview_run, action_id=action_id, now=now())
        exact(p, folder, verified_provenance(p['preview_run_id']))
        return p

    original = checked()
    preflight(folder, dict(original))
    if checked() != original:
        raise Held('single_post_permit_changed')
    # No retry here, even if reserve commits and its response is lost. This
    # adapter must use a fixed global create-only key, not date/run/digest keys.
    claim = reserve(dict(original), action_id)
    if not claim:
        raise Held('single_post_already_taken_or_uncertain')
    verified = False

    def before_provider():
        nonlocal verified
        if verified or checked() != original or owns(claim, original, action_id) is not True:
            raise Held('single_post_no_provider_authority')
        verified = True

    result = publish(folder, dict(original), claim, before_provider)
    if not verified:
        raise Held('single_post_provider_contract_violated')
    return result
