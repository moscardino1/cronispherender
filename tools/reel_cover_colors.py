"""Shared Instagram cover-color history and exact pre-send reservation."""
from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path

from tools.manual_photo_card import PALETTE, select_color
from tools.tech_history_state import HistoryLedger

VERSION = 'photo-card-colors-v1'
PATH = '/contents/reel-cover-colors/current.json'
HISTORY_LENGTH = 12
ID = re.compile(r'[A-Za-z0-9_-]{1,100}\Z')
SHA = re.compile(r'[0-9a-f]{64}\Z')


class ColorBlocked(RuntimeError):
    pass


def _binding(key, color, cover_sha256):
    if not isinstance(key, str) or not ID.fullmatch(key) or color not in PALETTE:
        raise ColorBlocked('Cover history needs an exact story key and palette color')
    if not isinstance(cover_sha256, str) or not SHA.fullmatch(cover_sha256):
        raise ColorBlocked('Cover history needs the exact reviewed cover digest')
    return {'key': key, 'color': color, 'cover_sha256': cover_sha256}


def _check(record):
    if not isinstance(record, dict) or set(record) != {'version', 'active', 'published', 'pending'}:
        raise ColorBlocked('Unknown cover-color state')
    if record['version'] != VERSION or type(record['active']) is not bool:
        raise ColorBlocked('Unknown cover-color version')
    if not isinstance(record['published'], list) or len(record['published']) > HISTORY_LENGTH:
        raise ColorBlocked('Invalid confirmed color history')
    for row in record['published']:
        if not isinstance(row, dict) or set(row) != {'key', 'color', 'cover_sha256', 'media_id'}:
            raise ColorBlocked('Invalid cover-color receipt')
        _binding(row['key'], row['color'], row['cover_sha256'])
        if not isinstance(row['media_id'], str) or not ID.fullmatch(row['media_id']):
            raise ColorBlocked('Cover-color receipt needs an Instagram identity')
    for field in ('key', 'media_id'):
        if len({item[field] for item in record['published']}) != len(record['published']):
            raise ColorBlocked('Conflicting cover-color receipts')
    pending = record['pending']
    if pending is not None:
        if not isinstance(pending, dict) or set(pending) != {'key', 'color', 'cover_sha256'}:
            raise ColorBlocked('Invalid pending cover-color reservation')
        _binding(**pending)
        if any(item['key'] == pending['key'] for item in record['published']):
            raise ColorBlocked('Pending cover already has a receipt')
    return record


class ColorHistory(HistoryLedger):
    path = PATH

    def read(self):
        result = self._request('GET', self.path, allowed=(200, 404), params={'ref': self.branch})
        if result.status_code == 404:
            return None, None
        blob = result.json()
        return _check(json.loads(base64.b64decode(blob['content']))), blob['sha']

    def write(self, document, sha):
        _check(document)
        # A missing state branch is an operator problem, not an instruction
        # to create one in the middle of a delivery.
        if not sha:
            raise ColorBlocked('Initialize and verify cover history before activation')
        return self._write(document, sha)

    def _write(self, document, sha):
        result = self._request('PUT', self.path, allowed=(200, 201, 409, 422), json={
            'branch': self.branch, **({'sha': sha} if sha else {}),
            'message': 'Update Instagram cover-color history',
            'content': base64.b64encode(json.dumps(document).encode()).decode(),
        })
        return result.status_code in (200, 201)


class FreshHotColors(ColorHistory):
    path = '/contents/fresh-hot-cover-colors/current.json'

    def __init__(self, token):
        super().__init__(token)
        self.token = token

    def read(self):
        state, sha = super().read()
        if state is not None:
            return state, sha
        old, _ = ColorHistory(self.token).read()
        if not old or not old['active']:
            raise ColorBlocked('Confirmed cover history is unavailable')
        return {**old, 'pending': None}, None

    def write(self, document, sha):
        _check(document)
        if not sha and not document['pending']:
            raise ColorBlocked('The new cover history must start with a reservation')
        return self._write(document, sha)


