from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from tools import footage_probe as probe, tech_video_review as review, youtube_daily
from tools.tech_video_attempts import SceneAttempts
from tools.white_footage import FootageMetadataNoMatch


@pytest.fixture
def plan(monkeypatch, tmp_path):
    monkeypatch.setenv('VIDEO_PROVIDERS', 'commons')
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    story = youtube_daily.DailyStory('tech_history', 'coffee', 'A coffee pot brews.', [], '2026-11-22',
                                    visual_queries=[('coffee brewing', ('coffee',))])
    scene = {'narration': 'A coffee pot brews.', 'headline': 'Coffee pot', 'start': 0, 'end': 6,
             'visual_queries': story.visual_queries, 'visual_contract': {'must_show': 'coffee pot'}}
    return story, scene


def candidate(i=1):
    return {'provider': 'pexels', 'remote_id': str(i), 'source_url': f'https://www.pexels.com/video/coffee-pot-brewing-{i}/',
            'video_url': f'https://videos.pexels.com/video-files/{i}/{i}.mp4', 'title': f'coffee pot brewing {i}',
            'duration': 9, 'license': 'Pexels License', 'license_url': 'https://www.pexels.com/license/', 'author': 'Camera operator'}


def test_no_eligible_clips_aborts_without_downloading_or_review(tmp_path, monkeypatch, plan):
    missing = {**candidate(1), 'license': ''}
    short = {**candidate(2), 'duration': 1}
    recent = candidate(3)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: {youtube_daily._stock_video_memory_key(recent)})
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **kw: [missing, short, recent])
    download = Mock()
    reviewer = Mock()
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    monkeypatch.setattr(review, 'review_frames', reviewer)
    assert probe.probe_all([plan[0]], [plan[1]], tmp_path)[0]['count'] == 0
    with pytest.raises(FootageMetadataNoMatch):
        review.select_reviewed_clip(plan[0], plan[1], tmp_path, tmp_path / 'stock', 0, 6, set())
    download.assert_not_called()
    reviewer.assert_not_called()


def test_search_error_is_unknown_not_rejection(tmp_path, monkeypatch, plan):
    def search(*args, **kwargs):
        kwargs['errors'].append('HTTPError')
        return []
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', search)
    result = probe.probe_all([plan[0]], [plan[1]], tmp_path)
    assert result[0]['unknown'] and result[0]['count'] == 0


def test_raised_429_is_unknown(tmp_path, monkeypatch, plan):
    response = requests.Response()
    response.status_code = 429
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', Mock(side_effect=requests.HTTPError(response=response)))
    assert probe.probe_all([plan[0]], [plan[1]], tmp_path)[0]['unknown']


def test_queued_and_unconfigured_skip(tmp_path, monkeypatch, plan):
    search = Mock(side_effect=AssertionError('unexpected search'))
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', search)
    assert probe.probe_all([plan[0]], [plan[1]], tmp_path, queued=True) == []
    monkeypatch.setenv('VIDEO_PROVIDERS', '')
    assert probe.probe_all([plan[0]], [plan[1]], tmp_path) == []
    search.assert_not_called()


def test_probe_and_selector_share_eligibility_and_search_results(tmp_path, monkeypatch, plan):
    clips = [candidate(1), {**candidate(2), 'author': ''}]
    calls = []
    def search(query, limit, **kwargs):
        calls.append(query)
        return clips
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', search)
    found = probe.probe_all([plan[0]], [plan[1]], tmp_path)
    assert found[0]['count'] == 1
    ledger = SceneAttempts(tmp_path, plan[1], 0, 6)
    filtered = probe.eligible_candidates(clips, plan[1], 6, ledger, 'coffee brewing', False, ('coffee',))
    assert filtered == [clips[0]]
    first_calls = list(calls)
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(b'video'))
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 9)
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    monkeypatch.setattr(review, 'review_frames', Mock(side_effect=AssertionError("unexpected image review")))
    monkeypatch.setattr(review, 'sample_sheet', lambda _, times, path:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))
    kind, _, meta = review._select_reviewed_clip_once(plan[0], plan[1], tmp_path, tmp_path / 'stock', 0, 6, set())
    assert kind == 'video' and meta['stock_remote_id'] == '1'
    assert calls == first_calls


def test_probe_failure_uses_existing_one_revision_limit(tmp_path, monkeypatch):
    from tools import run_evening_briefing_job as worker
    script = {'date': '2026-11-22', 'sources': [{'url': 'https://example.com'}],
              'scenes': [{'narration': 'old'}]}
    revised = {**script, 'scenes': [{'narration': 'new'}]}
    build = Mock(return_value=revised)
    render = Mock(side_effect=review.VisualPlanRejected('Scene 0: no eligible licensed clip in any planned search (probe)'))
    monkeypatch.setattr(worker, 'build_script', build)
    monkeypatch.setattr(worker, 'render', render)
    with pytest.raises(review.VisualPlanRejected, match='probe'):
        worker.render_with_visual_recovery(script, tmp_path)
    assert build.call_count == 1 and render.call_count == 2
    with pytest.raises(review.VisualPlanRejected, match='probe'):
        worker.render_with_visual_recovery(revised, tmp_path)
    assert build.call_count == 1 and render.call_count == 3


def test_cached_stock_is_left_to_selector(tmp_path, monkeypatch, plan):
    stock = tmp_path / 'stock'
    stock.mkdir()
    (stock / 'clip_00.json').write_text('{}')
    (stock / 'clip_00.review.json').write_text('{}')
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', Mock(side_effect=AssertionError('unexpected search')))
    assert probe.probe_all([plan[0]], [plan[1]], tmp_path)[0]['unknown']
