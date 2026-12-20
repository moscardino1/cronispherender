"""Narrow manual write route for the existing Instagram cover-color ledger."""
import hmac
import os

from flask import Blueprint, jsonify, request

from tools import reel_cover_colors as colors

bridge = Blueprint('manual_cover_bridge', __name__)
ROUTE = '/api/manual-cover-colors'
AUTH = 'X-Manual-Cover-Secret'


def _authorized():
    expected = os.environ.get('MANUAL_COVER_COLOR_SECRET', '').encode('utf-8')
    supplied = request.headers.get(AUTH, '').encode('utf-8')
    return len(expected) >= 32 and len(supplied) <= 256 and hmac.compare_digest(expected, supplied)


def _reply(code=200, **body):
    response = jsonify(body)
    response.headers['Cache-Control'] = 'no-store'
    return response, code


@bridge.route(ROUTE, methods=['GET', 'POST'])
def manual_cover_colors():
    if not _authorized():
        return _reply(404, ok=False)
    if request.args:
        return _reply(400, ok=False, error='No URL parameters are accepted')
    if request.method == 'GET':
        try:
            record, _ = colors.ColorHistory().read()
        except (RuntimeError, ValueError, KeyError, TypeError, OSError):
            return _reply(503, ok=False, error='Cover history unavailable')
        if not record:
            return _reply(503, ok=False, error='Cover history unavailable')
        return _reply(ok=True, active=record['active'], recent=list(colors.recent(record)),
                      pending=record['pending'], version=colors.VERSION)
    if not request.is_json or request.content_length is None or not 0 < request.content_length <= 2048:
        return _reply(400, ok=False, error='A small JSON request is required')
    body = request.get_json(silent=True)
    fixed = {'action', 'key', 'color', 'cover_sha256'}
    if not isinstance(body, dict) or not all(isinstance(v, str) for v in body.values()):
        return _reply(400, ok=False, error='Invalid cover request')
    action = body.get('action')
    required = fixed | ({'media_id'} if action == 'confirm' else set())
    if action not in {'reserve', 'verify', 'confirm'} or set(body) != required:
        return _reply(400, ok=False, error='Invalid manual cover operation')
    key, color, digest = body['key'], body['color'], body['cover_sha256']
    if not key.startswith('manual-') or not colors.ID.fullmatch(key) or color not in colors.PALETTE or not colors.SHA.fullmatch(digest):
        return _reply(400, ok=False, error='Invalid manual cover binding')
    if action == 'confirm' and not colors.ID.fullmatch(body['media_id']):
        return _reply(400, ok=False, error='Valid Instagram receipt required')
    try:
        store = colors.ColorHistory()
        if action == 'reserve':
            colors.reserve(store, key, color, digest)
        elif action == 'verify':
            colors.require_reservation(store, key, color, digest)
        else:
            colors.confirm(store, key, color, digest, body['media_id'])
    except colors.ColorBlocked:
        return _reply(409, ok=False, error='Manual cover state conflicts; do not Share')
    except (RuntimeError, ValueError, KeyError, TypeError, OSError):
        return _reply(503, ok=False, error='Cover history unavailable; do not Share')
    return _reply(ok=True, action=action)
