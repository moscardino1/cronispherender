from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from tools import review_cache as cache, tech_video_editor as editor, tech_video_review as review
from tools.openrouter_client import ReviewUnavailable


class Store:
    def __init__(self):
        self.records = {}
    def read_path(self, path):
        return deepcopy(self.records.get(path, {})), 'sha' if path in self.records else None
    def write_path(self, path, record, sha):
        self.records[path] = deepcopy(record)


@pytest.fixture
def store(monkeypatch):
    result = Store()
    monkeypatch.setattr(cache, '_store', lambda: result)
    return result


def scene():
    return {'narration': 'A coffee pot brews.', 'headline': 'Coffee brewing',
            'visual_contract': {'must_show': 'coffee pot'}, 'visual_queries': [['coffee', ['coffee']]]}


def test_watchdog_can_import_cleanup_without_third_party_packages():
    subprocess.run([sys.executable, '-S', '-c', 'from tools.review_cache import cleanup'], check=True)


def report(video, scene_data, times, score=4):
    return {'stage': 'source', 'scene': 0, 'media_sha256': review.file_digest(video),
        'scene_sha256': editor.digest(scene_data), 'policy_sha256': editor.policy_digest(), 'model': 'free',
        'frames': [{'at_seconds': t, 'frame_sha256': 'a' * 64} for t in times],
        'verdict': {'scene': 0, 'score': score, 'subject_visible': True, 'contradiction': False,
            'synthetic_or_still': False, 'text_readable': True,
            'evidence': [{'at_seconds': t, 'observation': 'The coffee pot is visible', 'subject_box': [.1, .1, .9, .9]} for t in times]}}


def test_positive_hit_requires_same_media_and_payload(tmp_path, monkeypatch, store):
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'video')
    times, plan = [1., 3., 5.], scene()
    key = cache.cache_key('source', review.file_digest(video), plan, 0, times)
    cache.put(key, {'kind': 'positive', 'report': report(video, plan, times), 'candidate': {}})
    sampler = Mock(side_effect=RuntimeError('cache miss'))
    monkeypatch.setattr(review, 'sample_sheet', sampler)
    result = review.review_frames(video, plan, 0, times, tmp_path, stage='source')
    assert result['verdict']['score'] == 4
    sampler.assert_not_called()
    for changed in ({**plan, 'narration': 'A different event.'}, {**plan, 'headline': 'Different headline'},
                    {**plan, 'visual_contract': {'must_show': 'kettle'}}):
        with pytest.raises(RuntimeError, match='cache miss'):
            review.review_frames(video, changed, 0, times, tmp_path, stage='source')
    video.write_bytes(b'different')
    with pytest.raises(RuntimeError, match='cache miss'):
        review.review_frames(video, plan, 0, times, tmp_path, stage='source')


def test_prompt_digest_excludes_policy_and_changes_with_prompt(tmp_path, monkeypatch):
    original = editor.review_digest()
    old_policy = editor.policy_digest()
    monkeypatch.setattr(editor, 'policy', lambda: {'changed': True})
    assert editor.review_digest() == original and editor.policy_digest() != old_policy
    monkeypatch.setattr(editor, 'PROMPTS', tmp_path)
    (tmp_path / 'tech_video_frames.md').write_text('changed review instructions')
    assert editor.review_digest() != original


def test_existing_verdict_rejudged_against_current_bar(tmp_path, monkeypatch, store):
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'video')
    times, plan = [1., 3., 5.], scene()
    item = report(video, plan, times)
    key = cache.cache_key('source', review.file_digest(video), plan, 0, times)
    cache.put(key, {'kind': 'positive', 'report': item})
    rules = deepcopy(review.policy())
    rules['min_subject_area'] = .9
    monkeypatch.setattr(review, 'policy', lambda: rules)
    sampler = Mock(side_effect=RuntimeError('fresh review required'))
    monkeypatch.setattr(review, 'sample_sheet', sampler)
    with pytest.raises(review.NegativeFrameVerdict):
        review.review_frames(video, plan, 0, times, tmp_path, stage='source')
    sampler.assert_not_called()


