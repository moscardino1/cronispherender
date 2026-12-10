"""Deterministic picture, typography and provenance for the Current Thing reels."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import random
import re
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps

from tools import brand

ROOT = Path(__file__).resolve().parents[1]
PALETTE = brand.CURRENT_PALETTE
PORTRAIT = (1080, 1920)
FEED = (1080, 1350)
COVER_SECOND = 1.2
COVER_TOP = 200
RECEIPTS_SECONDS = 1.2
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


def _make_panels(rng, template, visual_ids):
    if template == 'classical_band':
        return [{'id': visual_ids[0], 'box': [64, 500, 1016, 1080], 'angle': 0}]
    boxes = (
        [[80, 535, 606, 1080], [639, 543, 992, 793], [639, 823, 992, 1073]]
        if template == 'combine_collage' else
        [[70 + col * 310, 524 + row * 272, 390 + col * 310, 810 + row * 272]
         for row in range(2) for col in range(3)]
    )
    return [{'id': visual_ids[i % len(visual_ids)], 'box': box, 'angle': rng.choice((-5, -3, 0, 3, 5))}
            for i, box in enumerate(boxes)]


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
    lane = story['lane']
    options = ['combine_collage'] if lane in {'Tech Origins', 'Tech Scandals'} else ['classical_band', 'combine_collage']
    if lane in {'Hot News', 'Daily Brief'} and len(photos) + len(art_matches) >= 5:
        options.append('photo_stack')
    template = template or rng.choice(options)
    if template not in TEMPLATES:
        raise ValueError('Unknown collage layout')
    arts = []
    if art_matches:
        arts = rng.sample(art_matches, k=1)
    refs = {a['id']: a for a in [*photos, *arts]}
    # The topic photo always anchors the cover. The classical treatment pairs
    # found art with this photo in one panel so visual proof remains relevant.
    visual_ids = [photos[0]['id'], *(a['id'] for a in arts), *(a['id'] for a in photos[1:])]
    panels = _make_panels(rng, template, visual_ids)
    if template == 'classical_band' and arts:
        panels[0]['secondary'] = arts[0]['id']
    meme = None
    if arts and meme_matches:
        asset = rng.choice(meme_matches)
        refs[asset['id']] = asset
        meme = {'id': asset['id'], 'caption': EMOTIONS[next(tag for tag in asset['tags'] if tag in tags)],
                'box': [837, 908, 1008, 1072], 'angle': 6}
        if template == 'classical_band':
            meme['box'] = [779, 888, 987, 1052]
        elif template == 'photo_stack':
            meme['box'] = [874, 926, 1012, 1080]
    used = {p['id'] for p in panels} | {p['secondary'] for p in panels if 'secondary' in p}
    if meme:
        used.add(meme['id'])
    refs = {key: asset for key, asset in refs.items() if key in used}
    return {
        'version': brand.CURRENT_THING, 'story': story, 'seed': seed, 'template': template, 'panels': panels,
        'meme': meme, 'assets': refs, 'credits': [a['credit'] for a in refs.values()],
        'headline_box': [64, 1094, 1016, 1328], 'source_box': [544, 433, 1016, 485],
        'credits_box': [72, 1339, 1008, 1496],
    }


def _image(ref, folder, size, *, style=None):
    path = (folder if ref['kind'] == 'photo' else ROOT) / ref['path']
    if brand.sha(path) != ref['sha256']:
        raise ValueError(f'{ref["id"]}: collage input changed')
    with Image.open(path) as source:
        img = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'), size,
                           method=Image.Resampling.LANCZOS, centering=tuple(ref['focal_point']))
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
        if (limit is None or len(lines) <= limit) and len(lines) * (point + 4) <= bottom - y:
            break
    else:
        raise ValueError(f'Collage text does not fit its measured box: {copy[:100]}')
    rows = []
    for line in lines:
        bounds = draw.textbbox((x + 5, y), line, font=face, anchor='lt')
        draw.text((x + 5, y), line, font=face, anchor='lt', fill=ink)
        rows.append({'text': line, 'box': list(box), 'bounds': list(bounds), 'size': point, 'weight': 700,
                     'foreground': ink, 'background': ground, 'highlight': highlight})
        y += point + 4
    return rows


def _panel(image, panel, assets, folder, variant, i):
    x, y, right, bottom = panel['box']
    size = (right - x, bottom - y)
    colors = ('blue', 'red')
    style = 'grayscale' if variant == 'classical_band' else (colors[i % 2] if assets[panel['id']]['kind'] == 'art' else None)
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


def render(layout, folder, *, stage='cover', meme_angle=0):
    """Return a full-size transparent opening plate and measured text entries."""
    image = Image.new('RGBA', PORTRAIT)
    draw = ImageDraw.Draw(image)
    variant = layout['template']
    ground = PALETTE['black'] if variant == 'classical_band' else PALETTE['newsprint']
    light = PALETTE['white'] if variant == 'classical_band' else PALETTE['ink']
    headline_face = 'condensed' if layout['story']['lane'] in ('Tech Origins', 'Tech Scandals') else 'news-serif'
    if stage == 'strap':
        draw.rectangle((64, 425, 1016, 672), fill=ground)
        text = _chip(image, layout)
        text += _text(image, layout['story']['headline'], (78, 510, 1000, 670), role=headline_face,
                      size=66, minimum=30, ink=light, ground=ground, highlight=True)
        draw.rectangle((64, 671, 1016, 675), fill=PALETTE['blue'])
        return image, text
    draw.rectangle((0, COVER_TOP, PORTRAIT[0], COVER_TOP + FEED[1] - 1), fill=ground)
    draw.rectangle((42, 414, 1038, 420), fill=PALETTE['red'])
    draw.rectangle((42, 1492, 1038, 1498), fill=PALETTE['blue'])
    for i, panel in enumerate(layout['panels']):
        _panel(image, panel, layout['assets'], folder, variant, i)
    text = _chip(image, layout)
    text += _text(image, layout['story']['date'], (68, 442, 520, 488), role='mono',
                  size=23, minimum=17, ink=light, ground=ground, limit=1)
    if variant != 'classical_band':
        draw.rectangle((75, 510, 176, 543), fill=PALETTE['yellow'])
        draw.polygon([(522, 520), (597, 535), (594, 525), (622, 543), (589, 558), (592, 546), (520, 531)],
                     fill=PALETTE['red'])
    if stage == 'art':
        return image, text
    headline = layout['headline_box']
    black = PALETTE['black']
    ink = PALETTE['yellow'] if variant == 'photo_stack' else PALETTE['white']
    draw.rectangle(headline, fill=black)
    text += _text(image, layout['story']['headline'], (80, 1110, 1001, 1323),
                  role=headline_face,
                  size=86, minimum=32, ink=ink, ground=black, highlight=True)
    if layout['meme'] and stage != 'headline':
        meme = layout['meme']
        x, y, r, b = meme['box']
        picture = _image(layout['assets'][meme['id']], folder, (r-x-12, b-y-40), style='blue')
        sticker = Image.new('RGBA', (r-x, b-y), PALETTE['white'])
        sticker.paste(picture, (6, 6))
        _text(sticker, meme['caption'], (5, b-y-31, r-x-3, b-y-4), role='condensed',
              size=22, minimum=13, ink=black, ground=PALETTE['white'], limit=1)
        sticker = sticker.rotate(meme_angle, resample=Image.Resampling.BICUBIC)
        image.paste(sticker, (x, y), sticker)
    text += _text(image, ' · '.join(layout['credits']), layout['credits_box'],
                  role='mono', size=22, minimum=15, ink=light, ground=ground)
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
        ('Art and photography: ' + ' · '.join(layout['credits']), (72, 802, 1008, 1040), 'mono', 25, 18),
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
    hook = {
        'point_click': 'Apparently the easy part was clicking.',
        'bureaucrat': 'Please hold for the paperwork.',
        'founder_messiah': 'Cue the vision deck.',
        'safety_theatre': 'Put it on the checklist.',
        'bagholder': 'Read the fine print.',
        'tower': 'One more layer should do it.',
    }
    lead = next((hook[tag] for tag in story['tags'] if tag in hook), 'Cue the press release.')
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


def validate_layout(layout, *, visuals=None, photo_proof=None):
    sx, sy, sr, sb = brand.REEL_CROP_SAFE
    if (layout.get('version') != brand.CURRENT_THING or layout.get('template') not in TEMPLATES
            or len(layout['story']['sources']) < 1 or set(layout['story']['tags']) - EMOTIONS.keys()):
        raise ValueError('Invalid Current Thing plan')
    expected_count = {'classical_band': 1, 'combine_collage': 3, 'photo_stack': 6}
    if len(layout['panels']) != expected_count[layout['template']]:
        raise ValueError('Wrong number of collage panels')
    boxes = layout['panels'] + ([layout['meme']] if layout['meme'] else [])
    for i, item in enumerate(boxes):
        x, y, r, b = item['box']
        if not (sx <= x < r <= sr and sy <= y < b <= layout['headline_box'][1] <= sb
                and abs(item['angle']) <= (6 if 'caption' in item else 5)):
            raise ValueError('Collage panel intersects the headline or exceeds the crop-safe area')
        for prior in boxes[:i]:
            px, py, pr, pb = prior['box']
            if (x <= (px+pr)/2 <= r and y <= (py+pb)/2 <= b
                    or px <= (x+r)/2 <= pr and py <= (y+b)/2 <= pb):
                # The inset can occupy a corner without obscuring its host's center.
                if not ('caption' in item and x > (px+pr)/2):
                    raise ValueError('Overlapping collage panel centers')
    used = {p['id'] for p in boxes} | {p['secondary'] for p in boxes if 'secondary' in p}
    assets = layout['assets']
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
