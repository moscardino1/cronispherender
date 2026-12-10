"""Build an unpublished 3-second v4 opening from locally supplied licensed stills.

Run python -m tools.brand_preview STORY.json OUTPUT. The JSON contains a
production story object, an optional template, and a stills list with id, path,
source_url, license (public_domain or cc0), license_url, credit and focal_point.
An optional footage list accepts the same licences and records plus a
timestamp_seconds and the source video SHA-256. Set mode requires a real
decoded footage frame across the supplied stories. Paths are relative to
the JSON file. No publisher, network or writer is used.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from tools import brand, brand_current as current
from tools.reel_opening import (DURATION, VIDEO_ENCODE, current_motion, current_overlay, require_current_cover,
                                require_current_title, save_current_cover)


def _input_source(record, inputs):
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
    return source


def _photo(record, destination, index):
    photo = current.photo_asset(destination, {
        'stock_url': record['source_url'], 'stock_author': record['credit'],
        'stock_license': record['license'], 'stock_license_url': record['license_url'],
    }, index)
    return {**photo, 'focal_point': record['focal_point'], 'original_id': record['id']}


def _still(record, inputs, stage, index):
    source = _input_source(record, inputs)
    destination = stage / f'story-still-{index}.png'
    with Image.open(source) as still:
        ImageOps.exif_transpose(still).convert('RGB').save(destination)
    return _photo(record, destination, index)


def _footage_frame(record, inputs, stage, index, ffmpeg):
    source = _input_source(record, inputs)
    label = record['id']
    stamp = record.get('timestamp_seconds')
    if not record.get('sha256') or type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp < 0:
        raise ValueError(f'{label}: footage requires a verified hash and non-negative frame time')
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        raise RuntimeError('FFprobe is required to validate footage inputs')
    probe = subprocess.run([ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'format=format_name,duration:stream=nb_frames', '-of', 'json', str(source)],
                           check=True, capture_output=True)
    info = json.loads(probe.stdout)
    video = info.get('streams', [])
    container = info.get('format', {})
    formats = set(container.get('format_name', '').split(','))
    duration = float(container.get('duration') or 0)
    if (not video or not formats.intersection({'mov', 'mp4', 'matroska', 'webm', 'mpeg'})
            or video[0].get('nb_frames') == '1' or not stamp < duration):
        raise ValueError(f'{label}: frame time is outside verified video footage')
    destination = stage / f'footage-frame-{index}.png'
    subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-ss', str(stamp), '-i', str(source), '-map', '0:v:0',
                    '-frames:v', '1', '-threads', '1', str(destination)], check=True, capture_output=True)
    if not destination.is_file():
        raise ValueError(f'{label}: no decoded frame at {stamp}s')
    return {**_photo(record, destination, index),
            'footage': {'timestamp_seconds': stamp, 'source_sha256': record['sha256']}}


def render_preview(story_path, output):
    story_path, output = Path(story_path), Path(output)
    request = json.loads(story_path.read_text())
    return _render_request(request, story_path.parent, output)


def _render_request(request, inputs, output):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('FFmpeg is required for a reel opening preview')
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='brand-preview-', dir=output) as temporary:
        stage = Path(temporary)
        photos = [_footage_frame(record, inputs, stage, index, ffmpeg)
                  for index, record in enumerate(request.get('footage', []))]
        photos.extend(_still(record, inputs, stage, index)
                      for index, record in enumerate(request.get('stills', []), start=len(photos)))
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


def render_preview_set(manifest, output):
    manifest, output = Path(manifest), Path(output)
    paths = [manifest.parent / name for name in json.loads(manifest.read_text())['stories']]
    requests = [json.loads(path.read_text()) for path in paths]
    if not any(request.get('footage') for request in requests):
        raise ValueError('A preview set requires at least one licensed story footage input')
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='brand-preview-set-', dir=output) as temporary:
        stage = Path(temporary)
        results = []
        for i, (path, request) in enumerate(zip(paths, requests), 1):
            directory = f'story-{i}'
            _render_request(request, path.parent, stage / directory)
            results.append(directory)
        plans = [json.loads((stage / directory / 'plan.json').read_text()) for directory in results]
        if not any(asset.get('footage') for plan in plans for asset in plan['assets'].values()):
            raise ValueError('The preview set must use at least one decoded footage frame')
        for directory in results:
            target = output / directory
            target.mkdir(exist_ok=True)
            for file in (stage / directory).iterdir():
                file.replace(target / file.name)
    return [{'opening': str(output / directory / 'opening.mp4'), 'cover': str(output / directory / 'cover.jpg')}
            for directory in results]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('story', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--set', action='store_true', help='Treat STORY as a JSON manifest of story paths')
    args = parser.parse_args()
    render = render_preview_set if args.set else render_preview
    print(json.dumps(render(args.story, args.output)))


if __name__ == '__main__':
    main()
