"""Operate the dedicated manual cover ledger for an exactly reviewed browser post."""
import argparse
import json
import os
from pathlib import Path

import requests

from tools.brand import sha
from tools.reel_cover_colors import VERSION

URL = 'https://cronisphere-news-bot.onrender.com/api/manual-cover-colors'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'reserve', 'verify', 'confirm'))
    parser.add_argument('--cover', type=Path)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--key')
    parser.add_argument('--media-id')
    args = parser.parse_args(argv)
    secret = os.getenv('MANUAL_COVER_COLOR_SECRET', '')
    if len(secret) < 32:
        raise RuntimeError('The dedicated manual cover credential is not configured')
    headers = {'X-Manual-Cover-Secret': secret}
    try:
        if args.action == 'status':
            if any((args.manifest, args.cover, args.key, args.media_id)):
                parser.error('Status takes no additional arguments')
            response = requests.get(URL, headers=headers, timeout=(5, 20), allow_redirects=False)
        else:
            if not (args.manifest and args.cover and args.key):
                parser.error('Write and verify actions require the exact cover, manifest and manual key')
            if bool(args.media_id) != (args.action == 'confirm'):
                parser.error('Only confirmation takes the verified media identity')
            manifest = json.loads(args.manifest.read_text())
            if sha(args.cover) != manifest['cover_sha256']:
                raise ValueError('Reviewed cover bytes differ from the manifest; do not Share')
            body = {'action': args.action, 'key': args.key, 'color': manifest['color'],
                    'cover_sha256': manifest['cover_sha256']}
            if args.media_id:
                body['media_id'] = args.media_id
            response = requests.post(URL, headers=headers, json=body, timeout=(5, 30), allow_redirects=False)
    except requests.RequestException:
        raise RuntimeError('Manual color route unavailable or response unclear; do not Share') from None
    if response.status_code != 200:
        raise RuntimeError(f'Manual color route HTTP {response.status_code}; do not Share')
    result = response.json()
    if (result.get('ok') is not True or args.action == 'status' and result.get('version') != VERSION
            or args.action != 'status' and result.get('action') != args.action):
        raise RuntimeError('Manual color response is unverifiable; do not Share')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
