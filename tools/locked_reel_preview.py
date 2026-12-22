"""One private, reviewed Hot preview with a byte-pinned archival opening.

The workflow can opt in, but the draft itself comes only from the protected
preview environment. No dispatch input can supply this module with a URL,
filename, command, provenance assertion, success verdict or output destination.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import requests

from tools import manual_reel

PROFILE = 'starship-archive-opening-v1'
DAY = '2026-12-22'
REPORTS = frozenset({
    'https://techcrunch.com/2026/12/22/spacex-recovered-starship-and-its-booster-together-for-the-first-time',
    'https://www.theguardian.com/science/2026/dec/22/spacex-starship-full-capture',
})
TITLE = 'SpaceX Starship IFT-1 Matamoros.webm'
SOURCE = 'https://commons.wikimedia.org/wiki/File:SpaceX_Starship_IFT-1_Matamoros.webm'
MEDIA = ('https://upload.wikimedia.org/wikipedia/commons/transcoded/5/5b/'
         'SpaceX_Starship_IFT-1_Matamoros.webm/SpaceX_Starship_IFT-1_Matamoros.webm.1080p.vp9.webm')
ASSET_ID = '141251195'
SIZE = 45_083_669
DIGEST = '3daea550d262b63eb15fe424aed32c0efa6edd6b2469fb86643560b80a7a88b1'
META = {
    'provider': 'Wikimedia Commons', 'source_url': SOURCE, 'video_url': MEDIA,
    'remote_id': ASSET_ID, 'title': TITLE, 'description': 'Real Starship first-flight launch archive',
    'author': 'Luis Martinez', 'license': 'CC BY 3.0',
    'license_url': 'https://creativecommons.org/licenses/by/3.0',
    'context': 'Illustrative archive footage', 'capture_date': '2023-04-20',
}


BOOSTER = {
    'provider': 'Wikimedia Commons', 'remote_id': '154218388',
    'source_url': 'https://commons.wikimedia.org/wiki/File:Space_X_Starship_Flight_5_Booster_Landing.webm',
    'video_url': 'https://upload.wikimedia.org/wikipedia/commons/1/12/Space_X_Starship_Flight_5_Booster_Landing.webm',
    'title': 'Space X Starship Flight 5 Booster Landing.webm',
    'description': 'Real Super Heavy booster landing from Isla Blanca Park',
    'author': 'TimBunning1', 'license': 'CC0 1.0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/',
    'context': 'Illustrative archive footage', 'capture_date': '2024-10-13',
}
LIFTOFF = {
    'provider': 'Wikimedia Commons', 'remote_id': '155125861',
    'source_url': ('https://commons.wikimedia.org/wiki/File:SpaceX_Starship_integrated_flight_test_'
                   '-5_-_launch_and_catch_-_13_October_2024.webm'),
    'video_url': ('https://upload.wikimedia.org/wikipedia/commons/transcoded/e/e4/'
                  'SpaceX_Starship_integrated_flight_test_-5_-_launch_and_catch_-_13_October_2024.webm/'
                  'SpaceX_Starship_integrated_flight_test_-5_-_launch_and_catch_-_13_October_2024.webm.1080p.vp9.webm'),
    'title': 'SpaceX Starship integrated flight test -5 - launch and catch - 13 October 2024.webm',
    'description': 'Archival Starship liftoff from Texas',
    'author': 'Anne Toal', 'license': 'CC BY 3.0', 'license_url': 'https://creativecommons.org/licenses/by/3.0',
    'context': 'Illustrative archive footage', 'capture_date': '2024-10-13',
}
PHOTO = {
    'provider': 'Wikimedia Commons', 'remote_id': '161549367',
    'source_url': 'https://commons.wikimedia.org/wiki/File:Starship_5_Booster_Landing_on_Mechzilla.jpg',
    'url': 'https://upload.wikimedia.org/wikipedia/commons/4/42/Starship_5_Booster_Landing_on_Mechzilla.jpg',
    'title': 'Starship 5 Booster Landing on Mechzilla.jpg',
    'description': 'Starship launch tower with the booster caught during Starship flight test 5',
    'author': 'Bech, Prospectprospekt, Steve Jurvetson', 'license': 'CC BY 2.0',
    'license_url': 'https://creativecommons.org/licenses/by/2.0', 'context': 'Archive photo',
    'changes': 'Portrait crop and archive label',
}
PHOTO_DIGEST = '42a6b3213a0c5f92e7a27567ffcd3aee6a6e6d657dcdb29e777c8dce2d561545'
# Exact source, bytes, inspected trim, crop and date. For supporting shots no
# unrelated stock, alternate URL or repeated opening can silently substitute.
VIDEO = {
    0: (META, SIZE, DIGEST, 20, 10, '606:1080:204:0', 'APRIL 2023'),
    1: (BOOSTER, 3_427_328, '63004d3112c90e9761fb25ed88f6a77a666a0ced521cc90ea8efdfa6de8a7673',
        29, 13, '540:960:58:0', 'OCTOBER 2024'),
    3: (LIFTOFF, 21_311_491, 'a8f7417430731c0cdf39f52390fc84b021988ef0f33197096bcd9feaf32c6ca7',
        6, 10, '606:1080:715:0', 'OCTOBER 2024'),
}


def draft_from_secret(raw, *, day, urls):
    from tools.daily_news_sources import normalize_source_url

    if day != DAY or len(urls) != len(REPORTS) or {normalize_source_url(url) for url in urls} != REPORTS:
        raise manual_reel.Held('locked_preview_reporting_mismatch')
    if not raw or len(raw.encode('utf-8')) > 12_000:
        raise manual_reel.Held('locked_preview_draft_unavailable')
    try:
        draft = json.loads(raw)
        if type(draft) is not dict or set(draft) != {'caption', 'cover_query', 'question', 'scenes', 'title'}:
            raise ValueError('invalid keys')
        if type(draft['scenes']) is not list or len(draft['scenes']) != 4:
            raise ValueError('invalid scene count')
        for scene in draft['scenes']:
            if type(scene) is not dict or set(scene) != {'evidence', 'headline', 'narration', 'role',
                                                         'visual_query', 'visual_subject_plan'}:
                raise ValueError('invalid scene keys')
        return draft
    except (ValueError, TypeError, RecursionError):
        raise manual_reel.Held('locked_preview_draft_invalid') from None


def prepare(draft, sources, day):
    from tools.daily_news_sources import normalize_source_url
    from tools.evening_script import review_script, validate_draft
    from tools.evening_render import build_caption
    from tools.white_opening_preflight import require_white_opening

    if day != DAY or {normalize_source_url(source['url']) for source in sources} != REPORTS:
        raise manual_reel.Held('locked_preview_reporting_mismatch')
    try:
        script = validate_draft(deepcopy(draft), sources, day, slot='hot')
        if [scene['narration'] for scene in script['scenes']] != [scene['narration'] for scene in draft['scenes']]:
            raise ValueError('locked narration changed')
        script.update(slot='hot', manual_reel=manual_reel.VERSION, locked_preview=PROFILE)
        build_caption(script)
        require_white_opening(script)
    except (ValueError, TypeError, KeyError):
        raise manual_reel.Held('locked_preview_draft_invalid') from None
    # Never trust a supplied review; require a fresh verdict from the same
    # independent editorial checker used by the regular writer.
    review = review_script(draft, sources, model='openrouter/free')
    if (type(review) is not dict
            or any(review.get(key) is not True for key in ('supported', 'natural_spoken', 'coherent', 'visuals_relevant'))
            or any(review.get(key) != [] for key in ('issues', 'narration_issues'))):
        raise manual_reel.Held('locked_preview_fact_review_rejected')
    script['fact_review'] = review
    return script


def active(script):
    return (script.get('locked_preview') == PROFILE and script.get('manual_reel') == manual_reel.VERSION
            and script.get('slot') == 'hot' and script.get('date') == DAY)


def subjects(scene):
    if scene.get('locked_preview') != PROFILE:
        return []
    # Require the named filmed subject in the locally supported scene query;
    # do not infuse the scheduled stock noun allowlist or accept a free-form pin.
    text = scene.get('narration', '') + ' ' + (scene.get('visual_subject_plan') or {}).get('source_reference', '')
    query = scene.get('visual_query', '').casefold()
    if not re.search(r'\b(?:starship|super heavy)\b', text, re.I):
        return []
    for phrase, terms in (
        ('super heavy booster', ('super heavy', 'booster')),
        ('launch tower', ('launch tower', 'starbase')),
        ('starship rocket', ('starship', 'rocket')),
    ):
        if phrase in query:
            return [(query, terms)]
    return []


def video_candidate(index):
    return VIDEO[index][0]


def candidate_matches(index, candidate):
    from tools.white_footage import _field
    return index in VIDEO and all(_field(candidate, key) == value for key, value in video_candidate(index).items())


def download_media(url, size, expected, destination):
    from tools.reel_visuals import footage_user_agent

    digest, total = sha256(), 0
    with requests.get(url, headers={'User-Agent': footage_user_agent()}, stream=True,
                      allow_redirects=False, timeout=(6, 30)) as response:
        if response.status_code != 200:
            raise ValueError('unexpected response')
        with destination.open('xb') as stream:
            for chunk in response.iter_content(256 * 1024):
                total += len(chunk)
                if total > size:
                    raise ValueError('oversized archive')
                digest.update(chunk)
                stream.write(chunk)
    if total != size or digest.hexdigest() != expected:
        raise ValueError('archive bytes changed')


def prepare_video(index, destination, seconds):
    candidate, size, expected, start, duration, crop, label = VIDEO[index]
    if not 0 < seconds <= duration - .1:
        raise manual_reel.Held(f'locked_archive_scene_{index}_too_short')
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise manual_reel.Held('locked_archive_media_tools_unavailable')
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        original = Path(scratch) / 'source.webm'
        try:
            download_media(candidate['video_url'], size, expected, original)
            # Place the archive label away from the visible vehicle and the
            # separate headline and subtitle plates. Audio is never reused.
            label_height = '0.06' if index == 3 else '0.42'
            vf = (f'crop={crop},scale=720:1280,setsar=1,drawtext=fontfile=assets/white-story/IBMPlexMono-Bold.ttf:'
                  f"text='ARCHIVE  |  {label}':fontcolor=white:fontsize=29:"
                  f'box=1:boxcolor=black@0.78:boxborderw=9:x=(w-tw)/2:y=h*{label_height}')
            subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-ss', str(start), '-protocol_whitelist', 'file',
                            '-i', str(original), '-t', str(duration), '-map', '0:v:0', '-an', '-vf', vf,
                            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'fast', '-threads', '2', str(destination)],
                           capture_output=True, check=True, timeout=90)
        except (ValueError, OSError, requests.RequestException, subprocess.SubprocessError):
            raise manual_reel.Held(f'locked_archive_scene_{index}_unavailable_or_changed') from None


def prepare_still(scene, folder):
    from tools import manual_reel_still
    destination = folder / 'locked-archive-photo.jpg'
    try:
        download_media(PHOTO['url'], 619_503, PHOTO_DIGEST, destination)
        photo = dict(PHOTO, sha256=PHOTO_DIGEST, query=scene['visual_query'])
        record = {'scene': 2, 'kind': manual_reel_still.KIND, 'photo': photo,
                  'locked_archive': PROFILE, 'stock_capture_date': '2024-10-13'}
        record.update({'stock_' + key: photo['source_url' if key == 'url' else key]
                       for key in ('url', 'author', 'license', 'license_url', 'context')})
        manual_reel_still.validate(scene, record, 2, path=destination)
        return manual_reel_still.KIND, destination, record
    except (ValueError, OSError, requests.RequestException):
        raise manual_reel.Held('locked_archive_photo_unavailable_or_changed') from None
