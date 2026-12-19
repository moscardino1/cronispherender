"""Deterministic picture, typography and provenance for the Current Thing reels."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import random
import re
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageEnhance, ImageOps, ImageStat

from tools import brand

ROOT = Path(__file__).resolve().parents[1]
PALETTE = brand.CURRENT_PALETTE
PORTRAIT = (1080, 1920)
FEED = (1080, 1350)
COVER_SECOND = 1.2
COVER_TOP = 200
RECEIPTS_SECONDS = 1.2
MASTHEAD_BOX = (64, 426, 520, 490)
MEME_SIZE = (420, 320)
MEME_LABEL_MINIMUM = 56
FRAGMENT_CONTRAST = 36
EMOTIONS = {
    'cope': 'STILL FINE', 'bagholder': 'HOLD THAT BAG', 'bureaucrat': 'FILED', 'founder_messiah': 'THE VISION',
    'safety_theatre': 'SAFETY THEATRE', 'regulator_asleep': 'UNDER REVIEW', 'point_click': 'POINT / CLICK',
    'empire': 'EMPIRE', 'tower': 'BUILD HIGHER', 'horse_charge': 'CHARGE',
}
TOPICS = {
    'tower': r'tower|language|translation|babel|servers?|infrastructure',
    'empire': r'antitrust|monopol\w+|merger|acquisitions?|empire|market share',
    'horse_charge': r'cars?|vehicles?|trains?|transport|race|horse|aviation',
    'point_click': r'interfaces?|mouse|click\w*|keyboards?|browsers?|computer|software|games?',
    'bureaucrat': r'regulation|regulators?|rules?|approval|paperwork|lawsuit|court',
    'founder_messiah': r'founders?|chief executive|ceos?|visionary',
    'safety_theatre': r'safety|privacy|security|audit|protection|encryption',
    'bagholder': r'bitcoin|crypto|investors?|stocks?|chips?|funding|loan',
    'cope': r'layoffs?|setback|fail\w*|missed|delay\w*',
    'regulator_asleep': r'watchdog|federal trade commission|oversight',
}
TEMPLATES = ('classical_band', 'combine_collage', 'photo_stack')
PUBLISHING_VERSION = brand.VERSION  # Switch to CURRENT_THING only after the previews are approved.
_BAD_PATH = re.compile(r'(?:^|[/_.-])(?:generated|ai[-_]?(?:image|art|generated)|synthetic|midjourney|dall[-_]?e|stable[-_]?diffusion)(?=$|[/_.-])', re.I)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _url(value):
    return isinstance(value, str) and urlsplit(value).scheme == 'https' and bool(urlsplit(value).hostname)


def _asset_metadata(asset, *, curated):
    label = asset.get('id', '?')
    if curated and asset.get('license') not in {'cc0', 'public_domain'}:
        raise ValueError(f'{label}: art and meme assets must be public domain or CC0')
    point = asset.get('focal_point')
    if (not all(isinstance(asset.get(key), str) and asset[key].strip() for key in
                ('id', 'path', 'source_url', 'credit', 'license'))
            or not _url(asset['source_url']) or _BAD_PATH.search(asset['path'])
            or not isinstance(point, list) or len(point) != 2
            or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in point)):
        raise ValueError(f'{label}: incomplete or prohibited collage asset provenance')


def load_manifest(path, kind, *, root=ROOT):
    records = json.loads(Path(path).read_text())
    if not isinstance(records, list):
        raise ValueError('Art manifest must be a list of records')
    assets = {}
    for item in records:
        _asset_metadata(item, curated=True)
        label = item['id']
        directory = 'art' if kind == 'art' else 'memes'
        path = root / item['path']
        if (label in assets or item.get('kind') != kind or not item.get('artist') or not item.get('title')
                or type(item.get('year')) is not int or not isinstance(item.get('tags'), list) or not item['tags']
                or any(not isinstance(tag, str) or not re.fullmatch(r'[a-z_]+', tag) for tag in item['tags'])
                or (kind == 'meme' and not set(item['tags']) <= EMOTIONS.keys())
                or path.parent.resolve() != (root / 'assets' / directory).resolve()
                or path.is_symlink() or not path.is_file()):
            raise ValueError(f'{label}: invalid curated image record or asset path')
        with Image.open(path) as image:
            image.verify()
        assets[label] = {**item, 'sha256': brand.sha(path)}
    return assets


@lru_cache(maxsize=1)
def library():
    return {
        **load_manifest(ROOT / 'assets/art/manifest.json', 'art'),
        **load_manifest(ROOT / 'assets/memes/manifest.json', 'meme'),
    }


def photo_asset(path, meta, index):
    path = Path(path)
    asset = {
        'id': f'photo_{index}', 'kind': 'photo', 'path': path.name,
        'source_url': meta.get('stock_url'), 'credit': meta.get('stock_author'),
        'license': meta.get('stock_license'), 'license_url': meta.get('stock_license_url'),
        'focal_point': [.5, .5], 'sha256': brand.sha(path), 'scene': index,
    }
    _asset_metadata(asset, curated=False)
    if not _url(asset['license_url']):
        raise ValueError(f'{asset["id"]}: missing footage licence URL')
    return asset


def editorial_tags(headline, narration):
    text = headline + ' ' + narration
    return [tag for tag, pattern in TOPICS.items() if re.search(r'\b(?:' + pattern + r')\b', text, re.I)]


def _make_panels(rng, template, visual_ids, meme):
    targets = {'classical_band': (2, 3), 'combine_collage': (5, 7), 'photo_stack': (6, 8)}
    count = min(len(visual_ids), rng.randint(*targets[template]))
    upper = min(4 if template == 'photo_stack' else 3, (count + 1) // 2)
    counts = (count,) if template == 'classical_band' else (upper, count - upper)
    panels = []
    for row, count in enumerate(counts):
        if not count:
            continue
        y = 817 if template == 'classical_band' else (537 if row == 0 else 750)
        height = 270 if template == 'classical_band' else (250 if row == 0 else 345)
        right = meme['box'][0] - 18 if meme and (row == 1 or template == 'classical_band') else 1001
        stride = (right - 77) // count
        width = stride + (44 if template != 'classical_band' else -24)
        for column in range(count):
            x = 77 + column * stride + rng.randint(-5, 5)
            top = y + rng.randint(-5, 5)
            box = [x, top, min(right, x + width), top + height]
            angles = (-8, -5, -3, 0, 3, 5, 8) if template == 'combine_collage' else (-5, -3, 0, 3, 5)
            panels.append({
                'id': visual_ids[len(panels)], 'box': box, 'angle': rng.choice(angles),
                'crop': [rng.randint(24, 76), rng.randint(24, 76)],
                'border': rng.randint(8, 16), 'tape': rng.sample(('tl', 'tr', 'bl', 'br'), rng.randint(1, 2)),
                'pin': [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2],
            })
    return panels


def asset_identity(asset):
    return {(key, asset[key]) for key in ('id', 'source_url', 'sha256') if asset.get(key)}


def kicker_for(story):
    hooks = {
        'point_click': 'Apparently the easy part was clicking.',
        'bureaucrat': 'Please hold for the paperwork.',
        'founder_messiah': 'Cue the vision deck.',
        'safety_theatre': 'Put it on the checklist.',
        'bagholder': 'Read the fine print.',
        'tower': 'One more layer should do it.',
    }
    fallback = next((hooks[tag] for tag in story['tags'] if tag in hooks), 'Cue the press release.')
    value = story.get('kicker', fallback)
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Cover kicker must contain an editorial line')
    return ' '.join(value.split())


def short_credit(asset):
    if asset['kind'] == 'art':
        label = f"Art: {asset['artist']}, {asset['title']}, {asset['year']}"
    else:
        label = f"Photo: {asset['credit']}"
    if len(label) > 63:
        label = label[:63].rsplit(' ', 1)[0] + '…'
    return label + ' · Sources in caption'


def _hits_segment(a, b, box):
    left, top, right, bottom = box
    # Clip the line parametrically against the expanded protected rectangle.
    start, end = 0.0, 1.0
    for p, q, lo, hi in zip(a, b, (left - 2, top - 2), (right + 2, bottom + 2)):
        if p == q:
            if not lo <= p <= hi:
                return False
        else:
            enter, leave = sorted(((lo - p) / (q - p), (hi - p) / (q - p)))
            start, end = max(start, enter), min(end, leave)
    return start <= end


def _string(rng, panels, meme):
    order = list(range(len(panels)))
    rng.shuffle(order)
    points = [panels[order[0]]['pin']] if order else []
    for i in order[1:]:
        point = panels[i]['pin']
        if meme and _hits_segment(points[-1], point, meme['box']):
            x, y, _, _ = meme['box']
            points.extend(([points[-1][0], y - 12], [x - 12, y - 12], [x - 12, point[1]]))
        points.append(point)
    return {'order': order, 'points': points, 'width': rng.randint(2, 3)}


def plan(story, photos, *, catalogue=None, template=None):
    catalogue = library() if catalogue is None else catalogue
    tags = set(story['tags']) & EMOTIONS.keys()
    seed = hashlib.sha256(f"{story['id']}{story['lane']}{story['date']}".encode()).hexdigest()
    rng = random.Random(int(seed, 16))
    if not photos:
        raise ValueError('A collage needs a reviewed topic photo')
    for asset in catalogue.values():
        _asset_metadata(asset, curated=True)
    art_matches = sorted((a for a in catalogue.values() if a['kind'] == 'art' and tags.intersection(a['tags'])), key=lambda a: a['id'])
    meme_matches = sorted((a for a in catalogue.values() if a['kind'] == 'meme' and tags.intersection(a['tags'])), key=lambda a: a['id'])
    refs = {}
    identities = set()
    for asset in photos:
        identity = asset_identity(asset)
        if not identities.intersection(identity):
            refs[asset['id']] = asset
            identities.update(identity)
    visual_ids = list(refs)
    photos_count = len(visual_ids)
    for asset in rng.sample(art_matches, len(art_matches)):
        identity = asset_identity(asset)
        if not identities.intersection(identity):
            refs[asset['id']] = asset
            visual_ids.append(asset['id'])
            identities.update(identity)
    if photos_count > 3 and len(visual_ids) > photos_count:
        visual_ids.insert(3, visual_ids.pop(photos_count))
    lane = story['lane']
    weights = {'combine_collage': 1} if lane in {'Tech Origins', 'Tech Scandals'} else {'classical_band': 2, 'combine_collage': 1}
    if lane in {'Hot News', 'Daily Brief', 'Tech Files'} and len(visual_ids) >= 5:
        weights['photo_stack'] = 6
    template = template or rng.choices(list(weights), weights=list(weights.values()), k=1)[0]
    if template not in TEMPLATES:
        raise ValueError('Unknown collage layout')
    hero = None
    if template == 'classical_band':
        key = next((key for key in visual_ids if refs[key]['kind'] == 'art'), visual_ids[0])
        hero = {'id': key, 'vignette': rng.randint(105, 155)}
        visual_ids.remove(key)
    meme = None
    for asset in rng.sample(meme_matches, len(meme_matches)):
        if not identities.intersection(asset_identity(asset)):
            refs[asset['id']] = asset
            meme = {'id': asset['id'], 'caption': EMOTIONS[next(tag for tag in asset['tags'] if tag in tags)],
                    'box': [580, 799, 1016, 1125], 'angle': 6, 'label_minimum': MEME_LABEL_MINIMUM}
            break
    palette_weights = {'red': 8, 'grayscale': 1}
    panels = _make_panels(rng, template, visual_ids, meme)
    for panel in panels:
        if refs[panel['id']]['kind'] == 'photo' and template != 'classical_band':
            panel['palette'] = 'photo'
        elif template == 'classical_band':
            panel['palette'] = 'grayscale'
        else:
            panel['palette'] = rng.choices(list(palette_weights), weights=list(palette_weights.values()), k=1)[0]
    string = _string(rng, panels, meme)
    used = {p['id'] for p in panels}
    if hero:
        used.add(hero['id'])
    if meme:
        used.add(meme['id'])
    refs = {key: asset for key, asset in refs.items() if key in used}
    primary = refs[hero['id']] if hero else next((a for a in refs.values() if a['kind'] == 'art'), photos[0])
    return {
        'version': brand.CURRENT_THING, 'story': story, 'seed': seed, 'template': template, 'panels': panels,
        'meme': meme, 'dressing': {'hero': hero, 'string': string}, 'assets': refs, 'credits': [a['credit'] for a in refs.values()],
        'headline_box': [64, 1168, 1016, 1420], 'source_box': [544, 432, 1016, 483],
        'credits_box': [72, 1441, 1008, 1483],
        'polish': {'masthead_box': list(MASTHEAD_BOX), 'kicker_box': [72, 1131, 1008, 1168],
                   'kicker': kicker_for(story), 'cover_credit': short_credit(primary),
                   'template_weights': weights, 'fragment_weights': palette_weights,
                   'contrast_floor': FRAGMENT_CONTRAST},
    }


def _image(ref, folder, size, *, style=None, crop=None):
    path = (folder if ref['kind'] == 'photo' else ROOT) / ref['path']
    if brand.sha(path) != ref['sha256']:
        raise ValueError(f'{ref["id"]}: collage input changed')
    with Image.open(path) as source:
        source = ImageOps.exif_transpose(source).convert('RGB')
        if crop:
            width, height = source.size
            left, top = (round(x * .34 * span / 100) for x, span in zip(crop, source.size))
            source = source.crop((left, top, left + max(1, round(width * .66)), top + max(1, round(height * .66))))
        img = ImageOps.fit(source, size, method=Image.Resampling.LANCZOS, centering=tuple(ref['focal_point']))
    if style == 'deep_red':
        tone = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)
        tone = tone.point([int(255 * (value / 255) ** 1.6) for value in range(256)])
        return ImageOps.colorize(tone, '#240705', '#EBA091', PALETTE['red'], midpoint=168)
    if style in ('grayscale', 'red', 'blue'):
        shade = '#252525' if style == 'grayscale' else PALETTE[style]
        img = ImageOps.colorize(ImageOps.grayscale(img), shade, PALETTE['newsprint'])
    return img


def _text(image, copy, box, *, role, size, minimum, ink, ground, highlight=False, limit=None):
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = box
    for point in range(size, minimum - 1, -1):
        face = brand.current_font(role, point)
        try:
            lines = brand.wrap(draw, copy, face, right - x - 12)
        except ValueError:
            continue
        if (limit is not None and len(lines) > limit) or len(lines) * (point + 4) > bottom - y:
            continue
        # Line advance is not a glyph bound: descenders can extend below it.
        measured = []
        line_y = y
        for line in lines:
            position = (x + 5, line_y)
            bounds = draw.textbbox(position, line, font=face, anchor='lt')
            left, top, edge, base = bounds
            if not (x <= left <= edge <= right and y <= top <= base <= bottom):
                break
            measured.append((line, position, bounds))
            line_y += point + 4
        else:
            break
    else:
        raise ValueError(f'Collage text does not fit its measured box: {copy[:100]}')
    rows = []
    for line, position, bounds in measured:
        draw.text(position, line, font=face, anchor='lt', fill=ink)
        rows.append({'text': line, 'box': list(box), 'bounds': list(bounds), 'size': point, 'weight': 700,
                     'foreground': ink, 'background': ground, 'highlight': highlight})
    return rows


def fragment_delta(fragment, ground):
    return abs(ImageStat.Stat(fragment.convert('L')).mean[0] - ImageStat.Stat(ground.convert('L')).mean[0])


def _contrast_fragment(fragment, ground):
    if fragment_delta(fragment, ground) >= FRAGMENT_CONTRAST:
        return fragment
    corrected = max((ImageEnhance.Brightness(fragment).enhance(factor) for factor in (.55, 1.6)),
                    key=lambda image: fragment_delta(image, ground))
    if fragment_delta(corrected, ground) < FRAGMENT_CONTRAST:
        # A lifted grayscale print is preferable to an invisible fragment on a dark hero.
        corrected = max((Image.blend(fragment, Image.new('RGB', fragment.size, color), .45)
                         for color in ('black', 'white')), key=lambda image: fragment_delta(image, ground))
    if fragment_delta(corrected, ground) < FRAGMENT_CONTRAST:
        raise ValueError('Collage fragment failed its luminance contrast floor')
    return corrected


def _panel(image, panel, assets, folder, variant, i):
    x, y, right, bottom = panel['box']
    size = (right - x, bottom - y)
    colors = ('blue', 'red')
    style = 'grayscale' if variant == 'classical_band' else (colors[i % 2] if assets[panel['id']]['kind'] == 'art' else None)
    if 'border' in panel:
        inset = panel['border']
        width, height = size
        print_ = Image.new('RGBA', size)
        # Keep the corners inside the reserved rectangle at every planned angle.
        gutter = 15
        print_width, print_height = width - 2 * gutter, height - 2 * gutter
        paper = Image.new('RGBA', (print_width, print_height), PALETTE['white'])
        tear = Image.new('L', paper.size)
        ImageDraw.Draw(tear).polygon([(0, 5), (print_width - 3, 0), (print_width - 1, print_height - 7),
                                     (print_width // 2, print_height - 1), (2, print_height - 5)], fill=255)
        palette = panel.get('palette')
        if palette:
            style = 'deep_red' if palette == 'red' else palette
        art = _image(assets[panel['id']], folder, (print_width - 2 * inset, print_height - 2 * inset),
                     crop=panel['crop'], style=style)
        if palette:
            art = _contrast_fragment(art, image.crop(panel['box']))
        paper.paste(art, (inset, inset))
        paper.putalpha(tear)
        print_.alpha_composite(paper, (gutter, gutter))
        print_ = print_.rotate(panel['angle'], resample=Image.Resampling.BICUBIC)
        tape = Image.new('RGBA', size)
        for corner in panel['tape']:
            px = 4 if corner.endswith('l') else width - 57
            py = 13 if corner.startswith('t') else height - 33
            ImageDraw.Draw(tape).polygon([(px, py+7), (px+49, py), (px+53, py+19), (px+4, py+25)],
                                        fill=(*brand.rgb(PALETTE['newsprint']), 196))
        print_.alpha_composite(tape)
        image.alpha_composite(print_, (x, y))
        return
    picture = _image(assets[panel['id']], folder, size, style=style)
    if 'secondary' in panel:
        left_width = size[0] // 2
        art = _image(assets[panel['secondary']], folder, (left_width, size[1]), style='grayscale')
        picture.paste(art, (0, 0))
    angle = panel['angle']
    if angle:
        width, height = size
        mask = Image.new('L', size)
        ImageDraw.Draw(mask).polygon([(0, 11), (width-7, 0), (width-1, height-13),
                                     (width//2, height-1), (0, height-8)], fill=255)
        picture.putalpha(mask)
        picture = picture.rotate(angle, resample=Image.Resampling.BICUBIC)
    image.paste(picture, (x, y), picture if picture.mode == 'RGBA' else None)


def _chip(image, layout):
    draw = ImageDraw.Draw(image)
    box = layout['source_box']
    draw.rectangle(box, fill=PALETTE['red'])
    return _text(image, ' / '.join(layout['story']['sources']), (box[0] + 10, box[1] + 12, box[2] - 8, box[3]),
                 role='mono', size=22, minimum=13, ink=PALETTE['white'], ground=PALETTE['red'], limit=1)


def _masthead(image, layout):
    box = layout['polish']['masthead_box']
    x, y, right, bottom = box
    classical = layout['template'] == 'classical_band'
    base = PALETTE['black'] if classical else PALETTE['white']
    ink = PALETTE['white'] if classical else PALETTE['red']
    ImageDraw.Draw(image).rectangle(box, fill=base)
    return _text(image, brand.CURRENT_MASTHEAD, (x + 12, y + 6, right - 10, bottom), role='condensed',
                 size=48, minimum=40, ink=ink, ground=base, limit=1)


def render(layout, folder, *, stage='cover', meme_angle=0):
    """Return a full-size transparent opening plate and measured text entries."""
    image = Image.new('RGBA', PORTRAIT)
    draw = ImageDraw.Draw(image)
    variant = layout['template']
    ground = PALETTE['black'] if variant == 'classical_band' else PALETTE['newsprint']
    light = PALETTE['white'] if variant == 'classical_band' else PALETTE['ink']
    polish = layout.get('polish')
    headline_face = 'condensed' if layout['story']['lane'] in ('Tech Origins', 'Tech Scandals') else 'news-serif'
    if stage == 'strap':
        draw.rectangle((64, 425, 1016, 672), fill=ground)
        text = _chip(image, layout)
        if polish:
            text += _masthead(image, layout)
        text += _text(image, layout['story']['headline'], (78, 510, 1000, 670), role=headline_face,
                      size=66, minimum=30, ink=light, ground=ground, highlight=True)
        draw.rectangle((64, 671, 1016, 675), fill=PALETTE['blue'])
        return image, text
    dressing = layout.get('dressing')
    hero = dressing['hero'] if dressing else None
    if hero:
        plate = _image(layout['assets'][hero['id']], folder, PORTRAIT, style='grayscale')
        vignette = Image.radial_gradient('L').resize(PORTRAIT).point(
            [value * hero['vignette'] // 255 for value in range(256)])
        plate = Image.composite(Image.new('RGB', PORTRAIT, PALETTE['black']), plate, vignette)
        image.paste(plate, (0, 0))
        draw.rectangle((64, 432, 522, 522 if polish else 490), fill=ground)
        draw.rectangle((64, 1433 if polish else 1333, 1016, 1501), fill=ground)
    else:
        draw.rectangle((0, COVER_TOP, PORTRAIT[0], COVER_TOP + FEED[1] - 1), fill=ground)
    draw.rectangle((42, 414, 1038, 420), fill=PALETTE['red'])
    draw.rectangle((42, 1492, 1038, 1498), fill=PALETTE['blue'])
    for i, panel in enumerate(layout['panels']):
        _panel(image, panel, layout['assets'], folder, variant, i)
    if dressing:
        string = dressing['string']
        draw.line([tuple(point) for point in string['points']], fill=PALETTE['red'], width=string['width'], joint='curve')
        for panel in layout['panels']:
            px, py = panel['pin']
            draw.ellipse((px-7, py-7, px+7, py+7), fill=PALETTE['red'], outline=PALETTE['white'], width=2)
    text = _chip(image, layout)
    if polish:
        text += _masthead(image, layout)
    date_box = (68, 492, 520, 522) if polish else (68, 442, 520, 488)
    text += _text(image, layout['story']['date'], date_box, role='mono',
                  size=23, minimum=17, ink=light, ground=ground, limit=1)
    if variant != 'classical_band' and not polish:
        draw.rectangle((75, 510, 176, 543), fill=PALETTE['yellow'])
        draw.polygon([(522, 520), (597, 535), (594, 525), (622, 543), (589, 558), (592, 546), (520, 531)],
                     fill=PALETTE['red'])
    if stage == 'art':
        return image, text
    headline = layout['headline_box']
    black = PALETTE['black']
    ink = PALETTE['yellow'] if variant == 'photo_stack' else PALETTE['white']
    if polish:
        kicker = polish['kicker']
        if not isinstance(kicker, str) or not kicker.strip():
            raise ValueError('Cover kicker must contain an editorial line')
        x, y, right, bottom = polish['kicker_box']
        kicker_base = PALETTE['white'] if variant == 'classical_band' else black
        kicker_ink = PALETTE['red'] if variant == 'classical_band' else PALETTE['yellow']
        draw.rectangle((x, y, right, bottom), fill=kicker_base)
        text += _text(image, kicker.upper(), (x + 8, y + 5, right - 8, bottom), role='condensed',
                      size=29, minimum=18, ink=kicker_ink, ground=kicker_base, limit=1)
    draw.rectangle(headline, fill=black)
    title_box = (80, 1184, 1001, 1414) if polish else (80, 1110, 1001, 1323)
    text += _text(image, layout['story']['headline'], title_box,
                  role=headline_face,
                  size=86, minimum=32, ink=ink, ground=black, highlight=True)
    if layout['meme'] and stage != 'headline':
        meme = layout['meme']
        x, y, r, b = meme['box']
        label_height = 80 if polish else 40
        picture = _image(layout['assets'][meme['id']], folder, (r-x-12, b-y-label_height),
                         style='deep_red' if polish else 'blue')
        sticker = Image.new('RGBA', (r-x, b-y), PALETTE['white'])
        sticker.paste(picture, (6, 6))
        label_box = (10, b-y-72, r-x-8, b-y-4) if polish else (5, b-y-31, r-x-3, b-y-4)
        label = _text(sticker, meme['caption'], label_box, role='condensed',
                      size=62 if polish else 22, minimum=MEME_LABEL_MINIMUM if polish else 13,
                      ink=black, ground=PALETTE['white'], limit=1)
        if polish:
            if r-x < MEME_SIZE[0] or b-y < MEME_SIZE[1]:
                raise ValueError('Meme inset is below the readability floor')
            for row in label:
                for key in ('box', 'bounds'):
                    row[key] = [coord + (x if i % 2 == 0 else y) for i, coord in enumerate(row[key])]
            text += label
        sticker = sticker.rotate(meme_angle, resample=Image.Resampling.BICUBIC)
        image.paste(sticker, (x, y), sticker)
    text += _text(image, polish['cover_credit'] if polish else ' · '.join(layout['credits']), layout['credits_box'],
                  role='mono', size=22, minimum=15, ink=light, ground=ground, limit=1 if polish else None)
    return image, text


def render_receipts(layout):
    img = Image.new('RGB', PORTRAIT, PALETTE['black'])
    draw = ImageDraw.Draw(img)
    draw.rectangle((42, 414, 1038, 1498), fill=PALETTE['newsprint'])
    draw.rectangle((64, 433, 1016, 445), fill=PALETTE['red'])
    rows = []
    entries = (
        ('RECEIPTS', (72, 492, 1008, 635), 'condensed', 126, 80),
        ('Sources: ' + ' / '.join(layout['story']['sources']), (72, 679, 1008, 766), 'mono', 33, 23),
        ('Art and photography: ' + ' · '.join(layout['credits']), (72, 787, 1008, 1119), 'mono', 25, 18),
        ('@cronispherenews', (72, 1145, 1008, 1250), 'condensed', 86, 66),
        ('NO SACRED COWS.', (72, 1301, 1008, 1440), 'news-serif', 61, 50),
    )
    for copy, box, face, size, minimum in entries:
        rows += _text(img, copy, box, role=face, size=size, minimum=minimum,
                      ink=PALETTE['ink'], ground=PALETTE['newsprint'])
    return img, rows


def save_card(image, destination, layout, text, *, kind, photo=None):
    image.save(destination, **({'quality': 96, 'subsampling': 0} if destination.suffix == '.jpg' else {}))
    report = {
        'tokens': brand.current_tokens(), 'kind': kind, 'size': list(image.size),
        'layout': layout['template'] if kind == 'cover' else 'current_receipts',
        'plan_sha256': digest(layout), 'text': text, 'sha256': brand.sha(destination),
        'lane': ('DAILY BRIEF' if layout['story']['lane'] in ('Hot News', 'After the Close') else layout['story']['lane'].upper()), 'credits': layout['credits'],
        'source_box': layout['source_box'] if kind == 'cover' else None, 'photo': photo,
    }
    if kind == 'cover' and layout.get('polish'):
        report['polish'] = layout['polish']
    destination.with_suffix('.brand.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    brand.validate_card(destination, report)
    return destination


def cover(layout, folder, size=FEED, *, frame=None):
    layer, rows = render(layout, folder)
    plate = layer if frame is None else frame
    canvas = Image.new('RGB', PORTRAIT, PALETTE['black'])
    canvas.paste(plate.convert('RGB'), (0, 0), plate.getchannel('A') if plate.mode == 'RGBA' else None)
    if size == FEED:
        offset = COVER_TOP
        canvas = canvas.crop((0, offset, 1080, offset + 1350))
        for row in rows:
            for field in ('box', 'bounds'):
                row[field] = [value - offset if i % 2 else value for i, value in enumerate(row[field])]
    return canvas, rows


def caption(layout, fact, consequence, *, attributed_to, credits=(), marker=''):
    story = layout['story']
    lead = layout['polish']['kicker'] if layout.get('polish') else kicker_for(story)
    lines = [lead, f"{fact} — Reporting by {' and '.join(dict.fromkeys(attributed_to))}."]
    if consequence and not consequence.startswith('Reported by '):
        from tools.post_contract import require_distinct_why
        try:
            require_distinct_why(fact, consequence)
        except ValueError:
            pass
        else:
            lines.append(consequence)
    lines += ['Source: ' + '; '.join(story['sources']), 'Art: ' + ' · '.join(layout['credits']), *credits]
    if marker:
        lines.append(marker)
    result = '\n\n'.join(lines)
    if len(result) > 2200:
        raise ValueError('Complete caption exceeds Instagram’s limit')
    return result


def validate_card(path, report):
    safe = brand.REEL_CROP_SAFE
    sx, sy, sr, sb = safe
    if report['size'] == list(FEED):
        sy -= COVER_TOP
        sb -= COVER_TOP
    with Image.open(path) as img:
        if list(img.size) != report['size'] or img.size not in (PORTRAIT, FEED):
            raise ValueError('Wrong Current Thing canvas')
        if report['kind'] == 'cover':
            left, top, _, _ = report['source_box']
            y = top + 4 - (COVER_TOP if img.size == FEED else 0)
            actual = img.convert('RGB').getpixel((left + 6, y))
            if max(abs(a-b) for a, b in zip(actual, brand.rgb(PALETTE['red']))) > 40:
                raise ValueError('Missing red source chip pixels')
    if report.get('polish'):
        decoration = report['polish']
        rows = [row['text'] for row in report['text']]
        for expected in (brand.CURRENT_MASTHEAD, decoration['kicker'].upper(), decoration['cover_credit']):
            if rows.count(expected) != 1:
                raise ValueError('Masthead, kicker and cover credit each need one measured line')
    if not report['text'] or not report['credits']:
        raise ValueError('Missing collage text or asset credits')
    for row in report['text']:
        x, y, r, b = row['bounds']
        left, top, right, bottom = row['box']
        if not (sx <= left <= x <= r <= right <= sr and sy <= top <= y <= b <= bottom <= sb):
            raise ValueError(f'Current Thing text outside its measured crop-safe box: {row["text"]}')
        if brand.contrast(row['foreground'], row['background']) < brand.MIN_CONTRAST:
            raise ValueError('Current Thing text contrast below threshold')
    if report['kind'] == 'cover' and not report['photo']:
        raise ValueError('Cover is missing reviewed topic photo provenance')
    return report


def make_story(story_id, lane, day, headline, sources, narration):
    return {'id': story_id, 'lane': lane, 'date': day, 'headline': headline,
            'sources': list(dict.fromkeys(sources)), 'tags': editorial_tags(headline, narration)}


def with_photo(folder, media, meta, i):
    from tools.tech_video_review import extract_reviewed_cover

    filename = 'cover_footage_frame.jpg' if i == 0 else f'collage_photo_{i}.jpg'
    photo = folder / filename
    relevance = extract_reviewed_cover(media, meta['visual_review'], photo)
    return {**photo_asset(photo, meta, i), 'frame_proof': relevance}, relevance


def _validate_dressing(panels, string, protected):
    sx, sy, sr, sb = brand.REEL_CROP_SAFE
    for panel in panels:
        x, y, right, bottom = panel['box']
        if (panel['pin'] != [(x + right) // 2, (y + bottom) // 2] or not 8 <= panel['border'] <= 16
                or not 1 <= len(panel['tape']) <= 2 or not set(panel['tape']) <= {'tl', 'tr', 'bl', 'br'}
                or len(panel['crop']) != 2 or any(not 24 <= value <= 76 for value in panel['crop'])
                or min(right - x, bottom - y) <= 2 * (15 + panel['border'])):
            raise ValueError('Invalid print border, tape, pin or crop')
    order, points = string['order'], string['points']
    if (sorted(order) != list(range(len(panels))) or string['width'] not in (2, 3)
            or any(not (sx <= x <= sr and sy <= y <= sb) for x, y in points)):
        raise ValueError('Invalid red string route')
    path = iter(points)
    if not all(pin in path for pin in (panels[i]['pin'] for i in order)):
        raise ValueError('Red string must connect all pins in plan order')
    if any(_hits_segment(a, b, box) for a, b in zip(points, points[1:]) for box in protected):
        raise ValueError('Red string intersects a protected zone')


def validate_layout(layout, *, visuals=None, photo_proof=None):
    sx, sy, sr, sb = brand.REEL_CROP_SAFE
    if (layout.get('version') != brand.CURRENT_THING or layout.get('template') not in TEMPLATES
            or len(layout['story']['sources']) < 1 or set(layout['story']['tags']) - EMOTIONS.keys()):
        raise ValueError('Invalid Current Thing plan')
    dressing = layout.get('dressing')
    counts = ({'classical_band': (2, 3), 'combine_collage': (5, 7), 'photo_stack': (5, 9)}
              if dressing else {'classical_band': (1, 1), 'combine_collage': (3, 3), 'photo_stack': (6, 6)})
    minimum, maximum = counts[layout['template']]
    panels, meme = layout['panels'], layout['meme']
    polish = layout.get('polish')
    if polish:
        minimum = min(minimum, len(layout['assets']) - bool(meme) - bool(dressing['hero']))
        if layout['template'] == 'photo_stack':
            maximum = 9
        if (tuple(polish['masthead_box']) != MASTHEAD_BOX or polish['contrast_floor'] != FRAGMENT_CONTRAST
                or layout['source_box'][0] < MASTHEAD_BOX[2] or not polish['kicker'].strip()):
            raise ValueError('Invalid masthead, source chip or kicker placement')
        if meme and (meme['box'][2] - meme['box'][0] < MEME_SIZE[0]
                     or meme['box'][3] - meme['box'][1] < MEME_SIZE[1]
                     or meme['label_minimum'] != MEME_LABEL_MINIMUM):
            raise ValueError('Meme inset is below the readability floor')
    if not minimum <= len(panels) <= maximum:
        raise ValueError('Wrong number of collage panels')
    boxes = panels + ([meme] if meme else [])
    protected = [layout[k] for k in ('headline_box', 'source_box', 'credits_box')]
    if polish:
        protected += [polish['masthead_box'], polish['kicker_box']]
    if meme:
        protected.append(meme['box'])
    for i, item in enumerate(boxes):
        x, y, r, b = item['box']
        angle_limit = 6 if item is meme else (8 if dressing and layout['template'] == 'combine_collage' else 5)
        if not (sx <= x < r <= sr and sy <= y < b <= layout['headline_box'][1] <= sb
                and abs(item['angle']) <= angle_limit):
            raise ValueError('Collage panel intersects the headline or exceeds the crop-safe area')
        if dressing and any(x < pr and px < r and y < pb and py < b
                            for px, py, pr, pb in (protected[:-1] if item is meme else protected)):
            raise ValueError('Collage panel intersects a protected zone')
        for prior in boxes[:i]:
            px, py, pr, pb = prior['box']
            if (x <= (px+pr)/2 <= r and y <= (py+pb)/2 <= b
                    or px <= (x+r)/2 <= pr and py <= (y+b)/2 <= pb):
                if dressing or not (item is meme and x > (px+pr)/2):
                    raise ValueError('Overlapping collage panel centers')
    if dressing:
        hero = dressing['hero']
        if (layout['template'] == 'classical_band') != bool(hero) or (hero and not 105 <= hero['vignette'] <= 155):
            raise ValueError('Invalid classical hero plate')
        _validate_dressing(panels, dressing['string'], protected)
    used = {p['id'] for p in boxes} | {p['secondary'] for p in boxes if 'secondary' in p}
    if dressing and dressing['hero']:
        used.add(dressing['hero']['id'])
    assets = layout['assets']
    if polish:
        ids = [panel['id'] for panel in boxes]
        if dressing['hero']:
            ids.append(dressing['hero']['id'])
        seen = set()
        for key in ids:
            signatures = asset_identity(assets[key])
            if seen.intersection(signatures):
                raise ValueError(f'{key}: repeated collage asset')
            seen.update(signatures)
    if used != assets.keys() or set(layout['credits']) != {a['credit'] for a in assets.values()}:
        raise ValueError('Collage credits or asset hashes are incomplete')
    for key, asset in assets.items():
        curated = asset['kind'] != 'photo'
        _asset_metadata(asset, curated=curated)
        if curated:
            if library().get(key) != asset:
                raise ValueError(f'{key}: supplied art or meme differs from the vendored source record')
        elif visuals is not None:
            if not re.fullmatch(r'[a-f0-9]{64}', str(asset.get('sha256', ''))):
                raise ValueError(f'{key}: missing collage photo hash')
            if type(asset.get('scene')) is not int or not 0 <= asset['scene'] < len(visuals):
                raise ValueError(f'{key}: no corresponding reviewed footage')
            meta = visuals[asset['scene']]
            if any(asset[k] != meta.get(name) for k, name in
                   [('source_url', 'stock_url'), ('credit', 'stock_author'), ('license', 'stock_license'),
                    ('license_url', 'stock_license_url')]):
                raise ValueError(f'{key}: collage photo differs from reviewed footage provenance')
            frame = asset.get('frame_proof', {})
            review = meta['visual_review']
            if (frame.get('reviewed') is not True or frame.get('photo_sha256') != asset['sha256']
                    or frame.get('media_sha256') != review['media_sha256']
                    or {'at_seconds': frame.get('at_seconds'), 'frame_sha256': frame.get('frame_sha256')}
                    not in review['frames']):
                raise ValueError(f'{key}: collage photo is missing its reviewed frame binding')
    if photo_proof is not None and assets['photo_0']['sha256'] != photo_proof['photo_sha256']:
        raise ValueError('Collage is not bound to the reviewed opening photo')
    return layout


def preview_requested(publish_key):
    import os

    return (os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch'
            and os.getenv(publish_key, 'false').lower() != 'true')


def requested(publish_key):
    import os

    return (os.getenv('REEL_BRAND_VERSION', PUBLISHING_VERSION) == brand.CURRENT_THING
            or preview_requested(publish_key))


def require_approved_for_publish(uses_current):
    import os

    if uses_current and os.getenv('REEL_BRAND_VERSION', PUBLISHING_VERSION) != brand.CURRENT_THING:
        raise ValueError('Current Thing is in preview; the v4 publishing rollout has not been enabled')
