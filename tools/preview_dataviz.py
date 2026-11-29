"""Validate and render a local-only chart preview."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from tools.dataviz import validate_chart_spec, render_chart_segment


def main(argv=None):
    for key, value in os.environ.items():
        if (key.startswith('PUBLISH_') or key == 'UPLOAD_YOUTUBE') and value.casefold() in {'1', 'true', 'yes', 'on'}:
            raise RuntimeError('Chart preview refuses publishing flags')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', required=True, type=Path)
    parser.add_argument('--source-text', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--seconds', type=float, default=10)
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text())
    validate_chart_spec(spec, args.source_text.read_text())
    if not 8 <= args.seconds <= 15: raise ValueError('Preview segment must be 8–15 seconds')
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe: raise RuntimeError('ffmpeg and ffprobe are required')
    args.output.mkdir(parents=True, exist_ok=True)
    segment = render_chart_segment(spec, args.output / 'chart_segment.mp4', args.seconds, ffmpeg, ffprobe)
    from tools.reel_credits import render_end_card
    source = spec['source']
    card, metadata = render_end_card(args.output, [f"{source['name']}\n{source['url']}\n{source['license_url']}"], series='Tech Files')
    from PIL import Image, ImageDraw
    from tools import brand
    from tools.reel_credits import _wrap
    image = Image.open(card).convert('RGB')
    draw = ImageDraw.Draw(image)
    draw.rectangle((32, 1200, 1048, 1800), fill='black')
    font = brand.font(24)
    lines = [line for entry in (source['name'], source['url'], source['license_url'])
             for line in _wrap(draw, entry, font, 920)]
    if len(lines) * 32 > 550: raise ValueError('Complete source credit does not fit the card')
    for index, line in enumerate(lines): draw.text((64, 1220 + index * 32), line, font=font, fill='white')
    image.save(card)
    output = args.output / 'chart_preview.mp4'
    subprocess.run([ffmpeg, '-y', '-loglevel', 'error', '-i', str(segment), '-loop', '1', '-i', str(card),
        '-filter_complex', f"[0:v]fps=30,tpad=stop_mode=clone:stop_duration=4[body];[1:v]fps=30[card];[body][card]overlay=enable='gte(t,{args.seconds})':shortest=1,format=yuv420p[v]",
        '-map', '[v]', '-t', str(args.seconds + 4), '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(output)], check=True)
    (args.output / 'source_credits.json').write_text(json.dumps(metadata, indent=2, ensure_ascii=False))
    print(f'Chart preview: {output}; source card: {card}')


if __name__ == '__main__': main()
