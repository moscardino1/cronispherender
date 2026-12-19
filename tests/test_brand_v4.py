from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageChops, ImageDraw, ImageStat
import pytest

from tools import brand, brand_current as current


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / 'cover_footage_frame.jpg'
    picture = Image.new('RGB', (380, 300), '#5691a1')
    draw = ImageDraw.Draw(picture)
    draw.ellipse((38, 38, 200, 246), fill='#daa447')
    draw.rectangle((208, 75, 351, 205), fill='#1c2537')
    picture.save(path)
    return current.photo_asset(path, {
        'stock_url': 'https://example.com/stock/one',
        'stock_author': 'Fixture Photographer',
        'stock_license': 'Pexels',
        'stock_license_url': 'https://www.pexels.com/license/',
    }, 0)


FIXTURES = Path(__file__).parent / 'fixtures' / 'brand_v4'


@pytest.fixture
def story():
    return json.loads((FIXTURES / 'story.json').read_text())


def test_vendored_assets_and_tokens_have_provenance():
    library = current.library()
    assert sum(asset['kind'] == 'art' for asset in library.values()) == 30
    assert sum(asset['kind'] == 'meme' for asset in library.values()) == 20
    tokens = brand.current_tokens()
    assert brand.supported_tokens(tokens)
    assert brand.supported_tokens(brand.tokens())
    assert len(set(tokens['fonts'].values())) == 3
    assert not brand.supported_tokens({**tokens, 'fonts': {}})


@pytest.mark.parametrize('template', current.TEMPLATES)
def test_render_matrix_determinism_and_plan_constraints(template, story, photo, tmp_path):
    layout = current.plan(story, [photo], template=template)
    current.validate_layout(layout)
    assert set(layout['credits']) == {asset['credit'] for asset in layout['assets'].values()}
    duplicate = current.plan(story.copy(), [photo], template=template)
    assert current.digest(layout) == current.digest(duplicate)
    assert json.dumps(layout) == json.dumps(duplicate)
    assert current.plan({**story, 'id': 'another'}, [photo], template=template)['seed'] != layout['seed']
    for size in (current.FEED, current.PORTRAIT):
        rendered, rows = current.cover(layout, tmp_path, size)
        repeated, _ = current.cover(duplicate, tmp_path, size)
        assert rendered.size == size
        assert rendered.tobytes() == repeated.tobytes()
        current.save_card(rendered, tmp_path / 'cover.jpg', layout, rows, kind='cover',
                          photo={'sha256': photo['sha256']})
        expected = hashlib.sha256(rendered.tobytes()).hexdigest()
        assert expected == hashlib.sha256(repeated.tobytes()).hexdigest()
        assert sum(row['text'] == layout['polish']['cover_credit'] for row in rows) == 1
    _, receipt_rows = current.render_receipts(layout)
    receipt_text = ' '.join(row['text'] for row in receipt_rows)
    for credit in layout['credits']:
        assert ' '.join(credit.split()) in receipt_text
    broken = deepcopy(layout)
    broken['panels'][0]['box'][3] = 1200
    with pytest.raises(ValueError, match='intersects'):
        current.validate_layout(broken)


@pytest.mark.parametrize('template', current.TEMPLATES)
def test_golden_cover_zones(template, story, photo, tmp_path):
    layout = current.plan(story, [photo], catalogue={}, template=template)
    rendered, _ = current.cover(layout, tmp_path)
    rendered = rendered.resize((216, 270), Image.Resampling.LANCZOS)
    with Image.open(FIXTURES / f'{template}.png') as golden:
        pixel_error = ImageStat.Stat(ImageChops.difference(rendered, golden.convert('RGB'))).mean
    assert max(pixel_error) < 1.2


def test_layouts_share_fields_and_are_visually_distinct(story, photo, tmp_path):
    layouts = [current.plan(story, [photo], template=variant) for variant in current.TEMPLATES]
    assert all(layout.keys() == layouts[0].keys() for layout in layouts)
    assert len({hashlib.sha256(current.cover(layout, tmp_path)[0].tobytes()).digest() for layout in layouts}) == 3


def test_unlicensed_asset_names_id_and_empty_match_uses_photos(story, photo, tmp_path):
    asset = next(iter(current.library().values()))
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps([{**asset, 'license': 'all_rights_reserved'}]))
    with pytest.raises(ValueError, match=asset['id']):
        current.load_manifest(manifest, asset['kind'])
    plan = current.plan({**story, 'tags': []}, [photo])
    assert plan['meme'] is None
    assert set(plan['assets']) == {photo['id']}


