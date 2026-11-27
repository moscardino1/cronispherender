from tools.tech_video_attempts import SceneAttempts
import pytest
import json
from pathlib import Path


def candidate(number):
    return {'provider': 'pexels', 'remote_id': str(number), 'source_url': f'https://example.org/{number}'}


def test_monotonic_budget_survives_resume_and_rejects_aliases(tmp_path):
    scene = {'narration': 'A phone call.', 'visual_queries': [['phone', ['phone']]]}
    ledger = SceneAttempts(tmp_path, scene, 0, 6)
    for number in range(6):
        assert ledger.begin(candidate(number), 'phone ' + str(number // 2), False)
        ledger.finish(candidate(number), 'source_rejected')
    assert not ledger.begin(candidate(6), 'phone other', False)
    for number in range(6, 9):
        assert ledger.begin(candidate(number), 'phone close ' + str(number), True)
        ledger.finish(candidate(number), 'source_rejected')
    assert not ledger.begin(candidate(9), 'phone last', True)
    resumed = SceneAttempts(tmp_path, scene, 0, 6)
    assert not resumed.begin(candidate(9), 'phone last', True)
    resumed.reject_finished(candidate(0), 'media-hash', review_media_sha256='export-hash', reason='not visible', evidence=['frame'])
    alias = {'provider': 'pexels', 'remote_id': 'different', 'source_url': candidate(0)['source_url']}
    assert resumed.rejected(alias) and resumed.rejected(candidate(50), 'media-hash')


def test_provider_outage_does_not_consume_candidate_allowance(tmp_path):
    ledger = SceneAttempts(tmp_path, {'narration': 'A phone.'}, 0, 4)
    assert ledger.begin(candidate(1), 'phone close', False)
    ledger.uncharge_pending(candidate(1))
    assert ledger.begin(candidate(1), 'phone close', False)


def test_candidate_ledger_survives_checkpoint_restore(tmp_path):
    from tools.reel_checkpoint import pack, unpack
    source = tmp_path / 'source'
    scene = {'narration': 'A phone.'}
    ledger = SceneAttempts(source, scene, 0, 4)
    assert ledger.begin(candidate(1), 'phone close', False)
    ledger.finish(candidate(1), 'source_approved', media_sha256='clip')
    ledger.reject_finished(candidate(1), 'clip', review_media_sha256='export', reason='hidden', evidence=['frame'])
    archive = tmp_path / 'checkpoint.zip'
    assert pack(source, archive, 'test-key')
    restored = tmp_path / 'restored'
    unpack(archive.read_bytes(), restored, 'test-key')
    resumed = SceneAttempts(restored, scene, 0, 4)
    assert resumed.approved_count() == 1 and resumed.rejected(candidate(1))
    assert not resumed.begin(candidate(1), 'phone close', False)


@pytest.mark.parametrize('failures', [1, 2, 3])
def test_render_reselects_only_rejected_scene_and_stops_after_three(tmp_path, monkeypatch, failures):
    from tools import tech_history, tech_video_editor
    from tools.tech_video_review import FinalSceneRejected
    scene = {'narration': 'A phone call.', 'start': 0.0, 'end': 6.0}
    original = {'id': 'phone', 'scenes': [scene, scene, scene]}
    calls = []
    monkeypatch.setattr(tech_video_editor, 'prepare_episode', lambda *a, **k: (original, {'passed': True}))
    def render(episode, day, folder, editorial, *, reusable_parts):
        calls.append(dict(reusable_parts))
        if len(calls) > failures:
            return {'published': False, 'rendered': True}
        clip = candidate(len(calls))
        ledger = SceneAttempts(folder, scene, 0, 6)
        assert ledger.begin(clip, 'phone close ' + str(len(calls)), False)
        ledger.finish(clip, 'source_approved', media_sha256='media-' + str(len(calls)))
        selected = {**clip, 'visual_review': {'media_sha256': 'media-' + str(len(calls)),
                                              'scene_sha256': ledger.binding['scene_sha256']}}
        error = FinalSceneRejected(0, selected, ledger.binding['scene_sha256'], 'export-hash', 'subject hidden', ['frame.json'])
        error.scene_data = scene
        error.reusable_parts = {0: {'old': True}, 1: {'unchanged': True}}
        raise error
    monkeypatch.setattr(tech_history, '_render_episode', render)
    if failures == 3:
        with pytest.raises(FinalSceneRejected):
            tech_history.render_episode(original, '2026-11-22', tmp_path)
        assert len(calls) == 3
    else:
        assert tech_history.render_episode(original, '2026-11-22', tmp_path)['rendered']
        assert len(calls) == failures + 1
        assert calls[-1] == {1: {'unchanged': True}}
    assert len(SceneAttempts(tmp_path, scene, 0, 6).data['finished_rejections']) == failures


def test_final_review_outage_does_not_reject_or_replace_a_clip(tmp_path, monkeypatch):
    from tools.tech_video_review import review_final_cut
    from tools.openrouter_client import ReviewUnavailable
    from tools import tech_video_review
    scene = {'start': 0, 'end': 6, 'narration': 'A phone.'}
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: (_ for _ in ()).throw(ReviewUnavailable('quota')))
    with pytest.raises(ReviewUnavailable):
        review_final_cut(tmp_path / 'video.mp4', [scene], tmp_path, [candidate(1)])
    assert not list(tmp_path.rglob('candidate_ledger*.json'))


def test_failed_finished_review_identifies_only_selected_scene(tmp_path, monkeypatch):
    from tools.tech_video_review import review_final_cut, NegativeFrameVerdict, FinalSceneRejected
    from tools import tech_video_review
    scene = {'start': 0, 'end': 6, 'narration': 'A phone.'}
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'finished export')
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: (_ for _ in ()).throw(NegativeFrameVerdict('subject not visible')))
    with pytest.raises(FinalSceneRejected) as exc:
        review_final_cut(video, [scene], tmp_path, [candidate(1)])
    assert exc.value.scene == 0 and exc.value.candidate['remote_id'] == '1'
    assert exc.value.stage == 'finished' and exc.value.reason == 'subject not visible'


