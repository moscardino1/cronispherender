import json

from PIL import Image, ImageChops, ImageColor
import pytest

from tools import manual_photo_card as cover


def test_rotation_uses_all_colors_without_repeating_either_of_the_last_two():
    recent = []
    for i in range(40):
        story = f'example-{i}'
        tone = cover.select_color(story, tuple(recent))
        assert tone == cover.select_color(story, tuple(recent))
        assert tone not in recent[:2]
        recent.insert(0, tone)
    assert set(recent) == set(cover.PALETTE)
    assert cover.select_color('next after Webb', ('white', 'white')) != 'white'


def test_rotation_rejects_unexpected_history():
    with pytest.raises(ValueError):
        cover.select_color('example', ('chartreuse',))
    with pytest.raises(ValueError):
        cover.select_color('', ())


def test_background_is_only_layer_changed_and_content_fits_center_crop():
    photo = Image.new('RGB', (1500, 800), '#7B5143')
    title = 'SPACEX GIVES STARLINK’S RIVAL A RIDE'
    credit = 'ARCHIVE PHOTO: NASA'
    original = cover.render_photo_card(photo, title, credit, color='white')
    for tone, value in cover.PALETTE.items():
        variant = cover.render_photo_card(photo, title, credit, color=tone)
        assert variant.size == (1080, 1920)
        assert variant.getpixel((0, 0)) == ImageColor.getrgb(value)
        assert variant.crop(cover.GRID_CROP).size == (1080, 1440)
        for box in (cover.PHOTO_BOX, cover.SERIES_BOX, cover.TITLE_BOX, cover.CREDIT_BOX):
            x, y, r, b = box
            assert 0 < x < r < 1080 and 240 < y < b < 1680
            inset = (x+12, y+12, r-12, b-12)
            assert not ImageChops.difference(original.crop(inset), variant.crop(inset)).getbbox()


def test_preview_writes_exact_review_assets_once(tmp_path):
    photo = tmp_path / 'source.png'
    Image.new('RGB', (640, 360), '#7B5143').save(photo)
    out = tmp_path / 'draft'
    opts = ['--story-id', 'webb-next', '--recent', 'white', '--photo', str(photo),
            '--headline', 'New story headline', '--credit', 'Newsroom archive', '--out', str(out)]
    cover.main(opts)
    metadata = json.loads((out / 'cover_color.json').read_text())
    assert metadata['color'] != 'white'
    with Image.open(out / 'reel_cover.jpg') as jpeg, Image.open(out / 'grid_preview.png') as grid:
        assert jpeg.size == (1080, 1920)
        assert grid.size == (540, 720)
        assert not ImageChops.difference(grid, jpeg.crop(cover.GRID_CROP).resize((540,720), Image.Resampling.LANCZOS)).getbbox()
    with pytest.raises(FileExistsError):
        cover.main(opts)


def test_editorial_manual_cover_has_the_same_checked_pipeline_layout(tmp_path):
    from tools import hot_editorial
    source = tmp_path / 'still.jpg'
    Image.new('RGB', (1200, 640), '#7B5143').save(source)
    out = tmp_path / 'draft'
    cover.main(['--story-id', 'guitar', '--recent', '--photo', str(source), '--headline',
                'Quantum guitar', '--credit', 'Fixture stock credit', '--editorial-grid', '--out', str(out)])
    metadata = json.loads((out / 'cover_color.json').read_text())
    assert metadata['credit'] == 'Fixture stock credit' and metadata['layout'] == hot_editorial.CURRENT
    assert metadata['color'] is None
    with Image.open(out / 'reel_cover.jpg') as jpeg, Image.open(out / 'grid_preview.png') as grid:
        assert not ImageChops.difference(grid, jpeg.crop(cover.GRID_CROP).resize((540,720), Image.Resampling.LANCZOS)).getbbox()
