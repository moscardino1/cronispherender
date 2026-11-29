"""Generation repairs and durable review holds keep approved delivery separate."""
from datetime import datetime, timedelta
from unittest.mock import Mock
import base64
import importlib.util
import json
from pathlib import Path

import pytest

from tools.evening_script import validate_new_visual_queries
from tools.tech_video_editor import repair_footage_queries, validate_scenes
from tools import review_retry_state


def test_dns_failed_drafts_repair_only_visual_metadata():
    from copy import deepcopy
    from tools.visual_subject_plan import VisualPlanError
    from tools.tech_history import load_catalog, select_episode
    from tools.tech_video_editor import reviewed_facts
    source, _ = select_episode(datetime.fromisoformat('2026-11-20T09:00:00-05:00').date(), load_catalog())
    folder = Path(__file__).parent / 'fixtures' / 'origins_45526264695'
    for path in sorted(folder.glob('editorial_draft_*.json')):
        scenes = json.loads(path.read_text())['scenes']
        before = deepcopy(scenes)
        with pytest.raises(VisualPlanError) as failure:
            validate_scenes(scenes, reviewed_facts(source), generated_plan=True)
        assert failure.value.scene == 1 and failure.value.subject == 'computer screen'
        repair_footage_queries(scenes, source['fact_notes'])
        validate_scenes(scenes, reviewed_facts(source), generated_plan=True)
        assert [s['narration'] for s in scenes] == [s['narration'] for s in before]
        assert all(s['visual_queries'][0][1] == ['web browser'] for s in scenes)
        assert all('no readable text' in s['visual_contract']['must_show'] for s in scenes)


def test_global_title_and_headline_cannot_authorize_another_scenes_subject():
    from tools.visual_subject_plan import VisualPlanError
    draft = {'title': 'Smartphone chip at a data center', 'scenes': [
        {'headline': 'Smartphone chip data center', 'narration': 'A new policy restricts online access.',
         'visual_query': 'smartphone chip'}]}
    with pytest.raises(VisualPlanError) as exc:
        validate_new_visual_queries(draft)
    assert exc.value.scene == 1 and exc.value.evidence_scope == 'scene narration'


def test_visual_repair_changes_only_query_and_records_provenance(tmp_path, monkeypatch):
    from copy import deepcopy
    from tools.evening_script import repair_visual_metadata, VisualMetadataUnavailable
    from tools.visual_subject_plan import VisualPlanError
    draft = {'scenes': [{'narration': 'Emoji changed messages on phones.', 'visual_query': 'electronic chip'}]}
    original = deepcopy(draft)
    error = VisualPlanError(1, 'electronic chip', ('electronic', 'chip'), 'scene narration', 'wrong subject')
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'visual_query': 'emoji phone screen'})
    repair_visual_metadata(draft, error, 'writer:free', tmp_path, 0)
    validate_new_visual_queries(draft)
    assert draft['scenes'][0]['narration'] == original['scenes'][0]['narration']
    reports = list((tmp_path / 'visual_diagnostics').rglob('visual_repair_0_1.json'))
    assert len(reports) == 1
    assert json.loads(reports[0].read_text())['request']['rejected_query'] == 'electronic chip'
    with pytest.raises(VisualPlanError):
        repair_visual_metadata(draft, error, 'writer:free', tmp_path, 1)


def test_visual_metadata_failure_does_not_blacklist_sources(tmp_path):
    from tools.evening_script import VisualMetadataUnavailable
    from tools.reel_editorial_retry import write_story, rejected_urls
    def fail(*args, **kwargs):
        raise VisualMetadataUnavailable('no filmable subject')
    sources = [{'edition': 'tech_files', 'url': 'https://example.org/report'}]
    with pytest.raises(VisualMetadataUnavailable):
        write_story(fail, sources, '2026-11-24', tmp_path)
    assert not rejected_urls(tmp_path, '2026-11-24')


def test_visual_repair_empty_then_grounded_courtroom_preserves_speech(tmp_path, monkeypatch):
    from tools.evening_script import repair_visual_plans
    scene = {'narration': 'The court heard the case.', 'visual_query': 'computer keyboard typing',
             'evidence': [{'quote': 'The court heard the case during proceedings.'}]}
    responses = iter([{'visual_query': ''}, {'visual_query': 'courtroom'}])
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: next(responses))
    counters = {}
    repair_visual_plans({'scenes': [scene]}, 'free:free', tmp_path, 0, counters)
    assert scene['narration'] == 'The court heard the case.'
    assert scene['visual_query'] == 'courtroom interior'
    assert scene['visual_subject_plan']['relationship'] == 'illustrative legal venue'
    assert counters == {1: 2}


