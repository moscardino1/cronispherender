from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from PIL import Image
import pytest

from tests.test_brand_v4 import FIXTURES, photo, story
from tools import brand, brand_current as current
from tools.brand_preview import render_preview_set


@pytest.mark.parametrize('template', current.TEMPLATES)
def test_masthead_kicker_and_meme_readability(template, story, photo, tmp_path):
    layout = current.plan(story, [photo], template=template)
    current.validate_layout(layout)
    plate, rows = current.render(layout, tmp_path)
    _, cover_rows = current.cover(layout, tmp_path)
    masthead = next(row for row in rows if row['text'] == brand.CURRENT_MASTHEAD)
    cropped = next(row for row in cover_rows if row['text'] == brand.CURRENT_MASTHEAD)
    assert cropped['bounds'][1] == masthead['bounds'][1] - current.COVER_TOP
    assert layout['polish']['masthead_box'] == list(current.MASTHEAD_BOX)
    assert layout['source_box'][0] >= current.MASTHEAD_BOX[2]
    assert plate.getpixel((70, 430))[:3] in (brand.rgb(current.PALETTE['white']), brand.rgb(current.PALETTE['black']))
    kicker = next(row for row in rows if row['text'] == layout['polish']['kicker'].upper())
    assert kicker['bounds'][3] < min(row['bounds'][1] for row in rows if row['highlight'])
    assert layout['story']['sources'] == story['sources']
    assert sum(row['text'] == layout['polish']['cover_credit'] for row in rows) == 1
    meme = layout['meme']
    x, y, right, bottom = meme['box']
    assert right - x >= 420 and bottom - y >= 320
    label = next(row for row in rows if row['text'] == meme['caption'])
    assert label['size'] >= 56
    assert current.caption(layout, story['headline'], None, attributed_to=story['sources']).startswith(layout['polish']['kicker'])


def test_missing_kicker_never_renders_and_sparse_layout_does_not_repeat(story, photo, tmp_path):
    with pytest.raises(ValueError, match='kicker'):
        current.plan({**story, 'kicker': ''}, [photo])
    sparse = current.plan({**story, 'tags': []}, [photo, {**photo, 'id': 'duplicate'}], catalogue={}, template='combine_collage')
    assert [panel['id'] for panel in sparse['panels']] == [photo['id']]
    assert sparse['meme'] is None
    current.validate_layout(sparse)
    broken = deepcopy(sparse)
    broken['polish']['kicker'] = ''
    with pytest.raises(ValueError, match='kicker'):
        current.render(broken, tmp_path)


def test_seeded_choices_bias_toward_deep_red_dense_found_images(story, photo):
    story = {**story, 'tags': ['tower', 'empire', 'point_click']}
    plans = [current.plan({**story, 'id': str(i)}, [photo]) for i in range(120)]
    assert sum(plan['template'] == 'photo_stack' for plan in plans) > 65
    art_palettes = [panel['palette'] for plan in plans if plan['template'] != 'classical_band'
                    for panel in plan['panels'] if panel['palette'] != 'photo']
    assert art_palettes.count('red') > 3 * art_palettes.count('grayscale')
    for plan in plans:
        current.validate_layout(plan)
        ids = [panel['id'] for panel in plan['panels']]
        if plan['dressing']['hero']:
            ids.append(plan['dressing']['hero']['id'])
        if plan['meme']:
            ids.append(plan['meme']['id'])
        assert len(set(ids)) == len(ids)


def test_fragment_contrast_floor_is_measured_in_pixels():
    ground = Image.new('RGB', (16, 16), '#DDB1A6')
    muddy = Image.new('RGB', (16, 16), '#DCB0A5')
    assert current.fragment_delta(muddy, ground) < current.FRAGMENT_CONTRAST
    assert current.fragment_delta(current._contrast_fragment(muddy, ground), ground) >= current.FRAGMENT_CONTRAST
    artwork = current.library()['met_371700']
    ink = current._image(artwork, current.ROOT, (100, 100), style='deep_red')
    assert any(red > green + 35 and red > blue + 30 for _, (red, green, blue) in ink.getcolors(10000))


def test_preview_set_requires_actual_footage_input_and_rejects_fixture_credit(story, photo, tmp_path):
    story_file = tmp_path / 'story.json'
    manifest = tmp_path / 'set.json'
    manifest.write_text(json.dumps({'stories': [story_file.name]}))
    story_file.write_text(json.dumps({'story': story, 'stills': [photo]}))
    with pytest.raises(ValueError, match='requires at least one licensed story footage'):
        render_preview_set(manifest, tmp_path / 'preview')
    story_file.write_text(json.dumps({'story': story, 'footage': [{**photo, 'license': 'cc0', 'id': 'fixture-clip'}]}))
    with pytest.raises(ValueError, match='fixture-clip: preview requires a real, licensed story still'):
        render_preview_set(manifest, tmp_path / 'preview')


def test_preview_set_uses_decoded_archival_footage_and_only_licensed_assets(story, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg unavailable')
    # Use a copy of the authentic CC0/PD inputs outside the test fixture tree.
    # The real archive video is recorded with its source and tested entirely offline.
    with TemporaryDirectory(prefix='licensed-apollo-') as temp:
        directory = Path(temp)
        clip = directory / 'moon.mp4'
        shutil.copyfile(FIXTURES / 'apollo15-excerpt.mp4', clip)
        footage = {'id': 'apollo15', 'path': clip.name, 'timestamp_seconds': .8,
                   'sha256': brand.sha(clip), 'focal_point': [.52, .48], 'license': 'public_domain', 'credit': 'NASA, Apollo 15',
                   'source_url': 'https://nssdc.gsfc.nasa.gov/planetary/lunar/apollo_15_feather_drop.html',
                   'license_url': 'https://www.nasa.gov/nasa-brand-center/images-and-media/'}
        request = {'story': {**story, 'headline': 'Apollo 15 demonstrated falling objects on the Moon.',
                             'tags': ['tower', 'point_click'], 'sources': ['NASA']},
                   'template': 'combine_collage', 'footage': [footage]}
        (directory / 'moon.json').write_text(json.dumps(request))
        manifest = directory / 'set.json'
        manifest.write_text(json.dumps({'stories': ['moon.json']}))
        output = tmp_path / 'previews'
        results = render_preview_set(manifest, output)
        assert len(results) == 1 and Path(results[0]['opening']).is_file()
        layout = json.loads((output / 'story-1' / 'plan.json').read_text())
        panel_assets = [layout['assets'][panel['id']] for panel in layout['panels']]
        actual = next(asset for asset in panel_assets if 'footage' in asset)
        assert actual['footage'] == {'timestamp_seconds': .8, 'source_sha256': brand.sha(clip)}
        assert all(asset['license'] in {'cc0', 'public_domain'} and 'fixture' not in asset['credit'].casefold()
                   for asset in layout['assets'].values())
