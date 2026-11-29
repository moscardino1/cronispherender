"""Preview a licensed archival/modern comparison locally; never publishes."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

import requests
from tools.archival_media import search_archive_org, search_commons_archival
from tools.tech_video_editor import require_prepared_episode
from tools.tech_video_review import review_frames, select_reviewed_clip
from tools.then_now import render_then_now
from tools.youtube_daily import DailyStory


def refuse_publish_environment():
    for key, value in os.environ.items():
        if (key.startswith('PUBLISH_') or key == 'UPLOAD_YOUTUBE') and value.casefold() in {'1', 'true', 'yes', 'on'}:
            raise RuntimeError('Then/Now is preview-only and refuses publishing flags')


def main(argv=None):
    refuse_publish_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--episode-json', required=True, type=Path)
    parser.add_argument('--then', required=True)
    parser.add_argument('--now', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    payload = json.loads(args.episode_json.read_text())
    if not all(k in payload for k in ('original', 'episode', 'review')):
        raise ValueError('Input must contain original, episode and review for approval verification')
    require_prepared_episode(payload['original'], payload['episode'], payload['review'])
    episode = payload['episode']
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    archive = search_commons_archival(args.then) + search_archive_org(args.then)
    if not archive: raise RuntimeError('No licensed archival candidate found')
    candidate = archive[0]
    suffix = '.jpg' if candidate['media_type'].startswith('image/') else '.mp4'
    file = out / ('archival' + suffix)
    response = requests.get(candidate['media_url'], stream=True, timeout=(5, 45), headers={'User-Agent': 'CronisphereNews/1.0 (editorial media sourcing)'})
    response.raise_for_status()
    size = 0
    with file.open('wb') as stream:
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > 100_000_000: raise ValueError('Archive download exceeds preview limit')
            stream.write(chunk)
    archival_video = file
    if suffix == '.jpg':
        archival_video = out / 'archival_review.mp4'
        subprocess.run([shutil.which('ffmpeg'), '-y', '-loglevel', 'error', '-loop', '1', '-framerate', '24', '-i', str(file), '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(archival_video)], check=True)
    original_scene = episode['scenes'][0]
    def scene_for(query):
        return {'headline': original_scene['headline'], 'narration': original_scene['narration'],
                'visual_queries': [[query, [query]]], 'visual_contract': {'must_show': f'A recognizable {query}', 'reject': ['unrelated objects'], 'context': 'illustrative'}}
    scene = {**scene_for(args.then), 'scene_type': 'then_now', 'slot': 'then'}
    first = review_frames(archival_video, scene, 0, [.3, 1, 2], out, stage='archival')
    now_scene = scene_for(args.now)
    story = DailyStory('tech_history', episode['title'], '', [], '', visual_queries=[(args.now, (args.now,))])
    _, now_file, now_meta = select_reviewed_clip(story, now_scene, out, out / 'stock', 0, 4.8, set())
    from tools.reel_credits import decoded_frame, visual_credit_lines, render_end_card, _wrap
    from tools.openrouter_client import review_json
    from io import BytesIO
    images = []
    for path in (archival_video, now_file):
        frame = decoded_frame(path, shutil.which('ffmpeg'), 1)
        frame.thumbnail((640, 640))
        buf = BytesIO(); frame.save(buf, 'JPEG'); images.append(buf.getvalue())
    relation = review_json(system='Compare the two source images. Return JSON {same_object_class: boolean, recognizable_relationship: boolean, reason: string}. Approve only when both show the same kind of object and a recognizable historical-to-modern relationship.', user=json.dumps({'then': args.then, 'now': args.now, 'narration': original_scene['narration']}), images=images, max_tokens=400)
    if relation.get('same_object_class') is not True or relation.get('recognizable_relationship') is not True:
        raise ValueError('Archival and modern subjects do not have a verified relationship')
    (out / 'visuals' / 'then').mkdir(parents=True, exist_ok=True)
    (out / 'visuals' / 'then' / 'source.json').write_text(json.dumps(candidate, indent=2))
    (out / 'video_sources.json').write_text(json.dumps([now_meta], indent=2))
    credits = visual_credit_lines(out)
    (out / 'credits.txt').write_text('\n'.join(credits) + '\nEdits: cropped, slowed, cross-faded.\n')
    (out / 'visual_review.json').write_text(json.dumps({'then': first, 'now': now_meta['visual_review'], 'relationship': relation}, indent=2))
    body = out / 'then_now_segment.mp4'
    render_then_now({**candidate, 'path': file}, now_file, body, 8, {'anchor': 'center', 'crop': 'fill'})
    # Keep the existing series card grammar and put complete license lines on
    # the card, failing closed if an unusually long attribution does not fit.
    from PIL import Image, ImageDraw
    from tools import brand
    card, _ = render_end_card(out, [episode['source']['name']], series='Tech Origins')
    image = Image.open(card).convert('RGB')
    draw = ImageDraw.Draw(image)
    draw.rectangle((32, 1060, 1048, 1870), fill='black')
    font = brand.font(20)
    lines = [line for item in [*credits, 'Edits: cropped, slowed, cross-faded.'] for line in _wrap(draw, item, font, 940)]
    line_height = 25
    if len(lines) * line_height > 780:
        raise ValueError('Complete archival attribution does not fit the preview credits card')
    for n, line in enumerate(lines):
        draw.text((64, 1080 + n * line_height), line, font=font, fill='white')
    image.save(card)
    subprocess.run([shutil.which('ffmpeg'), '-y', '-loglevel', 'error', '-i', str(body), '-loop', '1', '-i', str(card),
        '-filter_complex', '[0:v]fps=24,tpad=stop_mode=clone:stop_duration=4[body];[1:v]fps=24[card];[body][card]overlay=enable=\'gte(t,8)\':shortest=1,format=yuv420p[v]',
        '-map', '[v]', '-t', '12', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(out / 'then_now_preview.mp4')], check=True)


if __name__ == '__main__': main()