def test_visual_repair_budget_persists_between_packaging_rounds(tmp_path, monkeypatch):
    from tools.evening_script import repair_visual_plans, VisualMetadataUnavailable
    scene = {'narration': 'A chip was released.', 'visual_query': 'person using laptop'}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'visual_query': ''})
    counters = {}
    with pytest.raises(VisualMetadataUnavailable):
        repair_visual_plans({'scenes': [scene]}, 'free:free', tmp_path, 0, counters)
    assert counters == {1: 2}
    with pytest.raises(VisualMetadataUnavailable):
        repair_visual_plans({'scenes': [scene]}, 'free:free', tmp_path, 1, counters)
    assert counters == {1: 2}


def test_courtroom_alias_cannot_illustrate_unrelated_chip():
    from tools.visual_subject_plan import VisualPlanError
    with pytest.raises(VisualPlanError):
        validate_new_visual_queries({'scenes': [{'narration': 'A new chip was released.',
                                                 'visual_query': 'courtroom interior'}]})


def test_archived_chat_scene_gets_grounded_interface_without_model_call(tmp_path, monkeypatch):
    from tools.evening_script import repair_visual_plans
    from tools.evening_render import approved_scene_queries
    fixture = Path(__file__).parent / 'fixtures/tech_files_45718898149/visual_repair.json'
    item = json.loads(fixture.read_text())
    scene = {'narration': item['request']['narration'], 'visual_query': item['request']['rejected_query'],
             'evidence': [{'quote': 'What happens to your private conversations when an AI company goes bankrupt?'}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: pytest.fail('unexpected model call'))
    repair_visual_plans({'scenes': [scene]}, 'free:free', tmp_path, 0, {})
    assert scene['visual_query'] == 'messaging interface'
    assert scene['narration'] == item['request']['narration']
    assert scene['visual_subject_plan']['relationship'] == 'illustrative messaging interface'
    assert approved_scene_queries(scene, scene['narration'])[0][0] == 'messaging interface'


def test_archived_court_scene_repairs_single_word_query(tmp_path, monkeypatch):
    from tools.evening_script import repair_visual_plans
    fixture = Path(__file__).parent / 'fixtures/tech_files_45716635996/visual_repair.json'
    item = json.loads(fixture.read_text())
    scene = {'narration': item['request']['narration'], 'visual_query': item['request']['rejected_query'],
             'evidence': [{'quote': 'The AGs are asking the bankruptcy court to block the sale.'}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: item['response'])
    repair_visual_plans({'scenes': [scene]}, 'free:free', tmp_path, 0, {})
    assert scene['visual_query'] == 'courtroom interior'
    assert scene['narration'] == item['request']['narration']


def test_generic_subject_failure_is_typed_and_has_empty_tokens():
    from tools.visual_subject_plan import VisualPlanError
    draft = {'scenes': [{'narration': 'A web address locates an internet service.', 'visual_query': 'computer screen'}]}
    with pytest.raises(VisualPlanError) as exc:
        validate_new_visual_queries(draft)
    assert exc.value.scene == 1 and exc.value.tokens == ()
    assert exc.value.subject == 'computer screen'


def test_new_queries_reject_generic_repetition_and_wrong_subject():
    draft = {"title": "Emoji changed phone messages", "scenes": [
        {"narration": "Emoji appeared on phones.", "headline": "Emoji on phones",
         "visual_query": "typing on computer"},
        {"narration": "People used emoji in messages.", "headline": "Messages gained emoji",
         "visual_query": "typing on computer"}]}
    with pytest.raises(ValueError, match="no concrete filmable subject"):
        validate_new_visual_queries(draft)
    draft["scenes"][0]["visual_query"] = "emoji phone screen"
    draft["scenes"][1]["visual_query"] = "emoji phone screen"
    with pytest.raises(ValueError, match="repeats another scene"):
        validate_new_visual_queries(draft)
    draft["scenes"][1]["visual_query"] = "skyscraper office video"
    with pytest.raises(ValueError, match="must name a subject"):
        validate_new_visual_queries(draft)


def test_generated_origins_repairs_duplicates_from_named_subject():
    scenes = [{"headline": f"Coffee scene {i}", "narration": "The coffee pot showed whether it was empty.",
               "visual_note": "A coffee pot in use", "visual_contract": {"must_show": "A clearly visible coffee pot",
               "context": "illustrative", "reject": ["unrelated offices"]},
               "visual_queries": [["typing on computer", ["computer"]],
                                  ["typing on computer", ["computer"]],
                                  ["person using laptop", ["computer"]]]} for i in range(3)]
    # Keep this test on the query repair, independent of the narration word floor.
    repair_footage_queries(scenes)
    assert len({scene["visual_queries"][0][0] for scene in scenes}) == 3
    assert all(len({q for q, _ in scene["visual_queries"]}) == 3 for scene in scenes)
    assert all(anchors == ["coffee pot"] for scene in scenes for _, anchors in scene["visual_queries"])


def test_generated_anchor_can_name_a_specific_shot_of_the_reviewed_subject():
    from tools.tech_history import load_catalog, select_episode
    from tools.tech_video_editor import reviewed_facts, subject_words_supported
    original, _ = select_episode(datetime.fromisoformat("2026-11-20T09:00:00-05:00").date(), load_catalog())
    assert "address" in reviewed_facts(original).lower()
    assert subject_words_supported({"web browser address bar"}, reviewed_facts(original))
    assert subject_words_supported({"web browser on a computer screen"}, "Every web request depends on this translation.")
    assert subject_words_supported({"web browser on a computer screen"}, "A domain name resolves through DNS servers.")
    assert not subject_words_supported({"office computer screen"}, reviewed_facts(original))
    next_story, _ = select_episode(datetime.fromisoformat("2026-11-21T09:00:00-05:00").date(), load_catalog())
    assert subject_words_supported({"pdp-11 computer"}, reviewed_facts(next_story))


def test_broadened_search_can_find_same_subject_clip_after_primary_misses(tmp_path, monkeypatch):
    import json
    from tools.tech_video_review import _select_reviewed_clip_once
    from tools.youtube_daily import DailyStory
    from tools import youtube_daily, tech_video_review
    story = DailyStory("tech_history", "Coffee pot", "A coffee pot was filmed.", [], "2026-11-22",
                       visual_queries=[("coffee brewing", ("coffee",))])
    candidate = {"provider": "pexels", "remote_id": "42", "title": "Coffee pot close up",
                 "source_url": "https://www.pexels.com/video/42/", "video_url": "https://videos.pexels.com/42.mp4",
                 "author": "Camera operator", "license": "Pexels License", "license_url": "https://www.pexels.com/license/"}
    searched = []
    def search(query, limit):
        searched.append(query)
        return [candidate] if query == "coffee brewing close up" else []
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", search)
    monkeypatch.setattr(youtube_daily, "_download_stock_video", lambda url, path: path.write_bytes(b"moving-video"))
    monkeypatch.setattr(youtube_daily, "_media_duration", lambda *a: 9)
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda *a: set())
    monkeypatch.setattr(youtube_daily, "_record_stock_video_use", lambda *a: None)
    scene = {"headline": "Coffee pot", "visual_queries": story.visual_queries}
    from tools.tech_video_editor import digest
    monkeypatch.setattr(tech_video_review, "review_frames", lambda *a, **k: {"verdict": {"score": 4},
        "scene": 0, "scene_sha256": digest(scene), "media_sha256": "reviewed"})
    kind, clip, _ = _select_reviewed_clip_once(story, scene, tmp_path,
                                               tmp_path / "stock", 0, 6, set())
    attempts = json.loads((tmp_path / "visual_review/scene_0/attempts.json").read_text())
    assert kind == "video" and clip.exists()
    assert searched[:2] == ["coffee brewing", "coffee brewing close up"]
    assert attempts[0]["broadened"] is True and attempts[0]["accepted"] is True


def test_review_failure_holds_checkpoint_without_creating_delivery(monkeypatch):
    records = {}
    class Store:
        def read_path(self, path):
            return dict(records.get(path, {})), "sha" if path in records else None
        def write_path(self, path, record, sha):
            records[path] = dict(record)
    monkeypatch.setattr(review_retry_state, "_store", lambda token=None: Store())
    monkeypatch.setattr(review_retry_state, "provider_reset", lambda provider, token=None: 0)
    now = datetime.fromisoformat("2026-11-22T14:00:00-05:00")
    first = review_retry_state.record_unavailable("2026-11-22", "origins", "token", now)
    second = review_retry_state.record_unavailable("2026-11-22", "origins", "token", now)
    third = review_retry_state.record_unavailable("2026-11-22", "origins", "token", now)
    assert first["not_before"] == (now + timedelta(hours=2)).isoformat()
    assert second["defers"] == 2
    assert third["not_before"].startswith("2026-11-23T09:00")
    assert all("review-retry" in path for path in records)


def test_known_free_reset_defers_only_five_minutes_past_reset(monkeypatch):
    records = {}
    class Store:
        def read_path(self, path):
            return dict(records.get(path, {})), None
        def write_path(self, path, record, sha):
            records[path] = dict(record)
    monkeypatch.setattr(review_retry_state, "_store", lambda token=None: Store())
    now = datetime.fromisoformat("2026-11-22T14:00:00-05:00")
    reset = (now + timedelta(minutes=50)).timestamp()
    monkeypatch.setattr(review_retry_state, "provider_reset",
                        lambda provider, token=None: reset if provider == "openrouter" else 0)
    hold = review_retry_state.record_unavailable("2026-11-22", "tech_files", "token", now)
    assert datetime.fromisoformat(hold["not_before"]) == now + timedelta(minutes=55)
    assert hold["reason"] == "review_quota"
    assert not any("reel-delivery-queue" in path for path in records)


def test_vision_quota_preflight_is_typed_and_uses_vision_reset(monkeypatch):
    import time
    from tools import openrouter_client
    reset = time.time() + 3600
    monkeypatch.setattr(openrouter_client, '_DAILY_QUOTA_RESET', 0)
    monkeypatch.setattr(review_retry_state, 'provider_reset', lambda provider, token=None: reset if provider == 'openrouter' else time.time() + 60)
    with pytest.raises(openrouter_client.ReviewUnavailable) as error:
        openrouter_client.require_vision_review_available()
    assert error.value.provider == 'openrouter' and error.value.modality == 'vision' and error.value.reset_at == reset
    class Store:
        def read_path(self, path): return {}, None
        def write_path(self, path, record, sha): pass
    monkeypatch.setattr(review_retry_state, '_store', lambda token=None: Store())
    now = datetime.fromtimestamp(reset - 3600, review_retry_state.TZ)
    hold = review_retry_state.record_unavailable('2026-11-25', 'origins', 'token', now, error=error.value)
    assert datetime.fromisoformat(hold['not_before']).timestamp() == pytest.approx(reset + 300)


def test_origins_known_vision_quota_stops_before_writer_or_render(tmp_path, monkeypatch):
    import time
    from tools import openrouter_client, tech_history, tech_video_editor
    monkeypatch.setattr(openrouter_client, '_DAILY_QUOTA_RESET', time.time() + 1800)
    monkeypatch.setattr(tech_video_editor, 'prepare_episode', lambda *a, **k: pytest.fail('writer should not run'))
    monkeypatch.setattr(tech_history, '_render_episode', lambda *a, **k: pytest.fail('render should not run'))
    with pytest.raises(openrouter_client.ReviewUnavailable) as exc:
        tech_history.render_episode({'id': 'same-episode'}, '2026-11-25', tmp_path)
    assert exc.value.modality == 'vision' and exc.value.provider == 'openrouter'


def test_watchdog_waits_for_review_reset_then_resumes_the_same_slot():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("review_recovery", root / ".github/scripts/dispatch_due_reels.py")
    scheduler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scheduler)
    config = json.loads((root / "editorial/reel_schedule.json").read_text())
    config["slots"] = [config["slots"][1]]
    hold = {"not_before": "2026-11-22T16:00:00-05:00", "reason": "review_quota"}
    calls = []
    def request(path, *, method="GET", **kwargs):
        calls.append((method, path))
        if path.endswith("/review-retry/2026-11-22-origins.json"):
            return {"content": base64.b64encode(json.dumps(hold).encode()).decode()}
        if path.endswith("/runs"):
            return {"workflow_runs": []}
        return None
    api = Mock(request=Mock(side_effect=request))
    before = scheduler.recover(api, datetime.fromisoformat("2026-11-22T15:00:00-05:00"), config)[0]
    assert before["status"] == "review_retry_wait"
    assert not any(method == "POST" for method, _ in calls)
    after = scheduler.recover(api, datetime.fromisoformat("2026-11-22T16:01:00-05:00"), config)[0]
    assert after["status"] == "recovery_dispatched"
    assert any(method == "POST" for method, _ in calls)