def test_insufficient_review_budget_defers_before_recomposition(tmp_path, monkeypatch):
    from tools import tech_history, tech_video_editor, openrouter_client
    from tools.tech_video_review import FinalSceneRejected
    from tools.openrouter_client import ReviewUnavailable
    scene = {'narration': 'A phone call.', 'start': 0.0, 'end': 6.0}
    episode = {'id': 'phone', 'scenes': [scene, scene, scene]}
    ledger = SceneAttempts(tmp_path, scene, 0, 6)
    ledger.begin(candidate(1), 'phone close', False)
    ledger.finish(candidate(1), 'source_approved', media_sha256='clip-hash')
    error = FinalSceneRejected(0, {**candidate(1), 'visual_review': {'media_sha256': 'clip-hash',
                                    'scene_sha256': ledger.binding['scene_sha256']}},
                               ledger.binding['scene_sha256'], 'export-hash', 'hidden', [])
    error.scene_data, error.reusable_parts = scene, {}
    calls = []
    def render(*args, **kwargs):
        calls.append(1)
        raise error
    monkeypatch.setattr(tech_video_editor, 'prepare_episode', lambda *a, **k: (episode, {}))
    monkeypatch.setattr(tech_history, '_render_episode', render)
    monkeypatch.setattr(openrouter_client, 'remaining_review_requests', lambda: 3)
    with pytest.raises(ReviewUnavailable, match='Insufficient review budget'):
        tech_history.render_episode(episode, '2026-11-22', tmp_path)
    assert len(calls) == 1 and SceneAttempts(tmp_path, scene, 0, 6).rejected(candidate(1))


def test_archived_dns_negative_verdict_triggers_typed_rejection(tmp_path, monkeypatch):
    from tools import tech_video_review
    from tools.tech_video_review import NegativeFrameVerdict
    fixture = Path(__file__).parent / 'fixtures/origins_45638524010'
    response = json.loads((fixture / 'final_verdict.json').read_text())
    scene = json.loads((fixture / 'scene_and_source.json').read_text())['scene']
    times = [item['at_seconds'] for item in response['scenes'][0]['evidence']]
    def sample(video, stamps, destination):
        for index in range(len(stamps)):
            destination.with_name(destination.stem + f'_frame_{index}.jpg').write_bytes(b'frame')
        return b'sheet', [{'at_seconds': stamp, 'frame_sha256': 'a' * 64} for stamp in stamps]
    monkeypatch.setattr(tech_video_review, 'sample_sheet', sample)
    monkeypatch.setattr('tools.openrouter_client.review_json', lambda **kwargs: response)
    with pytest.raises(NegativeFrameVerdict, match='address bar'):
        tech_video_review.review_frames(tmp_path / 'video.mp4', scene, 1, times, tmp_path, stage='finished')


