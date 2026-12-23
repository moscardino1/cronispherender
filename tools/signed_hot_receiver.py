"""New, default-off receiver for one exact signed Hot publication."""
import base64
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
from tempfile import gettempdir, NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import requests

from tools import manual_reel, one_reel_pilot as first, signed_hot_policy as policy
from tools.publishing_window import TZ

ROUTE = '/api/signed-hot-once'
STORAGE = Path(gettempdir()) / 'cronisphere-signed-hot-permit'
MAX_WIRE = 6200
VERIFY_RUN = 'https://api.github.com/repos/moscardino1/cronispherender/actions/runs/'
QA_PREFIX = b'cronisphere:exact-preview-read-v1\x00'


def active():
    return os.getenv('CRONISPHERE_SIGNED_HOT_ONCE') == '1'


def key_for_verify():
    key = os.getenv('CRONISPHERE_SIGNED_HOT_VERIFY_KEY', '')
    if not re.fullmatch('[0-9a-f]{64}', key):
        raise manual_reel.Held('signed_hot_unconfigured')
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))


def exact_read_ticket(header, run):
    scheme, _, wire = header.partition(' ')
    if scheme.lower() != 'previewproof' or not 0 < len(wire) < 1400:
        raise ValueError
    a, signature = wire.split('.')
    payload = base64.b64decode(a, altchars=b'-_', validate=True)
    sig = base64.b64decode(signature, altchars=b'-_', validate=True)
    key_for_verify().verify(sig, QA_PREFIX + payload)
    ticket = json.loads(payload)
    if (not isinstance(ticket, dict) or set(ticket) != {'repo_id', 'run_id', 'commit', 'date', 'expires_at'}
            or not all(type(item) is str for item in ticket.values()) or policy._canonical(ticket) != payload):
        raise ValueError
    first.require_run_id(run)
    instant = now()
    end = policy._date(ticket['expires_at'])
    if (ticket['repo_id'] != policy.REPOSITORY_ID or ticket['run_id'] != run
            or ticket['commit'] != os.getenv('RENDER_GIT_COMMIT') or not re.fullmatch('[0-9a-f]{40}', ticket['commit'])
            or ticket['date'] != instant.date().isoformat() or end.date() != instant.date()
            or not instant < end <= instant + timedelta(minutes=20)):
        raise ValueError
    return ticket


def configured():
    if not active():
        raise manual_reel.Held('signed_hot_disabled')
    commit, ref, key = (os.getenv(v, '') for v in ('RENDER_GIT_COMMIT', 'CRONISPHERE_SIGNED_HOT_CONSENT',
                                                    'CRONISPHERE_SIGNED_HOT_VERIFY_KEY'))
    if not re.fullmatch('[0-9a-f]{40}', commit) or not re.fullmatch('[0-9a-f]{32}', ref) or not re.fullmatch('[0-9a-f]{64}', key):
        raise manual_reel.Held('signed_hot_unconfigured')
    return commit, ref, Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))


def unpack(raw):
    if not raw or len(raw) > MAX_WIRE:
        raise ValueError
    wire = json.loads(raw)
    if not isinstance(wire, dict) or set(wire) != {'permit', 'signature'}:
        raise ValueError
    return tuple(base64.b64decode(wire[name], validate=True) for name in ('permit', 'signature'))


def now():
    return datetime.now(TZ)


def check(raw, commit, ref, issuer, action, run):
    return policy.check_permit(*unpack(raw), issuer, commit=commit, consent_ref=ref,
                               request_run=run, action_id=action, now=now())


def path():
    return STORAGE / 'permit.json'


def read_wire():
    if not active() or (STORAGE / 'revoked').exists():
        raise manual_reel.Held('signed_hot_disabled_or_revoked')
    file = path()
    if file.is_symlink() or not file.is_file() or not 0 < file.stat().st_size <= MAX_WIRE:
        raise manual_reel.Held('signed_hot_permit_unavailable')
    return file.read_bytes()


