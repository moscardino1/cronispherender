from copy import deepcopy
from unittest.mock import Mock

from PIL import Image
import pytest

from tools import brand, reel_cover_colors as colors, scheduled_photo_card as card, white_story


class FakeCAS:
    def __init__(self):
        self.state = {'version': colors.VERSION, 'active': True, 'published': [], 'pending': None}
        self.version = 0
        self.race = None

    def read(self):
        return deepcopy(self.state), self.version

    def write(self, update, sha):
        if self.race:
            other, self.race = self.race, None
            other()
        if sha != self.version:
            return False
        self.state, self.version = deepcopy(update), self.version+1
        return True


def test_manual_and_scheduled_share_the_same_reservation():
    state = FakeCAS()
    colors.reserve(state, 'manual-example', 'pink', 'a'*64)
    with pytest.raises(colors.ColorBlocked, match='pending'):
        colors.reserve(state, '2026-12-19-news', 'red', 'b'*64)
    with pytest.raises(colors.ColorBlocked, match='pending'):
        colors.reserve(state, 'manual-example', 'pink', 'a'*64)
    with pytest.raises(colors.ColorBlocked, match='does not match'):
        colors.confirm(state, 'manual-example', 'pink', 'c'*64, 'Dh456')
    colors.confirm(state, 'manual-example', 'pink', 'a'*64, 'Dh456')
    colors.confirm(state, 'manual-example', 'pink', 'a'*64, 'Dh456')
    with pytest.raises(colors.ColorBlocked, match='Newest published cover'):
        colors.reserve(state, '2026-12-19-news', 'pink', 'b'*64)
    colors.reserve(state, '2026-12-19-news', 'green', 'b'*64)
    colors.confirm(state, '2026-12-19-news', 'green', 'b'*64, '333')
    assert colors.recent(state.state) == ('green', 'pink')
    with pytest.raises(colors.ColorBlocked, match='publication receipt'):
        colors.reserve(state, '2026-12-19-news', 'red', 'c'*64)


def test_color_reservation_rereads_on_state_race_and_preserves_uncertainty():
    state = FakeCAS()
    state.race = lambda: colors.reserve(state, 'manual-example', 'black', 'a'*64)
    with pytest.raises(colors.ColorBlocked, match='pending'):
        colors.reserve(state, '2026-12-19-news', 'red', 'b'*64)
    assert state.state['pending']['key'] == 'manual-example'
    with pytest.raises(colors.ColorBlocked, match='another'):
        colors.release_no_send(state, '2026-12-19-news', 'red', 'b'*64)
    colors.release_no_send(state, 'manual-example', 'black', 'a'*64)
    assert state.state['published'] == []
    colors.reserve(state, '2026-12-19-news', 'black', 'b'*64)


def example(edition='daily_news', slot='hot'):
    return {'edition': edition, 'slot': slot, 'presentation': white_story.FORMAT,
            'rotating_photo_card': {'version': colors.VERSION, 'color': 'pink'},
            'headline_claim': {'text': 'Webb finds clues to the first stars'}}


def test_eligible_router_keeps_legacy_queued_exports_and_origins_separate():
    assert card.planned(example()) == ('hot', 'pink')
    assert card.planned(example('tech_files', 'news')) == ('tech_files', 'pink')
    assert card.planned(example('after_close', 'news')) == ('news', 'pink')
    legacy = {key: value for key, value in example().items() if key != 'rotating_photo_card'}
    assert card.planned(legacy) is None
    for rejected in (example('tech_backup', 'news'), {**example(), 'replay': True},
                     {**example(), 'pilot': True}, {**example(), 'presentation': 'legacy'}):
        with pytest.raises(ValueError, match='Invalid rotating'):
            card.planned(rejected)


def test_bound_source_and_profile_pixels_cannot_be_swapped(tmp_path):
    script = example()
    photo = tmp_path / card.PHOTO_FIELD['cover_photo'][0]
    Image.new('RGB', (1500, 800), '#7b5143').save(photo)
    visual = {'stock_author': 'Fixture author'}
    dest = tmp_path / 'reel_cover.jpg'
    card.render(photo, script, visual).save(dest, 'JPEG', quality=95)
    receipt = {'photo_card': script['rotating_photo_card'], 'sha256': brand.sha(dest),
               'photo': {'sha256': brand.sha(photo)}}
    quality = {'brand': {'cover': receipt}}
    card.validate(tmp_path, script, quality, visual)
    Image.new('RGB', (1080, 1920), 'red').save(dest)
    with pytest.raises(ValueError, match='source frame'):
        card.validate(tmp_path, script, quality, visual)
    receipt['sha256'] = brand.sha(dest)
    with pytest.raises(ValueError, match='pixels'):
        card.validate(tmp_path, script, quality, visual)
    card.render(photo, script, visual).save(dest, 'JPEG', quality=95)
    receipt['sha256'] = brand.sha(dest)
    Image.new('RGB', (1500, 800), 'yellow').save(photo)
    with pytest.raises(ValueError, match='source frame'):
        card.validate(tmp_path, script, quality, visual)


