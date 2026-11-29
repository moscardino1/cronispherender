"""Source-bound chart validation and local preview rendering."""
import json
import math
from pathlib import Path
import re
import subprocess

from PIL import Image, ImageDraw
import requests
from tools import brand
from tools.video_briefing import numbers

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'editorial/research/dataviz_cache'


def norm(text): return ' '.join(str(text).split()).casefold()


def numeric_tokens(text):
    text = re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', str(text))
    return numbers(text)


def validate_chart_spec(spec, source_text):
    if not isinstance(spec, dict) or not isinstance(source_text, str) or not source_text.strip():
        raise ValueError('A chart and supplied source text are required')
    for key in ('title', 'x_label', 'y_label', 'unit'):
        if not isinstance(spec.get(key), str) or not spec[key].strip(): raise ValueError(f'Missing {key}')
    if norm(spec['unit']) not in norm(source_text): raise ValueError('Unit missing from source')
    if re.search(r'\b(?:double[ds]?|tripl(?:e|ed|es)|growth|gr(?:ew|ows?|owing)|increase[ds]?|decrease[ds]?|faster|slower|rise[sn]?|rose|soar\w*|surge\w*|jump\w*|fell|fall(?:s|ing)?|ratio|percent(?:age)?|\d+(?:\.\d+)?\s*(?:%|x|times))\b', spec['title'], re.I):
        raise ValueError('Trend and computed claims are not permitted in chart title')
    if spec.get('kind') not in {'line', 'bar'}: raise ValueError('Invalid chart kind')
    source = spec.get('source')
    if not isinstance(source, dict) or any(not source.get(k) for k in ('name', 'url', 'license_url', 'retrieved_at')):
        raise ValueError('Missing source metadata')
    series = spec.get('series')
    if not isinstance(series, list) or not series: raise ValueError('Missing series')
    for group in series:
        if not isinstance(group, dict) or not isinstance(group.get('label'), str) or not group['label'].strip(): raise ValueError('Missing series label')
        points = group.get('points')
        if not isinstance(points, list) or len(points) < (3 if spec['kind'] == 'line' else 2): raise ValueError('Not enough points')
        previous = None
        for point in points:
            if not isinstance(point, dict) or type(point.get('y')) not in (int, float) or not math.isfinite(point['y']): raise ValueError('Invalid y')
            x = str(point.get('x', ''))
            if not re.fullmatch(r'\d+(?:\.\d+)?', x): raise ValueError('x must be numeric and ordered')
            if previous is not None and float(x) <= previous: raise ValueError('x values must be strictly ordered')
            previous = float(x)
            quote = point.get('source_quote')
            if not isinstance(quote, str) or not quote.strip() or norm(quote) not in norm(source_text): raise ValueError('Quote not found in source')
            # Citation metadata and hidden comments are not chart evidence.
            visible_quote = re.sub(r'<!--.*?-->|<ref\b[^>]*>.*?</ref\s*>|<ref\b[^>]*/\s*>', '', quote, flags=re.I | re.S)
            found = numeric_tokens(visible_quote)
            if x not in found or str(point['y']) not in found: raise ValueError('Point not found in its source quote')
            cells = [line.lstrip()[1:].strip() for line in visible_quote.splitlines() if line.lstrip().startswith('|')]
            if len(cells) >= 3 and (str(point['y']) not in numeric_tokens(cells[1]) or x not in numeric_tokens(cells[2])):
                raise ValueError('Point does not match the quoted table value and year columns')
            if point.get('source_url') != source['url']: raise ValueError('Point source does not match supplied source')
            if 'oldid=' in source['url'] and str(point.get('revision_id')) not in source['url']: raise ValueError('Point revision does not match source')
    return spec


def parse_wikitext_tables(text):
    """Preserve raw table cell contents, including source footnote markers."""
    tables, table, row = [], None, None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('{|'):
            table, row = [], None
        elif table is not None and stripped.startswith('|}'):
            if row: table.append(row)
            tables.append(table); table, row = None, None
        elif table is not None and stripped.startswith('|-'):
            if row: table.append(row)
            row = []
        elif table is not None and row is not None and stripped.startswith('|') and not stripped.startswith('|+'):
            row.extend(part.strip() for part in stripped[1:].split('||'))
        elif table is not None and row is not None and row and stripped and not stripped.startswith('!'):
            row[-1] += '\n' + line
    return tables


def extract_wikipedia_table(page_title, revision_id):
    if not re.fullmatch(r'[1-9]\d*', str(revision_id)): raise ValueError('A pinned Wikipedia revision is required')
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f'{revision_id}.json'
    if path.exists(): data = json.loads(path.read_text())
    else:
        response = requests.get('https://en.wikipedia.org/w/api.php', params={'action': 'parse', 'oldid': str(revision_id),
            'prop': 'wikitext', 'format': 'json'}, headers={'User-Agent': 'CronisphereNews/1.0 (editorial media sourcing)'}, timeout=(5, 30))
        response.raise_for_status(); data = response.json()
        if data.get('parse', {}).get('title', '').casefold() != page_title.replace('_', ' ').casefold():
            raise ValueError('Revision title does not match requested page')
        path.write_text(json.dumps(data, ensure_ascii=False))
    parsed = data.get('parse', {})
    if parsed.get('title', '').casefold() != page_title.replace('_', ' ').casefold() or str(parsed.get('revid')) != str(revision_id):
        raise ValueError('Cached revision mismatch')
    return parse_wikitext_tables(parsed['wikitext']['*'])


