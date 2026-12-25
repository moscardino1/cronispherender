"""Local, cover-only White Meme preview. No video, network or publishing."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from random import Random

from PIL import Image, ImageOps

from tools import white_story

PALETTE = {
    'pink': '#FF61B6',
    'white': '#FBFAF5',
    'black': '#141414',
    'yellow': '#FFE642',
    'red': '#F34740',
    'green': '#58E660',
}
VERSION = 'manual_photo_card_v1'
GRID_CROP = (0, 240, 1080, 1680)
PHOTO_BOX = (74, 435, 1006, 1187)
SERIES_BOX = (74, 335, 448, 412)
TITLE_BOX = (74, 1170, 1006, 1485)
CREDIT_BOX = (74, 1513, 684, 1584)


def select_color(story_id: str, recent_colors: tuple[str, ...]) -> str:
    """Shuffle with a preference for colors that have had less recent airtime."""
    story_id = story_id.strip()
    if not story_id:
        raise ValueError('A stable story ID is required')
    if any(key not in PALETTE for key in recent_colors):
        raise ValueError('Use cover palette keys, newest first')
    recent = recent_colors[:4]
    eligible = [key for key in PALETTE if key not in recent[:2]]
    weights = [1 if key in recent else 3 for key in eligible]
    return Random(VERSION + ':' + story_id).choices(eligible, weights=weights, k=1)[0]


def render_photo_card(photo, headline, credit, *, color, series='HOT NEWS', center=(.5, .5), preserve_photo=False, hot_meme=False):
    """Change only the paper. The photo and card elements retain their colors."""
    if color not in PALETTE:
        raise ValueError('Unknown cover background')
    if any(not text.strip() for text in (headline, credit, series)):
        raise ValueError('Headline, series and photo credit must be present')
    if len(center) != 2 or not all(0 <= coord <= 1 for coord in center):
        raise ValueError('Photo crop centering must be between 0 and 1')
    image = Image.new('RGB', white_story.SIZE, PALETTE[color])
    x, y, right, bottom = PHOTO_BOX
    photo = ImageOps.exif_transpose(photo).convert('RGB')
    if preserve_photo:
        # Scheduled proof binds the full reviewed frame. Don't cut into it to
        # make an unusually shaped source fill the card.
        bottom = TITLE_BOX[1]
        photo = ImageOps.contain(photo, (right-x, bottom-y), Image.Resampling.LANCZOS)
        image.paste(photo, (x+(right-x-photo.width)//2, y+(bottom-y-photo.height)//2))
    else:
        image.paste(ImageOps.fit(photo, (right-x, bottom-y), method=Image.Resampling.LANCZOS,
                                 centering=center), (x,y))
    white_story.card(image, series.upper(), SERIES_BOX, background=white_story.BLUE, ink='white', size=40,
                     role="mono" if hot_meme else None)
    white_story.card(image, headline.upper(), TITLE_BOX, cover=True, size=101,
                     background="#141414" if hot_meme else white_story.INK,
                     ink="white" if hot_meme else white_story.CREAM)
    white_story.card(image, credit.upper(), CREDIT_BOX, background='#E7EBFA', ink=white_story.INK, size=32)
    return image


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--story-id', required=True, help='Stable editorial story key')
    parser.add_argument('--recent', nargs='*', required=True, choices=tuple(PALETTE),
                        help='Confirmed manual photo-card colors, newest first. Pass empty for a new profile.')
    parser.add_argument('--photo', required=True, type=Path)
    parser.add_argument('--headline', required=True)
    parser.add_argument('--credit', required=True)
    parser.add_argument('--series', default='HOT NEWS')
    parser.add_argument('--center', type=float, nargs=2, default=(.5, .5))
    parser.add_argument('--out', required=True, type=Path, help='New directory for this exact review draft')
    parser.add_argument('--editorial-grid', action='store_true',
                        help='Use the Fresh Hot grid-safe cover layout and keep credits with the draft')
    args = parser.parse_args(argv)
    color = select_color(args.story_id, tuple(args.recent))
    with Image.open(args.photo) as photo:
        if args.editorial_grid:
            if args.series != 'HOT NEWS' or tuple(args.center) != (.5, .5):
                parser.error('--editorial-grid uses the Hot News masthead and its fixed subject framing')
            if not args.headline.strip() or not args.credit.strip():
                parser.error('--editorial-grid requires a headline and a credit')
            from tools.hot_editorial import grid_cover
            card = grid_cover(photo, {'scenes': [{'headline': args.headline}],
                                      'headline_claim': {'text': args.headline}})
        else:
            card = render_photo_card(photo, args.headline, args.credit, color=color,
                                     series=args.series, center=args.center)
    args.out.mkdir(parents=True, exist_ok=False)
    destination = args.out / 'reel_cover.jpg'
    card.save(destination, quality=95)
    with Image.open(destination) as encoded:
        encoded.crop(GRID_CROP).resize((540, 720), Image.Resampling.LANCZOS).save(args.out / 'grid_preview.png')
    manifest = {'version': VERSION, 'story_id': args.story_id, 'color': color, 'background': PALETTE[color],
                'cover_sha256': sha256(destination.read_bytes()).hexdigest()}
    if args.editorial_grid:
        manifest.update(layout='hot_editorial_v2', credit=args.credit, color=None, background=None)
    (args.out / 'cover_color.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
