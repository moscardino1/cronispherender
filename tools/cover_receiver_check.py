"""One no-publish receiver verification on a reviewed White Story checkpoint."""
from contextlib import ExitStack
from datetime import date
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import requests

from tools import scheduled_photo_card as photo_card, white_story
from tools.evening_publish import FILES, validate_artifact
from tools.evening_render import digest, dump
from tools.reel_checkpoint import restore_run
from tools.reel_cover_colors import VERSION
from tools.tech_video_review import extract_reviewed_cover

BASE = 'https://cronisphere-news-bot.onrender.com'
SLOTS = {'hot': 'hot', 'news': 'news', 'tech_files': 'news'}
SHA = re.compile(r'[a-f0-9]{64}\Z')


def prepare(folder, day, lane, video_sha):
    slot = SLOTS[lane]
    original = validate_artifact(folder, day, slot=slot)
    script, quality = original['script'], original['quality']
    if (script.get('presentation') != white_story.FORMAT
            or script.get('delivery_queue_id') != f'{day}-{lane}'
            or script.get('pilot') or script.get('replay') or quality.get('sha256') != video_sha):
        raise ValueError('Checkpoint does not match the exact reviewed White Story video and lane')
    proof = quality['brand']['cover_relevance']
    visual = quality['scene_visuals'][0]
    photo = folder / photo_card.PHOTO_FIELD['cover_photo'][0]
    if not photo.is_file() or digest(photo) != proof['photo_sha256']:
        stock = folder / 'stock'
        matches = [p for p in stock.glob('clip_*.mp4') if digest(p) == proof['media_sha256']]
        if len(matches) != 1:
            raise ValueError('Checkpoint does not contain the exact reviewed opening footage')
        obtained = extract_reviewed_cover(matches[0], visual['visual_review'], photo)
        if obtained != proof:
            raise ValueError('Restored photo differs from the reviewed opening-frame proof')
    script['rotating_photo_card'] = {'version': VERSION, 'color': 'pink'}
    cover = folder / FILES['cover'][0]
    photo_card.render(photo, script, visual).save(cover, 'JPEG', quality=95)
    dump(folder / FILES['script'][0], script)
    quality['script_sha256'] = digest(folder / FILES['script'][0])
    quality['cover_sha256'] = digest(cover)
    quality['brand']['cover'].update(sha256=quality['cover_sha256'], photo_card=script['rotating_photo_card'])
    dump(folder / FILES['quality'][0], quality)
    return validate_artifact(folder, day, slot=slot)


def verify_receiver(folder, artifact, day, lane, secret):
    headers = {'X-Scheduled-Post-Secret': secret, 'X-Rotating-Photo-Card': VERSION}
    try:
        capability = requests.get(BASE + '/api/evening-briefing-capabilities', headers=headers,
                                  timeout=(8, 25), allow_redirects=False)
        if (capability.status_code != 200 or capability.json().get('rotating_photo_card') != VERSION
                or capability.json().get('publisher_busy') is not False):
            raise RuntimeError('Render is not ready for the separate-cover verification')
        with ExitStack() as files_to_close:
            files = {key: (name, files_to_close.enter_context((folder / name).open('rb')))
                     for key, (name, _) in {**FILES, **photo_card.PHOTO_FIELD}.items()}
            response = requests.post(BASE + '/api/evening-briefing-artifact', headers=headers,
                                     params={'date': day, 'slot': SLOTS[lane], 'publish': 'false',
                                             'edition': artifact['script']['edition']},
                                     files=files, timeout=(10, 180), allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f'No-publish receiver returned HTTP {response.status_code}')
        result = response.json()
    except (requests.RequestException, ValueError):
        raise RuntimeError('Authenticated no-publish receiver check did not complete') from None
    expected = artifact['quality']
    actual = result.get('quality') or {}
    if (result.get('ok') is not True or result.get('published') is not False
            or any(actual.get(key) != expected.get(key) for key in ('sha256', 'cover_sha256', 'caption_sha256'))
            or actual.get('brand', {}).get('cover', {}).get('photo_card') != {'version': VERSION, 'color': 'pink'}
            or not (actual.get('white_caption_verification') or {}).get('frames_checked')):
        raise RuntimeError('Receiver did not confirm the exact cover and normal video QA without publication')
    print('NO_PUBLISH_COVER_CHECK passed', actual['cover_sha256'], actual['white_caption_verification']['frames_checked'])


def main():
    lane, day = os.environ['INPUT_LANE'], os.environ['INPUT_DAY']
    run_id, video_sha = os.environ['INPUT_RUN_ID'], os.environ['INPUT_VIDEO_SHA256']
    secret = os.environ['SCHEDULED_POST_SECRET']
    if (os.getenv('GITHUB_REPOSITORY') != 'moscardino1/cronispherender' or lane not in SLOTS
            or date.fromisoformat(day).isoformat() != day or not re.fullmatch(r'[1-9][0-9]{0,17}', run_id)
            or not SHA.fullmatch(video_sha) or not secret):
        raise ValueError('A verified repository, exact reviewed export and server-side authorization are required')
    with TemporaryDirectory(prefix='no-post-cover-') as tmp:
        folder = Path(tmp)
        if not restore_run(lane, day, folder, run_id, publish_intent=False):
            raise RuntimeError('No eligible reviewed export checkpoint; no receiver upload attempted')
        artifact = prepare(folder, day, lane, video_sha)
        verify_receiver(folder, artifact, day, lane, secret)


if __name__ == '__main__':
    # No blank, inferred, or publish mode is accepted from workflow inputs.
    main()
