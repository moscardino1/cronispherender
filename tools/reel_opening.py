"""Title strip composited over the start of a Reel's real video."""
from base64 import b64decode, b64encode
from pathlib import Path
from struct import Struct
from PIL import Image, ImageDraw

from tools.brand import font, wrap

DURATION = 3.0
_PROBE = Struct(">HHBBB")


def render_title(text, path):
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Opening title is missing')
    image = Image.new('RGBA', (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for size in range(86, 41, -2):
        face = font(size, heavy=True)
        try:
            lines = wrap(draw, text, face, 884)
        except ValueError:
            continue
        if len(lines) * (size + 14) <= 410:
            break
    else:
        raise ValueError('Opening title does not fit the video overlay')
    y = 380
    for line in lines:
        width = draw.textlength(line, font=face)
        draw.rectangle((64, y, 92 + width, y + size + 10), fill=(0, 0, 0, 255))
        glyph = draw.textbbox((0, 0), line, font=face, anchor='lt')
        draw.text((78, y + (size + 10 - (glyph[3] - glyph[1])) / 2), line,
                  font=face, fill=(255, 255, 255, 255), anchor='lt')
        y += size + 14
    image.save(path)
    return Path(path)


def require_title(video, text, folder, ffmpeg, *, motion=None):
    if motion and motion.get('version') == 'cronisphere_current_thing_v4':
        if motion.get('text') != text:
            raise ValueError('Opening title differs from the reviewed headline')
        return require_current_title(video, motion, ffmpeg)
    from tools.reel_credits import decoded_frame
    overlay = Image.open(render_title(text, Path(folder) / 'opening_title_check.png')).convert('RGBA')
    frames = [decoded_frame(video, ffmpeg, stamp).convert('RGB').load() for stamp in (.2, 2.8)]
    pixels = overlay.load()
    good = {'black': 0, 'white': 0}
    total = {'black': 0, 'white': 0}
    for y in range(380, 800, 3):
        for x in range(64, 1016, 3):
            r, g, b, alpha = pixels[x, y]
            if alpha != 255 or (r, g, b) not in ((0, 0, 0), (255, 255, 255)):
                continue
            category = 'white' if r else 'black'
            total[category] += 1
            good[category] += all((sum(frame[x, y]) / 3 > 195 if r else sum(frame[x, y]) / 3 < 60) for frame in frames)
    if not total['white'] or any(good[k] / total[k] < .70 for k in good):
        raise ValueError('Opening footage does not display the factual title strip')



VIDEO_ENCODE = ('-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23')


def current_overlay(base, motion, output):
    return (f'[{motion}]scale=1080:1920:flags=lanczos,setsar=1[motion];'
            f"[{base}][motion]overlay=0:0:eof_action=pass:enable='lt(t,3)'[{output}];")


def save_current_cover(layout, folder, video, destination, ffmpeg):
    from tools import brand_current as current
    from tools.reel_credits import decoded_frame

    frame = decoded_frame(video, ffmpeg, current.COVER_SECOND)
    cover, rows = current.cover(layout, folder, frame=frame)
    first = layout['assets']['photo_0']
    return current.save_card(cover, destination, layout, rows, kind='cover',
                             photo={'sha256': first['sha256'], 'kind': 'real_topic_photo'})


def current_motion(layout, folder, ffmpeg):
    """Encode the deterministic opening as an alpha track over the moving footage."""
    import subprocess

    from tools.brand_current import digest, PORTRAIT, render

    full_art, _ = render(layout, folder, stage='art')
    full_cover, rows = render(layout, folder)
    full_strap, _ = render(layout, folder, stage='strap')
    small = (540, 960)
    art, full, strap = [layer.resize(small, Image.Resampling.LANCZOS) for layer in (full_art, full_cover, full_strap)]
    pop = []
    if layout['meme']:
        pop = [render(layout, folder, meme_angle=angle)[0].resize(small, Image.Resampling.LANCZOS)
               for angle in (layout['meme']['angle'], 4, 2)]
    normal_headlines = [row for row in rows if row['highlight']]
    headline_top = layout.get('polish', {}).get('kicker_box', layout['headline_box'])[1] // 2
    headline_bottom = layout['headline_box'][3] // 2
    probes = {}
    target = folder / 'current_opening.mov'
    command = [ffmpeg, '-v', 'error', '-y', '-f', 'rawvideo', '-pixel_format', 'rgba',
               '-video_size', '540x960', '-framerate', '30', '-i', 'pipe:0',
               '-c:v', 'qtrle', '-threads', '1', str(target)]
    with (folder / 'current_opening_encode.log').open('wb') as errors:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors) as proc:
            for index in range(90):
                t = index / 30
                if t < .4:
                    layer = Image.new('RGBA', small)
                    layer.paste(art, (0, -round(80 * (1 - min(1, t / .18)) ** 2)))
                elif t < 1.10:
                    layer = art.copy()
                    visible = min(len(normal_headlines), 1 + int((t - .4) / .18))
                    y = (normal_headlines[visible - 1]['bounds'][3] + 12) // 2
                    if visible == len(normal_headlines):
                        y = headline_bottom
                    layer.paste(full.crop((0, headline_top, 540, y)), (0, headline_top))
                elif t < 1.50:
                    offset = index - 33
                    layer = pop[offset] if offset < len(pop) else full
                elif t < 2.75:
                    phase = (t - 1.50) / 1.25
                    shrink = 1 - .66 * (phase * phase * (3 - 2 * phase))
                    crop = full.crop((21, 207, 519, 750))
                    tile = crop.resize((round(498 * shrink), round(543 * shrink)), Image.Resampling.LANCZOS)
                    layer = Image.new('RGBA', small)
                    layer.paste(tile, (round(21 + phase * 15), round(207 + phase * 5)))
                    if phase > .73:
                        layer = Image.blend(layer, strap, (phase - .73) / .27)
                else:
                    layer = strap
                if index in (6, 36, 84):
                    probes[str(t)] = _pixel_probes(layer, layout, 'strap' if index == 84 else
                                                   ('cover' if index == 36 else 'art'))
                proc.stdin.write(layer.tobytes())
            proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError('Could not encode the Current Thing motion track')
    hud = Image.new('RGBA', PORTRAIT)
    draw = ImageDraw.Draw(hud)
    from tools import brand
    from tools.brand_current import _chip, _text, PALETTE
    draw.rectangle((25, 0, 31, 1919), fill=PALETTE['blue'])
    draw.rectangle((1049, 0, 1055, 1919), fill=PALETTE['red'])
    _chip(hud, layout)
    draw.rectangle((66, 433, 270, 485), fill=PALETTE['black'])
    _text(hud, layout['story']['date'], (75, 447, 263, 480), role='mono', size=22, minimum=16,
          ink=PALETTE['white'], ground=PALETTE['black'], limit=1)
    hud_path = folder / 'current_story_hud.png'
    hud.save(hud_path)
    return target, hud_path, {
        'version': brand.CURRENT_THING, 'text': layout['story']['headline'], 'duration_seconds': DURATION,
        'cover_frame_seconds': 1.2, 'plan_sha256': digest(layout),
        'pixel_probes': probes, 'polish': bool(layout.get('polish')),
    }


def _pixel_probes(layer, layout, stage):
    # Compare stable interior pixels, avoiding subsampled-encoder edge noise.
    from tools import brand
    from tools.brand_current import PALETTE

    left, top, right, bottom = layout['source_box']
    title_left, title_top, title_right, title_bottom = layout['headline_box']
    boxes = {'source': (left, top, right, bottom)}
    if stage == 'art':
        boxes['art'] = (96, 545, 545, 780)
    else:
        if stage == 'strap':
            title_left, title_top, title_right, title_bottom = 70, 505, 1006, 663
        boxes['headline'] = (title_left, title_top, title_right, title_bottom)
    if layout.get('polish'):
        boxes['masthead'] = layout['polish']['masthead_box']
        if stage == 'cover':
            boxes['kicker'] = layout['polish']['kicker_box']
    groups = {}
    red = brand.rgb(PALETTE['red'])
    if stage == 'strap':
        ink = 'white' if layout['template'] == 'classical_band' else 'ink'
    else:
        ink = 'yellow' if layout['template'] == 'photo_stack' else 'white'
    inks = {'headline': brand.rgb(PALETTE[ink]),
            'masthead': brand.rgb(PALETTE['white']) if layout['template'] == 'classical_band' else red,
            'kicker': red if layout['template'] == 'classical_band' else brand.rgb(PALETTE['yellow'])}
    for name, box in boxes.items():
        x, y, r, b = [v // 2 for v in box]
        probes = []
        for py in range(y + 4, b - 4, 4):
            for px in range(x + 4, r - 4, 6):
                color = layer.getpixel((px, py))
                if color[3] != 255:
                    continue
                if name == 'source' and color[:3] != red:
                    continue
                if name in inks and max(abs(c - expected) for c, expected in zip(color, inks[name])) > 80:
                    continue
                probes.append([px * 2, py * 2, *color[:3]])
        samples = probes[::max(1, len(probes) // 72)][:90]
        groups[name] = b64encode(b''.join(_PROBE.pack(*sample) for sample in samples)).decode('ascii')
    return groups


def require_current_title(video, report, ffmpeg):
    from tools.reel_credits import decoded_frame

    if report.get('cover_frame_seconds') != 1.2 or report.get('duration_seconds') != DURATION:
        raise ValueError('Invalid Current Thing opening timing')
    for stamp, keys in ((.2, {'source', 'art'}), (1.2, {'source', 'headline'}), (2.8, {'source', 'headline'})):
        groups = report.get('pixel_probes', {}).get(str(stamp), {})
        if report.get('polish'):
            keys |= {'masthead', 'kicker'} if stamp == 1.2 else {'masthead'}
        if groups.keys() != keys:
            raise ValueError(f'Missing Current Thing opening checks at {stamp}s')
        img = decoded_frame(video, ffmpeg, stamp).convert('RGB')
        for name, encoded in groups.items():
            if not isinstance(encoded, str) or len(encoded) > 840:
                raise ValueError(f'Invalid Current Thing {name} sample at {stamp}s')
            payload = b64decode(encoded, validate=True)
            if len(payload) % _PROBE.size or not 5 <= len(payload) // _PROBE.size <= 90:
                raise ValueError(f'Missing Current Thing {name} pixels at {stamp}s')
            probes = list(_PROBE.iter_unpack(payload))
            if any(x >= img.width or y >= img.height for x, y, *_ in probes):
                raise ValueError(f'Current Thing {name} pixel falls outside the decoded canvas')
            matches = sum(max(abs(a - b) for a, b in zip(img.getpixel((x, y)), (r, g, b))) <= 55
                          for x, y, r, g, b in probes)
            if matches / len(probes) < .7:
                raise ValueError(f'Current Thing {name} pixels do not match at {stamp}s')


def require_current_cover(video, cover, ffmpeg):
    from PIL import ImageChops, ImageStat
    from tools.reel_credits import decoded_frame

    from tools.brand_current import COVER_SECOND, COVER_TOP, FEED

    decoded = decoded_frame(video, ffmpeg, COVER_SECOND).convert('RGB').crop((0, COVER_TOP, FEED[0], COVER_TOP + FEED[1]))
    with Image.open(cover) as file:
        difference = ImageChops.difference(file.convert('RGB'), decoded)
    if max(ImageStat.Stat(difference).mean) > 3:
        raise ValueError('Current Thing cover differs from its decoded 1.2-second frame')
