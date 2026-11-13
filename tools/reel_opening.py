"""Title strip composited over the start of a Reel's real video."""
from pathlib import Path
from PIL import Image, ImageDraw

from tools.brand import font, wrap

DURATION = 3.0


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


def require_title(video, text, folder, ffmpeg):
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
