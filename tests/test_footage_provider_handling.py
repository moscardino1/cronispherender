import json
from unittest.mock import Mock

import pytest
import requests

from tools import reel_visuals, tech_video_review as review, youtube_daily
from tools.openrouter_client import ReviewUnavailable
from tools.youtube_daily import DailyStory


def candidate(provider, ident):
    host = 'upload.wikimedia.org' if provider == 'Wikimedia Commons' else 'videos.pexels.com'
    return {'provider': provider, 'remote_id': str(ident), 'source_url': f'https://{host}/page/{ident}',
            'video_url': f'https://{host}/{ident}.mp4', 'title': 'coffee pot brewing',
            'license': 'license', 'license_url': 'https://example.com/license', 'author': 'Author'}


@pytest.fixture
def setup_scene(monkeypatch):
    review.PROVIDER_COOLDOWN.clear()
    clock = [1000]
    monkeypatch.setattr(review.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 10)
    monkeypatch.setattr(review, 'review_frames', lambda video, scene, index, *a, **k:
        {'verdict': {'score': 4}, 'scene': index, 'scene_sha256': review.digest(scene), 'media_sha256': 'fake'})
    story = DailyStory('tech_history', 'Coffee pot', 'A coffee pot was filmed.', [], '2026-11-22',
                       visual_queries=[('coffee brewing', ('coffee',))])
    scene = {'headline': 'Coffee pot', 'visual_queries': story.visual_queries}
    yield story, scene, clock
    review.PROVIDER_COOLDOWN.clear()


def select(tmp_path, setup_scene, index=0):
    story, scene, _ = setup_scene
    return review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', index, 6, set())


def rate_limited(retry_after='120'):
    response = requests.Response()
    response.status_code = 429
    if retry_after is not None:
        response.headers['Retry-After'] = retry_after
    return requests.HTTPError(response=response)


def test_rate_limited_commons_falls_back_and_cools_down_next_scene(tmp_path, monkeypatch, setup_scene):
    commons, pexels = candidate('Wikimedia Commons', 1), candidate('pexels', 2)
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [commons, pexels])
    calls = []
    def download(url, path):
        calls.append(url)
        if 'wikimedia' in url:
            raise rate_limited()
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    assert select(tmp_path, setup_scene)[2]['stock_provider'] == 'pexels'
    assert review.PROVIDER_COOLDOWN['Wikimedia Commons'] == 1120
    assert select(tmp_path, setup_scene, 1)[2]['stock_provider'] == 'pexels'
    assert len([url for url in calls if 'wikimedia' in url]) == 1
    setup_scene[2][0] = 1121
    assert select(tmp_path, setup_scene, 2)[2]['stock_provider'] == 'pexels'
    assert len([url for url in calls if 'wikimedia' in url]) == 2


@pytest.mark.parametrize('header,seconds', [(None, 300), ('invalid', 300), ('5', 60), ('5000', 900), ('120', 120)])
def test_retry_after_defaults_and_clamps(monkeypatch, setup_scene, header, seconds):
    review._cooldown_provider('Wikimedia Commons', rate_limited(header).response)
    assert review.PROVIDER_COOLDOWN['Wikimedia Commons'] == 1000 + seconds


def test_oversize_does_not_spend_candidate_budget(tmp_path, monkeypatch, setup_scene):
    clips = [candidate('pexels', i) for i in range(1, 9)]
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: clips)
    def download(url, path):
        if not url.endswith('/8.mp4'):
            raise RuntimeError('stock video too large: 100 bytes')
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    assert select(tmp_path, setup_scene)[2]['stock_remote_id'] == '8'
    attempts = json.loads((tmp_path / 'visual_review/scene_0/attempts.json').read_text())
    assert sum(a.get('failure_type') == 'oversize' for a in attempts) == 7


