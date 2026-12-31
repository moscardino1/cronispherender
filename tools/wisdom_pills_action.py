"""Build a user-selected Wisdom Pills Reel and deliver it to the paired Render service."""
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import requests

BASE = 'https://cronisphere-news-bot.onrender.com'
FILES = ('final_reel.mp4', 'cover.png', 'caption.txt', '01_research.json', '02_script.json', 'manifest.json')


def main():
    topic = os.environ['WISDOM_PILLS_TOPIC'].strip()
    if not 3 <= len(topic) <= 120:
        raise ValueError('Topic must be 3–120 characters')
    from datetime import datetime, timezone
    before = datetime.now(timezone.utc)
    subprocess.run([sys.executable, 'make_reel.py', topic, '--llm', 'openrouter', '--handle', '@cronispherenews'],
                   cwd='WISDOMPILLS', check=True)
    runs = [folder for folder in Path('WISDOMPILLS/runs').iterdir() if folder.is_dir()
            and (folder / 'manifest.json').is_file() and
            datetime.fromtimestamp((folder / 'manifest.json').stat().st_mtime, timezone.utc) >= before]
    if len(runs) != 1:
        raise RuntimeError('Expected exactly one new Wisdom Pills export')
    folder = runs[0]
    if any(not (folder / name).is_file() for name in FILES):
        raise RuntimeError('Reel export is incomplete')
    if os.getenv('WISDOM_PILLS_VERIFY_ONLY', '').lower() == 'true':
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
            output.write(f'folder={folder}\n')
        return
    archive = Path('/tmp/wisdom-pills-upload.zip')
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as bundle:
        for name in FILES:
            bundle.write(folder / name, name)
    run_id = os.environ['GITHUB_RUN_ID']
    audience = 'cronisphere-wisdom-pills-send'
    oidc = requests.get(os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'],
                        params={'audience': audience}, headers={'Authorization': 'Bearer ' +
                        os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}, timeout=(5, 15))
    oidc.raise_for_status()
    with archive.open('rb') as stream:
        result = requests.post(f'{BASE}/wisdom-pills/{run_id}/send', data=stream,
                               headers={'Authorization': 'Bearer ' + oidc.json()['value'],
                                        'Content-Type': 'application/zip'}, timeout=(10, 900))
    print('WISDOM_PILLS HTTP', result.status_code, result.text[:1200], flush=True)
    result.raise_for_status()
    if not result.json().get('instagram_reel_permalink'):
        raise RuntimeError('Instagram permalink not confirmed')


if __name__ == '__main__':
    main()
