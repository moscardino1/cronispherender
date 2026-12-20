from unittest.mock import Mock

from flask import Flask
import pytest

from tools import cover_receiver_check as check, manual_cover_bridge as bridge, reel_cover_colors as colors
from tests.test_rotating_photo_card import FakeCAS


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(bridge.bridge)
    secret = 'mock-bridge-credential-only-for-this-run'
    monkeypatch.setenv('MANUAL_COVER_COLOR_SECRET', secret)
    store = FakeCAS()
    monkeypatch.setattr(colors, 'ColorHistory', lambda: store)
    return app.test_client(), {bridge.AUTH: secret}, store


def payload(**changes):
    return {'action': 'reserve', 'key': 'manual-example', 'color': 'green', 'cover_sha256': 'a'*64, **changes}


def test_bridge_is_inert_without_exact_dedicated_header(client, monkeypatch):
    browser, headers, store = client
    assert browser.get(bridge.ROUTE).status_code == 404
    assert browser.post(bridge.ROUTE, headers={'X-Scheduled-Post-Secret': headers[bridge.AUTH]}, json=payload()).status_code == 404
    assert browser.get(bridge.ROUTE+'?token=x', headers=headers).status_code == 400
    assert not store.state['pending']
    monkeypatch.delenv('MANUAL_COVER_COLOR_SECRET')
    assert browser.get(bridge.ROUTE, headers=headers).status_code == 404


def test_bridge_only_touches_the_manual_color_record_and_not_activation(client):
    browser, headers, store = client
    store.state['active'] = False
    assert browser.post(bridge.ROUTE, headers=headers, json=payload()).status_code == 409
    assert browser.post(bridge.ROUTE, headers=headers, json=payload(action='activate')).status_code == 400
    assert browser.post(bridge.ROUTE, headers=headers, json=payload(action='release-no-send')).status_code == 400
    assert browser.post(bridge.ROUTE, headers=headers, json=payload(path='sidecar')).status_code == 400
    assert browser.post(bridge.ROUTE, headers=headers, json=payload(key='2026-12-19-hot')).status_code == 400
    assert browser.get(bridge.ROUTE, headers=headers).json['active'] is False
    assert not store.state['pending']


def test_bridge_reserves_once_and_only_confirms_the_bound_cover(client):
    browser, headers, store = client
    op = lambda **changes: browser.post(bridge.ROUTE, headers=headers, json=payload(**changes))
    assert op().status_code == 200
    assert op().status_code == 409
    assert op(action='verify', cover_sha256='b'*64).status_code == 409
    assert op(action='verify').status_code == 200
    assert op(action='confirm', media_id='testID', color='yellow').status_code == 409
    assert op(action='confirm', media_id='testID').status_code == 200
    assert op(action='confirm', media_id='testID').status_code == 200
    result = browser.get(bridge.ROUTE, headers=headers)
    assert result.headers['Cache-Control'] == 'no-store'
    assert result.json['recent'] == ['green'] and not result.json['pending']
    assert op(color='green', key='manual-other').status_code == 409


def test_receiver_uses_fixed_no_publish_destination_and_read_only_secret(monkeypatch, tmp_path):
    for name, _ in {**check.FILES, **check.photo_card.PHOTO_FIELD}.values():
        (tmp_path / name).write_bytes(b'exact media')
    quality = {'sha256':'vid','cover_sha256':'cov','caption_sha256':'cap',
               'brand':{'cover':{'photo_card':{'version':colors.VERSION,'color':'pink'}}},
               'white_caption_verification':{'frames_checked':300}}
    get = Mock(return_value=Mock(status_code=200, json=lambda: {'rotating_photo_card':colors.VERSION,'publisher_busy':False}))
    post = Mock(return_value=Mock(status_code=200, json=lambda: {'ok':True,'published':False,'quality':quality}))
    monkeypatch.setattr(check.requests,'get',get)
    monkeypatch.setattr(check.requests,'post',post)
    check.verify_receiver(tmp_path,{'script':{'edition':'tech_files'},'quality':quality},'2026-12-19','tech_files','fixture-secret')
    args, kwargs = post.call_args
    assert args[0] == check.BASE + '/api/evening-briefing-artifact'
    assert kwargs['params']['publish'] == 'false' and kwargs['params']['slot'] == 'news'
    assert kwargs['allow_redirects'] is False and 'X-Content-History-Token' not in kwargs['headers']
    post.return_value.json = lambda: {'ok':True,'published':True,'quality':quality}
    with pytest.raises(RuntimeError, match='did not confirm'):
        check.verify_receiver(tmp_path,{'script':{'edition':'tech_files'},'quality':quality},'2026-12-19','tech_files','fixture-secret')


def test_preview_variant_only_rebinds_cover_and_script(monkeypatch, tmp_path):
    from PIL import Image
    from tools.evening_render import digest
    source = tmp_path / check.photo_card.PHOTO_FIELD['cover_photo'][0]
    Image.new('RGB', (900, 700), '#936121').save(source, 'JPEG')
    video, caption = (tmp_path / check.FILES[key][0] for key in ('video', 'caption'))
    video.write_bytes(b'exact approved video')
    caption.write_text('exact approved caption')
    source_hash, video_hash, caption_hash = map(digest, (source, video, caption))
    draft = {'edition':'daily_news','slot':'hot','presentation':check.white_story.FORMAT,
             'delivery_queue_id':'2026-12-19-hot','headline_claim':{'text':'Webb finds clues to the first stars'}}
    quality = {'sha256':video_hash,'caption_sha256':caption_hash,
               'brand':{'cover':{'photo':{'sha256':source_hash}},'cover_relevance':{'photo_sha256':source_hash}},
               'scene_visuals':[{'stock_author':'Example author'}]}
    validator = Mock(return_value={'script':draft,'quality':quality})
    monkeypatch.setattr(check, 'validate_artifact', validator)
    with pytest.raises(ValueError, match='exact reviewed'):
        check.prepare(tmp_path, '2026-12-19', 'hot', 'b'*64)
    assert not (tmp_path / check.FILES['cover'][0]).exists()
    check.prepare(tmp_path, '2026-12-19', 'hot', video_hash)
    assert digest(video) == video_hash and digest(caption) == caption_hash and digest(source) == source_hash
    path = tmp_path / check.FILES['cover'][0]
    assert quality['cover_sha256'] == digest(path)
    check.photo_card.validate(tmp_path, draft, quality, quality['scene_visuals'][0])