def test_two_pass_selector_keeps_one_nine_candidate_budget(tmp_path, monkeypatch):
    from tools import youtube_daily, tech_video_review
    from tools.youtube_daily import DailyStory
    from tools.tech_video_review import VisualPlanRejected
    queries = [[f'phone angle {index}', ['phone']] for index in range(3)]
    scene = {'headline': 'Phone', 'narration': 'A phone.', 'visual_queries': queries}
    story = DailyStory('tech_history', 'Phone', 'A phone.', [], '2026-11-25', visual_queries=queries)
    def search(query, limit):
        return [{'provider': 'pexels', 'remote_id': f'{query}-{i}', 'title': 'phone video',
                 'source_url': f'https://example.org/{query}/{i}', 'video_url': f'https://example.org/video/{query}/{i}',
                 'author': 'Operator', 'license': 'Pexels', 'license_url': 'https://example.org/license'} for i in range(5)]
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', search)
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(url.encode()))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 9)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: (_ for _ in ()).throw(VisualPlanRejected('wrong subject')))
    with pytest.raises(VisualPlanRejected):
        tech_video_review.select_reviewed_clip(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    ledger = SceneAttempts(tmp_path, scene, 0, 6)
    assert len(ledger.data['candidates']) == 9
    assert sum(not item['broadened'] for item in ledger.data['candidates']) == 6
    assert sum(item['broadened'] for item in ledger.data['candidates']) == 3
    assert all(sum(item['query'] == query for item in ledger.data['candidates']) <= (1 if broad else 2)
               for query, _, broad in __import__('tools.tech_video_query_plan', fromlist=['query_plan']).query_plan(queries))


def test_selector_provider_outage_does_not_mark_candidate_rejected(tmp_path, monkeypatch):
    from tools import youtube_daily, tech_video_review
    from tools.openrouter_client import ReviewUnavailable
    from tools.youtube_daily import DailyStory
    queries = [['phone close', ['phone']]]
    scene = {'headline': 'Phone', 'narration': 'A phone.', 'visual_queries': queries}
    story = DailyStory('tech_history', 'Phone', 'A phone.', [], '2026-11-25', visual_queries=queries)
    item = {**candidate(1), 'title': 'phone', 'video_url': 'https://example.org/clip',
            'author': 'Operator', 'license': 'Pexels', 'license_url': 'https://example.org/license'}
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [item])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(b'video'))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 9)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: (_ for _ in ()).throw(ReviewUnavailable('quota')))
    with pytest.raises(ReviewUnavailable):
        tech_video_review.select_reviewed_clip(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    ledger = SceneAttempts(tmp_path, scene, 0, 6)
    assert not ledger.data['candidates'] and not ledger.data['finished_rejections']


@pytest.mark.parametrize('other_provider_available', [True, False])
def test_rate_limited_footage_provider_falls_back_or_defers(tmp_path, monkeypatch, other_provider_available):
    import requests
    from tools import youtube_daily, tech_video_review
    from tools.openrouter_client import ReviewUnavailable
    from tools.tech_video_editor import digest
    from tools.youtube_daily import DailyStory

    queries = [['phone close', ['phone']]]
    scene = {'headline': 'Phone', 'narration': 'A phone.', 'visual_queries': queries}
    story = DailyStory('tech_history', 'Phone', 'A phone.', [], '2026-11-25', visual_queries=queries)
    def item(provider, number):
        return {'provider': provider, 'remote_id': str(number), 'title': 'phone',
                'source_url': f'https://example.org/{provider}/{number}',
                'video_url': f'https://example.org/{provider}/{number}.mp4',
                'author': 'Operator', 'license': 'licensed', 'license_url': 'https://example.org/license'}
    candidates = [item('commons', 1)] + ([item('pexels', 2)] if other_provider_available else [])
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: candidates)
    def download(url, path):
        if '/commons/' in url:
            response = requests.Response()
            response.status_code = 429
            raise requests.HTTPError(response=response)
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 9)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    monkeypatch.setattr(tech_video_review, 'review_frames', lambda *a, **k: {
        'verdict': {'score': 4}, 'scene': 0, 'scene_sha256': digest(scene), 'media_sha256': 'reviewed'})
    if other_provider_available:
        kind, _, meta = tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
        assert kind == 'video' and meta['stock_provider'] == 'pexels'
    else:
        with pytest.raises(ReviewUnavailable, match='rate limited'):
            tech_video_review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', 0, 6, set())
    ledger = SceneAttempts(tmp_path, scene, 0, 6)
    assert not ledger.rejected(candidates[0])