def test_all_oversize_raises_visual_rejection(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('pexels', 1)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', Mock(side_effect=RuntimeError('stock video exceeded max bytes: 10')))
    with pytest.raises(review.VisualPlanRejected):
        select(tmp_path, setup_scene)


def test_unrelated_runtime_error_propagates(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('pexels', 1)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(b'video'))
    monkeypatch.setattr(review, 'review_frames', Mock(side_effect=RuntimeError('unrelated')))
    with pytest.raises(RuntimeError, match='unrelated'):
        select(tmp_path, setup_scene)


def test_remaining_limited_candidate_raises_unavailable(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('Wikimedia Commons', 1), candidate('Wikimedia Commons', 2)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', Mock(side_effect=rate_limited()))
    with pytest.raises(ReviewUnavailable, match='rate limited'):
        select(tmp_path, setup_scene)


def test_limited_provider_without_skipped_candidates_and_rejected_others_is_visual(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('Wikimedia Commons', 1), candidate('pexels', 2)] if a[0] == 'coffee brewing' else [])
    def download(url, path):
        if 'wikimedia' in url:
            raise rate_limited()
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    monkeypatch.setattr(review, 'review_frames', Mock(side_effect=review.VisualPlanRejected('wrong subject')))
    with pytest.raises(review.VisualPlanRejected, match='no visually relevant'):
        select(tmp_path, setup_scene)


def test_user_agent_default_and_config(monkeypatch):
    monkeypatch.delenv('FOOTAGE_CONTACT_URL', raising=False)
    assert 'https://github.com/moscardino1/cronispherender' in reel_visuals.footage_user_agent()
    monkeypatch.setenv('FOOTAGE_CONTACT_URL', 'https://example.org/contact')
    assert 'https://example.org/contact' in reel_visuals.footage_user_agent()


def test_white_desktop_metadata_survives_vision_outage(tmp_path, monkeypatch, setup_scene):
    from tools.white_footage import require_evidence
    from tools.tech_video_query_plan import provenance

    story, scene, _ = setup_scene
    story.visual_queries = [("laptop screen", ("laptop", "computer")),
                            ("desktop workstation", ("desktop", "workstation"))]
    scene.update(start=0, end=6, visual_queries=story.visual_queries, metadata_subject="desktop_workflow",
                 visual_contract={"must_show": "A real desktop computer showing software use."})

    def pexels(label, ident):
        return {**candidate("pexels", ident), "title": f"{label} {ident}",
                "source_url": f"https://www.pexels.com/video/{label.replace(' ', '-')}-{ident}/",
                "video_url": f"https://videos.pexels.com/video-files/{ident}/{ident}.mp4",
                "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
                "context": "Illustrative footage"}

    ambiguous = pexels("a laptop on a table", 11)
    plane = pexels("a computer screen in a skydiving plane using software", 12)
    cleared = pexels("woman using a laptop", 13)
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates",
                        lambda query, **opts: [ambiguous, plane] if query == "laptop screen" else [cleared])
    vision = Mock(side_effect=ReviewUnavailable("all free vision models returned HTTP 429"))
    monkeypatch.setattr(review, "review_frames", vision)
    downloads = []
    def download(url, path):
        downloads.append(url)
        path.write_bytes(b"stock")
    monkeypatch.setattr(youtube_daily, "_download_stock_video", download)
    monkeypatch.setattr(review, "sample_sheet", lambda _, times, path:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))

    _, _, meta = select(tmp_path, setup_scene)
    assert vision.call_count == 1
    assert plane["video_url"] not in downloads
    assert meta["stock_remote_id"] == "13"
    assert require_evidence(scene, meta, 0)["matched_terms"] == ["laptop", "using"]
    assert "verdict" not in meta["visual_review"]
    assert json.loads((tmp_path / "visual_review/scene_0/attempts.json").read_text())[0]["failure_type"] == "footage_review_provider_unavailable"
    with pytest.raises(ValueError, match="Invalid White desktop"):
        require_evidence(scene, {**meta, "stock_description": "Parachute footage"}, 0)
    broken = {**meta, "visual_review": {**meta["visual_review"], "media_sha256": "b" * 64}}
    assert broken["query_provenance"] != provenance(scene, 0, meta["stock_query"], broken["visual_review"])
    with pytest.raises(ValueError, match="Invalid White desktop"):
        require_evidence(scene, broken, 0)

    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *a, **k: [plane])
    with pytest.raises(review.VisualPlanRejected):
        select(tmp_path, setup_scene, index=1)
    assert vision.call_count == 1
    assert plane["video_url"] not in downloads

    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *a, **k: [ambiguous])
    with pytest.raises(ReviewUnavailable, match="HTTP 429"):
        select(tmp_path, setup_scene, index=2)