def test_ttl_and_store_errors(monkeypatch, store):
    key = 'a' * 64
    cache.put(key, {'kind': 'negative', 'reason': 'no subject'})
    path = f'/contents/review-cache/{key}.json'
    now = datetime.now(timezone.utc)
    store.records[path]['stored_at'] = (now - timedelta(days=2, hours=23)).isoformat()
    assert cache.get(key, now)
    store.records[path]['stored_at'] = (now - timedelta(days=3, minutes=1)).isoformat()
    assert cache.get(key, now) is None
    cache.put(key, {'kind': 'negative', 'reason': 'updated'})
    assert cache.get(key, now + timedelta(seconds=1))['reason'] == 'updated'
    monkeypatch.setattr(store, 'read_path', Mock(side_effect=RuntimeError('offline')))
    assert cache.get(key) is None
    cache.put(key, {'kind': 'negative'})


def test_unavailable_and_malformed_never_cached(tmp_path, monkeypatch, store):
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'video')
    monkeypatch.setattr(review, '_review_frames', Mock(side_effect=ReviewUnavailable('offline')))
    with pytest.raises(ReviewUnavailable):
        review.review_frames(video, scene(), 0, [1, 3, 5], tmp_path, stage='source')
    assert not store.records
    monkeypatch.setattr(review, '_review_frames', Mock(side_effect=ValueError('malformed')))
    with pytest.raises(ValueError):
        review.review_frames(video, scene(), 0, [1, 3, 5], tmp_path, stage='source')
    assert not store.records


def test_legacy_vision_cache_does_not_decide_metadata_selection(tmp_path, monkeypatch, store):
    from tools import youtube_daily
    story = youtube_daily.DailyStory('tech_history', 'coffee', 'Coffee brewing.', [], '2026-11-22',
                                    visual_queries=[('coffee brewing', ('coffee',))])
    plan = {'narration': 'Coffee brewing.', 'headline': 'Coffee pot', 'visual_contract': {'must_show': 'coffee pot'},
            'visual_queries': story.visual_queries}
    def candidate(i):
        return {'provider': 'pexels', 'remote_id': str(i), 'source_url': f'https://www.pexels.com/video/coffee-pot-brewing-{i}/',
            'video_url': f'https://videos.pexels.com/video-files/{i}/{i}.mp4', 'title': f'coffee pot brewing {i}',
            'license': 'Pexels License', 'license_url': 'https://www.pexels.com/license/', 'author': 'Operator'}
    clips = [candidate(i) for i in range(7)]
    video = tmp_path / 'old.mp4'
    video.write_bytes(b'old')
    times = [round(6 * f, 3) for f in (.12, .5, .88)]
    rejected = report(video, plan, times, score=1)
    for item in clips[:6]:
        identity = cache.candidate_identity(item)
        cache.put(cache.cache_key('source', identity, plan, 0, times),
                  {'kind': 'negative', 'report': rejected, 'candidate': identity, 'reason': 'wrong footage'})
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: clips)
    downloads = []
    def download(url, path):
        downloads.append(url)
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 9)
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    reviewer = Mock(side_effect=AssertionError("unexpected image review"))
    monkeypatch.setattr(review, 'review_frames', reviewer)
    monkeypatch.setattr(review, 'sample_sheet', lambda _, times, path:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))
    kind, _, meta = review._select_reviewed_clip_once(story, plan, tmp_path, tmp_path / 'stock', 0, 6, set())
    assert kind == 'video' and meta['stock_remote_id'] == '0'
    assert downloads == [clips[0]['video_url']]
    reviewer.assert_not_called()
    ledger_path = next((tmp_path / 'visual_review/scene_0').glob('candidate_ledger_*.json'))
    ledger = json.loads(ledger_path.read_text())
    assert len(ledger['candidates']) == 1
    assert ledger['candidates'][0]['status'] == 'source_approved'
