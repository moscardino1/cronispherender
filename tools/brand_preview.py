"""Build an unpublished 3-second v4 opening from locally supplied licensed stills.

Run python -m tools.brand_preview STORY.json OUTPUT. The JSON contains a
production story object, an optional template, and a stills list with id, path,
source_url, license (public_domain or cc0), license_url, credit and focal_point.
Paths are relative to the story file. No publisher, network or writer is used.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from tools import brand, brand_current as current
from tools.reel_opening import (DURATION, VIDEO_ENCODE, current_motion, current_overlay, require_current_cover,
                                require_current_title, save_current_cover)


def _still(record, inputs, stage, index):
    current._asset_metadata(record, curated=True)
    label = record['id']
    source = (inputs / record['path']).resolve()
    path_parts = {part.casefold() for part in source.parts}
    if (any(part in {'test', 'tests', 'fixtures'} or part.startswith('pytest-') for part in path_parts)
            or 'fixture photographer' in ' '.join(record['credit'].casefold().split())
            or not current._url(record.get('license_url'))):
        raise ValueError(f'{label}: preview requires a real, licensed story still outside fixture paths')
    if not source.is_file():
        raise ValueError(f'{label}: preview still does not exist')
    if record.get('sha256') and brand.sha(source) != record['sha256']:
        raise ValueError(f'{label}: preview still hash does not match its record')
    destination = stage / f'story-still-{index}.png'
    with Image.open(source) as still:
        ImageOps.exif_transpose(still).convert('RGB').save(destination)
    photo = current.photo_asset(destination, {
        'stock_url': record['source_url'], 'stock_author': record['credit'],
        'stock_license': record['license'], 'stock_license_url': record['license_url'],
    }, index)
    return {**photo, 'focal_point': record['focal_point'], 'original_id': label}


def render_preview(story_path, output):
    story_path, output = Path(story_path), Path(output)
    request = json.loads(story_path.read_text())
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('FFmpeg is required for a reel opening preview')
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='brand-preview-', dir=output) as temporary:
        stage = Path(temporary)
        photos = [_still(record, story_path.parent, stage, index) for index, record in enumerate(request['stills'])]
        layout = current.plan(request['story'], photos, template=request.get('template'))
        current.validate_layout(layout)
        motion, _, report = current_motion(layout, stage, ffmpeg)
        with Image.open(stage / layout['assets']['photo_0']['path']) as still:
            ImageOps.fit(still, current.PORTRAIT, method=Image.Resampling.LANCZOS,
                         centering=tuple(layout['assets']['photo_0']['focal_point'])).save(stage / 'background.png')
        video = stage / 'opening.mp4'
        filters = current_overlay('0:v', '1:v', 'intro') + '[intro]format=yuv420p[v]'
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-loop', '1', '-framerate', '30',
                        '-i', str(stage / 'background.png'), '-i', str(motion),
                        '-filter_complex', filters, '-map', '[v]', '-an', '-t', str(DURATION),
                        *VIDEO_ENCODE, '-threads', os.getenv('YOUTUBE_FFMPEG_THREADS', '1'),
                        '-movflags', '+faststart', str(video)], check=True, capture_output=True)
        cover = stage / 'cover.jpg'
        save_current_cover(layout, stage, video, cover, ffmpeg)
        require_current_title(video, report, ffmpeg)
        require_current_cover(video, cover, ffmpeg)
        (stage / 'plan.json').write_text(json.dumps(layout, ensure_ascii=False, indent=2) + '\n')
        for name in ('opening.mp4', 'cover.jpg', 'cover.brand.json', 'plan.json'):
            (stage / name).replace(output / name)
    return {'opening': str(output / 'opening.mp4'), 'cover': str(output / 'cover.jpg')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('story', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(render_preview(args.story, args.output)))


if __name__ == '__main__':
    main()
