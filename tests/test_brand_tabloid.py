from copy import deepcopy
from io import BytesIO
import json
import shutil
import subprocess

from PIL import Image
import pytest

from tests.test_brand_v4 import photo, story
from tools import brand, brand_current as current
from tools.brand_preview import render_preview


@pytest.mark.parametrize('template, bounds', [
    ('classical_band', (2, 3)), ('combine_collage', (5, 7)), ('photo_stack', (5, 9)),
])
def test_dressing_density_and_clear_pin_routes(story, photo, template, bounds):
    counts = set()
    story = {**story, 'tags': ['point_click', 'tower', 'empire']}
    for seed in range(30):
        layout = current.plan({**story, 'id': str(seed)}, [photo], template=template)
        current.validate_layout(layout)
        panels = layout['panels']
        counts.add(len(panels))
        assert bounds[0] <= len(panels) <= bounds[1]
        assert all(8 <= p['border'] <= 16 and 1 <= len(p['tape']) <= 2 for p in panels)
        assert sorted(layout['dressing']['string']['order']) == list(range(len(panels)))
        if template == 'combine_collage':
            assert any(x < r2 and x2 < r and y < b2 and y2 < b
                       for i, (x, y, r, b) in enumerate(p['box'] for p in panels)
                       for x2, y2, r2, b2 in (p['box'] for p in panels[i + 1:]))
    if template != 'photo_stack':
        assert counts == set(range(bounds[0], bounds[1] + 1))


def test_full_bleed_hero_vignette_and_pin_pixels(story, photo, tmp_path):
    layout = current.plan(story, [photo], template='classical_band')
    hero = layout['dressing']['hero']
    plate, _ = current.render(layout, tmp_path)
    raw = current._image(layout['assets'][hero['id']], tmp_path, current.PORTRAIT, style='grayscale')
    for point in ((0, 0), (1079, 0), (0, 1919), (1079, 1919)):
        red, green, blue, alpha = plate.getpixel(point)
        assert alpha == 255
        assert sum((red, green, blue)) < sum(raw.getpixel(point))
    red = brand.rgb(current.PALETTE['red'])
    white = brand.rgb(current.PALETTE['white'])
    for panel in layout['panels']:
        assert plate.getpixel(tuple(panel['pin'])) == (*red, 255)
        crop = plate.crop(panel['box'])
        assert any(pixel == (*white, 255) for _, pixel in crop.getcolors(crop.width * crop.height))
    line = layout['dressing']['string']['points']
    x, y = [(p + q) // 2 for p, q in zip(line[0], line[1])]
    assert any(pixel == (*red, 255) for _, pixel in plate.crop((x-2, y-2, x+3, y+3)).getcolors())

    broken = deepcopy(layout)
    broken['dressing']['string']['points'].insert(1, [650, 450])
    with pytest.raises(ValueError, match='Red string intersects'):
        current.validate_layout(broken)


def test_dressed_cover_jpeg_and_plan_bytes_are_deterministic(story, photo, tmp_path):
    results = []
    for _ in range(2):
        layout = current.plan(story, [photo], template='combine_collage')
        image, _ = current.cover(layout, tmp_path)
        data = BytesIO()
        image.save(data, format='JPEG', quality=96, subsampling=0)
        results.append((json.dumps(layout).encode(), data.getvalue()))
    assert results[0] == results[1]


def test_real_still_preview_rejects_fixture_entries_by_id(photo, story, tmp_path):
    path = tmp_path / 'story.json'
    still = {**photo, 'id': 'story-fixture', 'license': 'cc0'}
    path.write_text(json.dumps({'story': story, 'stills': [still]}))
    with pytest.raises(ValueError, match='story-fixture: preview requires a real'):
        render_preview(path, tmp_path / 'preview')
    assert not (tmp_path / 'preview' / 'opening.mp4').exists()


def test_production_preview_emits_reel_dimensions_from_real_museum_still(story, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg unavailable')
    original = current.library()['met_371700']
    record = {**original, 'path': str(current.ROOT / original['path'])}
    path = tmp_path / 'story.json'
    path.write_text(json.dumps({'story': {**story, 'tags': ['tower']}, 'template': 'classical_band', 'stills': [record]}))

    output = tmp_path / 'preview'
    result = render_preview(path, output)
    with Image.open(result['cover']) as image:
        assert image.size == (1080, 1350)
    data = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,duration,codec_name',
        '-of', 'json', result['opening'],
    ]))
    stream = data['streams'][0]
    assert (stream['width'], stream['height'], stream['codec_name']) == (1080, 1920, 'h264')
    assert float(stream['duration']) == pytest.approx(3)
    layout = json.loads((output / 'plan.json').read_text())
    assert layout['assets']['photo_0']['original_id'] == original['id']
    assert all('fixture' not in asset['credit'].casefold() for asset in layout['assets'].values())