@pytest.mark.parametrize('override', ['en-GB-RyanNeural', 'it-IT-DiegoNeural', 'en-US-AriaNeural'])
def test_override_must_match_pinned_identity(override, monkeypatch):
    monkeypatch.setenv('REEL_VOICE_ID', override)
    with pytest.raises(ValueError, match='pinned en-US voice'):
        brand.reel_voice()


def test_preview_rollout_is_explicit(monkeypatch):
    monkeypatch.delenv('REEL_BRAND_VERSION', raising=False)
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'workflow_dispatch')
    monkeypatch.setenv('PUBLISH_EVENING', 'false')
    assert current.requested('PUBLISH_EVENING')
    with pytest.raises(ValueError, match='in preview'):
        current.require_approved_for_publish(True)
    monkeypatch.setenv('PUBLISH_EVENING', 'true')
    assert not current.requested('PUBLISH_EVENING')
    monkeypatch.setenv('REEL_BRAND_VERSION', brand.CURRENT_THING)
    assert current.requested('PUBLISH_EVENING')
    current.require_approved_for_publish(True)


@pytest.mark.parametrize('headline', [None, 'Google released Gemini Helium AI model on Friday.'],
                         ids=['standard', 'gemini-overflow-regression'])
def test_encoded_opening_cover_and_receipts(story, photo, tmp_path, headline):
    from tools.reel_credits import apply_end_card
    from tools.reel_opening import require_current_cover, require_current_title
    from tools.video_briefing import verify_media

    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('FFmpeg unavailable')
    video = tmp_path / 'reel.mp4'
    subprocess.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1080x1920:r=30',
                    '-f', 'lavfi', '-i', 'sine=frequency=450', '-t', '4', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p', str(video)], check=True)
    cover = tmp_path / 'reel_cover.jpg'
    if headline:
        story = {**story, 'headline': headline, 'lane': 'Daily Brief', 'date': '2026-12-18',
                 'sources': ['CNBC', 'Ars Technica']}
    layout = current.plan(story, [photo], template='combine_collage')
    report = apply_end_card(video, tmp_path, ['Reuters\nhttps://example.com/news'], ffmpeg, ffprobe,
                           series='Daily Brief', background_photo=tmp_path / photo['path'],
                           opening_cover=cover, current_layout=layout)
    require_current_title(video, report['opening_title'], ffmpeg)
    require_current_cover(video, cover, ffmpeg)
    if headline:
        info = json.loads(cover.with_suffix('.brand.json').read_text())
        title_rows = [row for row in info['text'] if row['highlight']]
        assert len(title_rows) >= 2
        assert ' '.join(row['text'] for row in title_rows) == headline
        with Image.open(cover) as saved:
            assert saved.size == current.FEED
            left, top, right, bottom = layout['headline_box']
            region = saved.convert('L').crop((left, top - current.COVER_TOP, right, bottom - current.COVER_TOP))
            # Test the saved image as well as the measured rows. Ignore JPEG edge noise.
            ink = region.point(lambda value: 255 if value > 160 else 0).getbbox()
            assert ink is not None
            title_left, title_top, title_right, title_bottom = title_rows[0]['box']
            assert title_left <= ink[0] + left < ink[2] + left <= title_right
            assert title_top <= ink[1] + top - current.COVER_TOP < ink[3] + top - current.COVER_TOP <= title_bottom
        title_rows[-1]['bounds'][3] = title_bottom + 1
        with pytest.raises(ValueError, match='outside its measured crop-safe box'):
            current.validate_card(cover, info)
    assert verify_media(video, ffmpeg, ffprobe, end_card=report)['passed']
    assert report['duration_seconds'] == 1.2
    assert report['series_card']['start_seconds'] == pytest.approx(4, abs=.05)


def test_caption_binds_the_named_report_and_keeps_all_credits(story, photo):
    layout = current.plan(story, [photo])
    claim = story['headline']
    caption = current.caption(layout, claim, claim, attributed_to=['Engadget'])
    assert len(caption.split('\n\n')) == 4  # The repeated consequence was omitted.
    assert f"{claim} — Reporting by Engadget." in caption
    assert 'Source: Reuters; Engadget' in caption
    assert all(credit in caption for credit in layout['credits'])


def test_instagram_cannot_publish_a_v4_preview(monkeypatch):
    from tools.instagram_graph import publish_reel
    from tools import prepublish_qa

    monkeypatch.delenv('REEL_BRAND_VERSION', raising=False)
    monkeypatch.setattr(prepublish_qa, 'check_reel', lambda *args, **kwargs: {'brand': brand.CURRENT_THING})
    with pytest.raises(ValueError, match='in preview'):
        publish_reel('example.mp4', 'Example.', 'local', cover_path='reel_cover.jpg')