def recent(record):
    return tuple(row['color'] for row in record['published'])


def plan(token, story_key, *, fresh_hot=False):
    state, _ = (FreshHotColors(token) if fresh_hot else ColorHistory(token)).read()
    if not state or not state['active']:
        return None
    return {'version': VERSION, 'color': select_color(story_key, recent(state))}


def _change(store, edit):
    for _ in range(4):
        state, sha = store.read()
        if state is None:
            raise ColorBlocked('Cover-color state is not initialized')
        _check(state)
        amended = edit(state)
        if amended is None or store.write(amended, sha):
            return
    raise ColorBlocked('Cover-color state changed repeatedly; do not send')


def reserve(store, key, color, cover_sha256):
    hold = _binding(key, color, cover_sha256)

    def edit(state):
        if not state['active']:
            raise ColorBlocked('Rotating covers are not active')
        if any(row['key'] == key for row in state['published']):
            raise ColorBlocked('This photo-card already has a publication receipt')
        # Even the same job cannot use a pending reservation to click twice.
        if state['pending'] is not None:
            raise ColorBlocked('A photo-card publish is pending; reconcile before sending')
        if color in recent(state)[:1]:
            raise ColorBlocked('Newest published cover uses this color; retain the exact draft and review another color')
        return {**state, 'pending': hold}

    _change(store, edit)


def require_reservation(store, key, color, cover_sha256):
    hold = _binding(key, color, cover_sha256)
    state, _ = store.read()
    if state is None or not _check(state)['active'] or state['pending'] != hold:
        raise ColorBlocked('Exact photo-card no longer owns the publish reservation')


def confirm(store, key, color, cover_sha256, media_id):
    hold = _binding(key, color, cover_sha256)
    receipt = {**hold, 'media_id': str(media_id)}
    if not ID.fullmatch(receipt['media_id']) or not media_id:
        raise ColorBlocked('The confirmed Instagram identity is required')

    def edit(state):
        if receipt in state['published']:
            return None
        if state['pending'] != hold or any(row['media_id'] == receipt['media_id'] for row in state['published']):
            raise ColorBlocked('Instagram receipt does not match the pending photo-card')
        return {**state, 'pending': None, 'published': [receipt, *state['published']][:HISTORY_LENGTH]}

    _change(store, edit)


def release_no_send(store, key, color, cover_sha256):
    """Call only with positive provider/workflow evidence no Share started."""
    hold = _binding(key, color, cover_sha256)

    def edit(state):
        if state['pending'] != hold:
            raise ColorBlocked('Cannot release another photo-card reservation')
        return {**state, 'pending': None}

    _change(store, edit)


def confirm_automated(token, receipt):
    cover = receipt.get('rotating_cover')
    if cover is not None:
        if receipt.get('state') != 'published':
            raise ColorBlocked('Color history requires a confirmed publication')
        store = FreshHotColors(token) if receipt.get('fresh_hot_delivery') is True else ColorHistory(token)
        confirm(store, **cover, media_id=receipt['instagram_reel_media_id'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'reserve', 'confirm', 'release-no-send'))
    parser.add_argument('--key')
    parser.add_argument('--review-manifest', type=Path)
    parser.add_argument('--media-id')
    parser.add_argument('--verified-no-send', action='store_true')
    args = parser.parse_args(argv)
    store = ColorHistory()
    if args.action == 'status':
        state, _ = store.read()
        print(json.dumps(state, indent=2))
        return
    if not args.key or not args.review_manifest:
        parser.error('Write actions require --key and --review-manifest')
    manifest = json.loads(args.review_manifest.read_text())
    fields = (store, args.key, manifest['color'], manifest['cover_sha256'])
    if args.action == 'reserve':
        reserve(*fields)
    elif args.action == 'confirm':
        if not args.media_id:
            parser.error('Confirmation requires the verified Instagram media ID or shortcode')
        confirm(*fields, args.media_id)
    else:
        if not args.verified_no_send:
            parser.error('Cancellation requires independently verified positive no-send evidence')
        release_no_send(*fields)


if __name__ == '__main__':
    main()