def test_separate_covered_reel_uses_cover_url_and_never_resumable(tmp_path, monkeypatch):
    from tools import instagram_graph as graph
    monkeypatch.setenv('IG_GRAPH_ACCESS_TOKEN', 'test-token')
    monkeypatch.setenv('IG_GRAPH_USER_ID', 'test-id')
    monkeypatch.setattr('tools.prepublish_qa.check_reel', lambda *a, **kw: {})
    monkeypatch.setattr(graph, '_public_media_url', lambda item, _: 'https://example.com/' + str(item))
    monkeypatch.setattr(graph, '_ensure_jpeg', lambda item: item)
    publish = Mock(return_value=Mock(status_code=200, json=Mock(return_value={'id': 'test-media'})))
    container = Mock(return_value='test-container')
    monkeypatch.setattr(graph, '_create_media_container', container)
    monkeypatch.setattr(graph, '_publish_request', publish)
    monkeypatch.setenv('IG_VIDEO_UPLOAD_MODE', 'resumable')
    with pytest.raises(graph.InstagramGraphError, match='separate URL-mode cover'):
        graph.publish_reel('reel.mp4', 'A caption', tmp_path, cover_path='cover.jpg', require_separate_cover=True)
    container.assert_not_called()
    publish.assert_not_called()
    monkeypatch.setenv('IG_VIDEO_UPLOAD_MODE', 'url')
    with pytest.raises(graph.InstagramGraphError, match='final publish reservation'):
        graph.publish_reel('reel.mp4', 'A caption', tmp_path, cover_path='cover.jpg', require_separate_cover=True)
    verify = Mock(side_effect=colors.ColorBlocked('Another cover is pending'))
    with pytest.raises(colors.ColorBlocked, match='pending'):
        graph.publish_reel('reel.mp4', 'A caption', tmp_path, cover_path='cover.jpg',
                           require_separate_cover=True, verify_cover_send=verify)
    publish.assert_not_called()
    verify = Mock()
    assert graph.publish_reel('reel.mp4', 'A caption', tmp_path, cover_path='cover.jpg',
                              require_separate_cover=True, verify_cover_send=verify)['instagram_reel_media_id'] == 'test-media'
    verify.assert_called_once()
    assert container.call_args.args[2]['cover_url'] == 'https://example.com/cover.jpg'
    publish.assert_called_once()


def test_new_meme_hold_is_exactly_60_more_frames_and_old_plan_still_matches():
    script = {**example(), 'date': '2026-12-19', 'title': 'First stars',
              'scenes': [{'narration': 'Watch this view.'}]}
    old = white_story.plan_meme(script, 16)
    extended = white_story.plan_meme({**script, 'white_story_meme_hold': white_story.EXTENDED_MEME_HOLD}, 16)
    assert old['end_frame'] - old['start_frame'] == 81
    assert extended['end_frame'] - extended['start_frame'] == 141
    assert extended['end_frame'] == old['end_frame']
    assert {k:v for k,v in extended.items() if k != 'start_frame'} == {k:v for k,v in old.items() if k != 'start_frame'}
    assert white_story.plan_meme({**script, 'white_story_meme': old}, 16) == old
    with pytest.raises(white_story.white_story_meme.MemeMissing, match='insufficient_body'):
        white_story.plan_meme({**script, 'white_story_meme_hold': white_story.EXTENDED_MEME_HOLD}, 7)


def test_exact_caption_pilot_does_not_inherit_legacy_resumable_transport(tmp_path, monkeypatch):
    from tools import instagram_graph as graph
    monkeypatch.setenv('IG_GRAPH_ACCESS_TOKEN', 'test-token')
    monkeypatch.setenv('IG_GRAPH_USER_ID', 'test-id')
    monkeypatch.setenv('IG_VIDEO_UPLOAD_MODE', 'resumable')
    monkeypatch.setattr('tools.prepublish_qa.check_reel', lambda *a, **kw: {})
    monkeypatch.setattr(graph, '_public_media_url', lambda item, _: 'https://example.com/' + str(item))
    monkeypatch.setattr(graph, '_ensure_jpeg', lambda item: item)
    container = Mock(return_value='test-container')
    publish = Mock(return_value=Mock(status_code=200, json=Mock(return_value={'id': 'test-media'})))
    resumable = Mock(return_value='legacy-media')
    monkeypatch.setattr(graph, '_create_media_container', container)
    monkeypatch.setattr(graph, '_publish_request', publish)
    monkeypatch.setattr(graph, '_publish_video_file', resumable)
    verify = Mock()
    with pytest.raises(graph.InstagramGraphError, match='Exact Reel captions require'):
        graph.publish_reel('reel.mp4', 'Exact caption', tmp_path, exact_caption=True)
    publication = graph.publish_reel('reel.mp4', 'Exact caption', tmp_path, cover_path='cover.jpg',
                                     exact_caption=True, require_separate_cover=True, verify_cover_send=verify)
    assert publication['instagram_reel_media_id'] == 'test-media'
    assert container.call_args.args[2]['cover_url'] == 'https://example.com/cover.jpg'
    assert container.call_args.args[2]['caption'] == 'Exact caption'
    verify.assert_called_once()
    publish.assert_called_once()
    resumable.assert_not_called()
    assert graph.publish_reel('reel.mp4', 'Legacy', tmp_path)['instagram_reel_media_id'] == 'legacy-media'
    resumable.assert_called_once()
