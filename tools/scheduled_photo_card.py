"""The cover-only photo-card variant of scheduled White Story."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from tools import brand, white_story
from tools.manual_photo_card import GRID_CROP, PALETTE, render_photo_card
from tools.reel_cover_colors import VERSION

LABELS = {'hot': 'HOT NEWS', 'news': None, 'tech_files': 'TECH FILES'}
PHOTO_FIELD = {'cover_photo': ('cover_footage_frame.jpg', 5_000_000)}


def planned(script):
    plan = script.get('rotating_photo_card')
    if plan is None:
        return None
    from tools.publishing_window import slot_for
    edition = script.get('edition')
    slot = slot_for(edition, script.get('slot', 'news'))
    if (not isinstance(plan, dict) or set(plan) != {'version', 'color'}
            or plan['version'] != VERSION or not isinstance(plan['color'], str) or plan['color'] not in PALETTE
            or script.get('presentation') != white_story.FORMAT or slot not in LABELS
            or not white_story.eligible(slot, edition) or script.get('pilot') or script.get('replay')):
        raise ValueError('Invalid rotating scheduled photo-card request')
    return slot, plan['color']


def render(photo_path, script, first_visual):
    slot, color = planned(script)
    credit = ' '.join(str(first_visual.get('stock_author') or '').split())
    if not credit:
        raise ValueError('Rotating photo-card requires the reviewed image credit')
    label = LABELS[slot] or white_story.story_series(script)
    prefix = 'ILLUSTRATIVE FRAME' if str(first_visual.get('stock_context', '')).lower().startswith('illustrative') else 'PHOTO'
    if first_visual.get("kind") == "credited_still":
        prefix = first_visual["stock_context"].upper()
    credit_line = prefix if script.get("manual_reel") else f"{prefix}: {credit}"
    from tools import hot_editorial
    with Image.open(photo_path) as original:
        if hot_editorial.v2(script):
            return hot_editorial.grid_cover(original, script)
        return render_photo_card(original, script['headline_claim']['text'], credit_line,
                                 color=color, series=label, preserve_photo=True,
                                 hot_meme=script.get("one_button_hot") == white_story.HOT_MEME)


def validate(folder, script, quality, visual):
    cover_path = Path(folder) / 'reel_cover.jpg'
    record = quality['brand']['cover']
    _, color = planned(script)
    photo_path = cover_path.with_name(PHOTO_FIELD['cover_photo'][0])
    limit = PHOTO_FIELD['cover_photo'][1]
    if (record.get('photo_card') != {'version': VERSION, 'color': color} or photo_path.is_symlink()
            or not photo_path.is_file() or not 0 < photo_path.stat().st_size <= limit
            or brand.sha(photo_path) != record['photo']['sha256']
            or brand.sha(cover_path) != record['sha256']):
        raise ValueError('Rotating cover bytes or reviewed source frame do not match')
    expected_jpeg = BytesIO()
    render(photo_path, script, visual).save(expected_jpeg, 'JPEG', quality=95)
    with Image.open(cover_path) as actual, Image.open(expected_jpeg) as expected:
        if actual.format != 'JPEG' or actual.size != white_story.SIZE:
            raise ValueError('Rotating cover must be a portrait JPEG')
        delta = ImageChops.difference(actual.convert('RGB'), expected.convert('RGB'))
        crop = delta.crop(GRID_CROP)
        sampled = crop.resize((36, 48), Image.Resampling.BOX)
        if max(ImageStat.Stat(delta).mean) > 1.8 or max(high for _, high in sampled.getextrema()) > 12:
            raise ValueError('Rotating cover does not match the approved photo-card pixels')