def provenance(run, folder, expected_commit):
    """Confirm same-worker archive from preview receiver and a successful ordinary workflow run."""
    from tools import render_reel_preview as preview
    first.require_run_id(run)
    # A successful safe extraction from the same-instance, create-only, OIDC-uploaded
    # path precedes this check. Require the expected commit, workflow and event too.
    response = requests.get(VERIFY_RUN + run, timeout=(3, 6), allow_redirects=False,
                            headers={'Accept': 'application/vnd.github+json'})
    if response.status_code != 200:
        raise manual_reel.Held('signed_hot_preview_run_unverifiable')
    row = response.json()
    script = json.loads((folder / 'script.json').read_bytes())
    quality = json.loads((folder / 'video_quality.json').read_bytes())
    if (str(row.get('id')) != run or str(row.get('repository', {}).get('id')) != preview.REPOSITORY_ID
            or str(row.get('head_repository', {}).get('id')) != preview.REPOSITORY_ID
            or row.get('path', '').split('@', 1)[0] != manual_reel.WORKFLOW
            or row.get('head_branch') != 'main' or row.get('event') != 'workflow_dispatch'
            or row.get('run_attempt') != 1 or row.get('status') != 'completed' or row.get('conclusion') != 'success'
            or row.get('head_sha') != expected_commit or expected_commit != os.getenv('RENDER_GIT_COMMIT')
            or row.get('display_title') != 'Hot News · private preview'
            or script.get('edition') != 'daily_news' or script.get('slot') != 'hot'
            or script.get('manual_reel') != manual_reel.VERSION or script.get('version') == 'fixture'
            or script.get('locked_preview') or script.get('replay') or script.get('delivery_queue_id')
            or str(quality.get('render_run_id')) != run or quality.get('passed') is not True):
        raise manual_reel.Held('signed_hot_preview_provenance_unverified')
    return dict(repo_id=preview.REPOSITORY_ID, run_id=run, commit=expected_commit,
                type='ordinary_manual_hot_preview', same_run_archive_confirmed=True)


def reserve(ledger, permit, action, permit_hash):
    # The marker is shared with the old route, but the old approval record isn't used.
    # Strip consent and the signed envelope from the visible state branch.
    safe_fields = ('slot', 'date', 'manifest_sha256', 'expires_at')
    marker = dict({k: permit[k] for k in safe_fields}, run_id=permit['preview_run_id'],
                  permit_sha256=permit_hash, route=policy.PURPOSE)
    receipt = ledger.consume(marker, action, uuid4().hex)
    if not owns(ledger, receipt):
        raise manual_reel.Held('signed_hot_reservation_unverifiable')
    return receipt


def owns(ledger, receipt):
    row = ledger._request('GET', first.STATE_PATH, allowed=(200, 404), params={'ref': ledger.branch})
    if row.status_code != 200:
        return False
    return json.loads(base64.b64decode(row.json()['content'])) == receipt