def render_chart_frame(spec, frame, total_frames, *, fps=30, arrivals=None):
    image = Image.new('RGB', (1080, 1920), 'white')
    draw = ImageDraw.Draw(image)
    title = brand.font(52, heavy=True); body = brand.font(36); small = brand.font(32)
    from tools.reel_credits import _wrap
    def text_block(value, font, y, max_lines):
        lines = _wrap(draw, value, font, 920)
        if len(lines) > max_lines: raise ValueError('Chart label is too long to display completely')
        for i, line in enumerate(lines): draw.text((80, y + i * (font.size + 8)), line, font=font, fill='black')
    text_block(spec['title'], title, 130, 3)
    text_block(spec['y_label'] + ' (' + spec['unit'] + ')', body, 330, 2)
    text_block(spec['x_label'], body, 1640, 2)
    source = f"Source: {spec['source']['name']}"
    text_block(source, small, 1760, 3)
    left, right, top, bottom = 130, 980, 470, 1510
    draw.line((left, top, left, bottom, right, bottom), fill='black', width=5)
    points = spec['series'][0]['points']
    maximum = max(float(p['y']) for p in points)
    if maximum <= 0 or any(float(p['y']) < 0 for p in points): raise ValueError('Chart values must be nonnegative with a positive maximum')
    # Reserve 1.5 seconds for a fully drawn final frame.
    animation_frames = max(1, total_frames - round(1.5 * fps) - 1)
    progress = min(1, max(0, frame / animation_frames))
    eased = progress * progress * (3 - 2 * progress)
    shown = (sum(frame / fps >= stamp for stamp in arrivals) if arrivals is not None
             else min(len(points), int(eased * len(points))))
    coords = []
    xmin, xmax = float(points[0]['x']), float(points[-1]['x'])
    if any((right-left) * (float(b['x']) - float(a['x'])) / (xmax-xmin) < 85 for a, b in zip(points, points[1:])):
        raise ValueError('Point labels would overlap; use a less dense source series')
    for point in points[:shown]:
        x = left + (right-left) * (float(point['x']) - xmin) / (xmax - xmin)
        y = bottom - (bottom-top-80) * float(point['y']) / maximum
        coords.append((int(x), int(y)))
        if spec['kind'] == 'bar': draw.rectangle((x-30, y, x+30, bottom), fill='black')
    if spec['kind'] == 'line' and len(coords) > 1: draw.line(coords, fill='black', width=5)
    for (x, y), point in zip(coords, points):
        if spec['kind'] == 'line': draw.ellipse((x-8, y-8, x+8, y+8), fill='black')
        x_text, y_text = str(point['x']), str(point['y'])
        draw.text((x - draw.textlength(x_text, font=small) / 2, bottom+20), x_text, font=small, fill='black')
        width = draw.textlength(y_text, font=small)
        label_x = max(80, min(1000-width, x-width/2))
        draw.rectangle((label_x-4, y-48, label_x+width+4, y-10), fill='white')
        draw.text((label_x, y-48), y_text, font=small, fill='black')
    return image


def render_chart_segment(spec, destination, seconds, ffmpeg, ffprobe, *, narration_anchors=None):
    if not 1.6 <= seconds <= 15: raise ValueError('Preview duration must be 1.6–15 seconds')
    if len(spec['series']) != 1: raise ValueError('Preview renderer currently supports exactly one series')
    fps = 30; frames = round(seconds * fps)
    arrivals = None
    if narration_anchors is not None:
        if not isinstance(narration_anchors, list): raise ValueError('Narration anchors must be word records')
        arrivals = []
        for point in spec['series'][0]['points']:
            match = next((word for word in narration_anchors if isinstance(word, dict)
                          and str(point['x']) in numeric_tokens(word.get('text', ''))
                          and type(word.get('start')) in (int, float)), None)
            if not match: raise ValueError('Narration timing is missing a chart point')
            arrivals.append(match['start'])
        if any(not math.isfinite(t) or t < 0 or t > seconds - 1.5 for t in arrivals) or any(a >= b for a, b in zip(arrivals, arrivals[1:])):
            raise ValueError('Point timings must be ordered and leave a 1.5 second final hold')
    command = [str(ffmpeg), '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '1080x1920',
               '-r', str(fps), '-i', '-', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(destination)]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for index in range(frames): process.stdin.write(render_chart_frame(spec, index, frames, fps=fps, arrivals=arrivals).tobytes())
        process.stdin.close()
        if process.wait() != 0: raise RuntimeError('ffmpeg chart encoding failed')
    except BaseException:
        process.kill(); process.wait(); raise
    return Path(destination)