def register(app, publish_lock):
    from flask import jsonify, request, send_file

    def blocked(status=404):
        return jsonify({'ok': False}), status

    def auth(action, run, *, verify_only=False):
        if verify_only:
            commit, ref, issuer = os.getenv('RENDER_GIT_COMMIT', ''), None, None
            if not re.fullmatch('[0-9a-f]{40}', commit):
                raise manual_reel.Held('signed_hot_unconfigured')
        else:
            commit, ref, issuer = configured()
        first.require_run_id(action)
        first.require_run_id(run)
        prefix, _, bearer = request.headers.get('Authorization', '').partition(' ')
        if (request.args or request.content_length not in (None, 0) or prefix.lower() != 'bearer'
                or not policy.authorized_action(bearer, action, commit, audience=policy.AUDIENCE,
                                                workflow=policy.WORKFLOW, environment=policy.ENVIRONMENT)):
            raise manual_reel.Held('signed_hot_wrong_caller')
        return commit, ref, issuer, bearer

    @app.get(ROUTE + '/status')
    def signed_hot_status():
        return jsonify({'configured_flag': active()})

    @app.post(ROUTE + '/preflight/<action>/<run>')
    def signed_hot_oidc_preflight(action, run):
        # No permit, state, Graph, or private preview access. Works while send is off.
        try:
            auth(action, run, verify_only=True)
        except Exception:
            return blocked()
        return jsonify({'oidc_verified': True, 'send_attempted': False})

    @app.get(ROUTE + '/qa-preview/<run>')
    def read_one_preview(run):
        from tools import render_reel_preview as preview
        try:
            if request.args or request.headers.get('Range'):
                return blocked()
            ticket = exact_read_ticket(request.headers.get('Authorization', ''), run)
            archive = preview.STORAGE / f'{run}.zip'
            if archive.is_symlink() or not archive.is_file() or not 0 < archive.stat().st_size <= preview.MAX_UPLOAD:
                return blocked()
            stream = archive.open('rb')
            try:
                manifest = preview.archive_manifest(stream, run)
                if manifest['slot'] != 'hot' or manifest['date'] != ticket['date']:
                    raise ValueError
                stream.seek(0)
                response = send_file(stream, as_attachment=True, mimetype='application/zip',
                                      download_name='private-hot-preview.zip', conditional=False, etag=False)
            except Exception:
                stream.close()
                return blocked()
            response.headers['Cache-Control'] = 'private, no-store'
            return response
        except (InvalidSignature, manual_reel.Held, ValueError, TypeError, OSError):
            return blocked()

    @app.post(ROUTE + '/permit/<action>/<run>')
    def store_signed_hot_permit(action, run):
        if not active():
            return blocked()
        try:
            commit, ref, issuer = configured()
            if (request.args or request.mimetype != 'application/json' or request.content_length is None
                    or not 0 < request.content_length <= MAX_WIRE):
                return blocked(400)
            raw = request.get_data(cache=False)
            check(raw, commit, ref, issuer, action, run)
            STORAGE.mkdir(mode=0o700, exist_ok=True)
            with NamedTemporaryFile(dir=STORAGE) as pending:
                pending.write(raw)
                pending.flush()
                os.link(pending.name, path())
            return jsonify({'stored': True}), 201
        except FileExistsError:
            return blocked(409)
        except (manual_reel.Held, ValueError, TypeError, OSError):
            return blocked()

    @app.post(ROUTE + '/revoke/<action>/<run>')
    def revoke_signed_hot(action, run):
        if not active():
            return blocked()
        try:
            commit, ref, issuer = configured()
            if (request.args or request.mimetype != 'application/octet-stream' or request.content_length != 64):
                return blocked(400)
            raw = read_wire()
            check(raw, commit, ref, issuer, action, run)
            issuer.verify(request.get_data(cache=False), b'cronisphere-hot-revoke-v1\x00' + unpack(raw)[0])
            with (STORAGE / 'revoked').open('xb'):
                pass
            return jsonify({'revoked': True})
        except (InvalidSignature, manual_reel.Held, ValueError, TypeError, OSError):
            return blocked()

    @app.post(ROUTE + '/ready/<action>/<run>')
    def signed_hot_ready(action, run):
        if not active():
            return blocked()
        try:
            commit, ref, issuer, _ = auth(action, run)
            check(read_wire(), commit, ref, issuer, action, run)
            return jsonify({'ready': True})
        except Exception:
            return blocked()

    @app.post(ROUTE + '/send/<action>/<run>')
    def send_signed_hot(action, run):
        if not active():
            return blocked()
        try:
            commit, ref, issuer, bearer = auth(action, run)
            p = check(read_wire(), commit, ref, issuer, action, run)
        except Exception:
            return blocked()
        if not publish_lock.acquire(blocking=False):
            return blocked(409)
        try:
            import hashlib
            from tools import evening_publish
            parent = Path('output/evening_briefing')
            parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix='signed-hot-', dir=parent) as temporary:
                folder = Path(temporary)
                first.restore_bound_archive(run, folder, p)
                # Prove successful matching GitHub job once; all subsequent checks
                # rehash the local bytes against the same signed exact manifest.
                attested = provenance(run, folder, p['preview_sha'])
                def current():
                    raw = read_wire()
                    if check(raw, commit, ref, issuer, action, run) != p:
                        raise manual_reel.Held('signed_hot_permit_changed')
                    policy.exact(p, folder, attested)
                    return raw
                perm_hash = hashlib.sha256(unpack(current())[0]).hexdigest()
                ledger_box = {}
                def preflight(out, permit):
                    ordinary = {**permit, 'run_id': run}
                    ledger_box['token'] = first.validate(out, ordinary, verify_bound=current)
                    ledger_box['ledger'] = first.FirstSend(ledger_box['token'])
                def publisher(out, permit, claim, fence):
                    return evening_publish.publish(out, permit['date'], ledger_box['token'], manual=True, slot='hot',
                                                   signed_hot_before_provider=fence)
                result = policy.attempt(action_token=bearer, action_id=action, preview_run=run, folder=folder,
                    commit=commit, consent_ref=ref, permit_source=lambda: unpack(current()), issuer=issuer,
                    verified_provenance=lambda _: attested, preflight=preflight,
                    reserve=lambda permit, action_id: reserve(ledger_box['ledger'], permit, action_id, perm_hash),
                    owns=lambda receipt, _permit, _action: owns(ledger_box['ledger'], receipt), publish=publisher, now=now)
                # Never echo notes, captions, auth or provider exceptions into public logs.
                if not result.get('published') or not re.fullmatch('[0-9]+', str(result.get('instagram_reel_media_id', ''))):
                    return blocked(503)
                return jsonify({'published': True, 'reconcile_durable_receipt': True})
        except manual_reel.Held:
            return blocked(409)
        except Exception:
            return blocked(503)
        finally:
            publish_lock.release()
