"""Exercise the same-day selection handoff without providers or publishing."""
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from tests.test_forced_news_sources import runner
from tests.test_reel_queue_drain import CONFIG, State, drain
from tests.test_review_budget import Store
from tools import daily_news_sources, review_retry_state as retries, run_evening_briefing_job as job
from tools.white_footage import FootageMetadataNoMatch

DAY = "2026-12-17"
START = datetime.fromisoformat(DAY + "T17:53:34-05:00")
OLD = "Manufacturer delays launch of compact solar chargers"
NEW = "City approves electric railway expansion"


def reports(title, edition):
    return [{"id": f"s{i}", "url": f"https://example.org/{title.split()[0]}/{i}", "title": title,
             "published_at": START.isoformat(), "newsroom": outlet, "text": title,
             **({"edition": edition} if edition != "after_close" else {})}
            for i, outlet in enumerate(("AP", "Reuters"))]


@pytest.fixture
def setup(runner, monkeypatch):
    store = Store()
    monkeypatch.setattr(retries, "_store", lambda *args: store)
    monkeypatch.setattr("requests.sessions.Session.request", lambda *a, **kw: pytest.fail("network"))
    monkeypatch.setattr("tools.story_claims.enabled", lambda slot: False)
    monkeypatch.setattr("tools.files_white.selected", lambda *a: False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("SCHEDULED_WHITE_STORY", "1")
    job.datetime.now.return_value = START
    runner["write_story"].side_effect = lambda writer, sources, day, *a, **kw: {
        "title": sources[0]["title"], "sources": sources, "date": day,
        "edition": sources[0].get("edition", "after_close"),
        "scenes": [{"narration": "A railway opens.", "visual_query": "railway"}],
        "narration": "A railway opens."}
    runner["validate_artifact"].return_value = {}
    return runner, store


@pytest.mark.parametrize("slot,edition,reason", [
    ("news", "after_close", "no_compatible_white_beat"),
    ("hot", "daily_news", "no_compliant_white_cut"),
    ("tech_files", "tech_files", "opening_visual_unfilmable"),
])
def test_only_the_story_is_exhausted(setup, monkeypatch, slot, edition, reason):
    runner, store = setup
    monkeypatch.setenv("REEL_EDITION", edition)
    monkeypatch.setenv("REEL_SLOT", "hot" if slot == "hot" else "news")
    original = reports(OLD, edition)
    closing = Mock(return_value=original)
    monkeypatch.setattr(job, "collect_reports", closing)
    collect = runner["collect_fresh_reports"]
    collect.return_value = original
    render = runner["render_with_visual_recovery"]
    if reason == "opening_visual_unfilmable":
        write = runner["write_story"].side_effect
        def abstract(*args, **kwargs):
            return {**write(*args, **kwargs), "scenes": [{"narration": OLD, "visual_query": "new policy"}]}
        runner["write_story"].side_effect = abstract
    else:
        render.side_effect = FootageMetadataNoMatch(1, reason=reason)
    with pytest.raises(FootageMetadataNoMatch) as failed:
        job.main()
    assert failed.value.reason == reason
    if reason == "opening_visual_unfilmable":
        render.assert_not_called()
        runner["write_story"].side_effect = write
    runner["defer"].assert_not_called()
    runner["upload_artifact"].assert_not_called()
    held = retries.record_unavailable(DAY, slot, "test", START, failed.value)
    assert held["footage_detail"] == reason and not held["retry_exhausted"]
    assert not any("delivery-queue" in p for p in store.records)
    assert datetime.fromisoformat(held["not_before"]) == START + timedelta(minutes=20)
    api = State([])
    api.records.update(store.records)
    config = {**CONFIG, "slots": [s for s in CONFIG["slots"] if s["id"] == slot]}
    request = api.request
    def runs(path, **kwargs):
        if path.endswith("/runs"):
            return {"workflow_runs": [{"id": 123, "head_branch": "main", "status": "completed",
                "conclusion": "failure", "created_at": START.isoformat(), "updated_at": START.isoformat()}]}
        return request(path, **kwargs)
    api.request = runs
    assert drain.recover(api, START + timedelta(minutes=19), config)[0]["status"] == "review_retry_wait"
    assert not api.sent
    due = START + timedelta(minutes=20)
    assert drain.recover(api, due, config)[0]["status"] == "recovery_dispatched"
    assert api.sent == [{"publish": "true", "source_run_id": "123"}]

    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("REPLAY_SOURCE_RUN", api.sent[0]["source_run_id"])
    monkeypatch.setenv("GITHUB_RUN_ID", "124")
    job.datetime.now.return_value = due - timedelta(seconds=1)
    assert job.main()["reason"] == "review_retry_wait"
    assert runner["write_story"].call_count == 1
    job.datetime.now.return_value = due
    render.side_effect = None
    def select(day, target, **kwargs):
        assert target == ("tech_files" if slot == "tech_files" else "daily_news")
        syndicated = [{**s, "url": s["url"] + "-syndicated"} for s in reports(OLD, target)]
        return daily_news_sources.select_reports([*original, *syndicated, *reports(NEW, target)], now=due, **kwargs)
    collect.side_effect = select
    assert job.main() == {"queued": True}
    excluded = {s["url"] for s in original}
    assert runner["resume_script"].call_args.kwargs["excluded_urls"] >= excluded
    assert runner["resume_reports"].call_args.kwargs["excluded_urls"] >= excluded
    assert collect.call_args.kwargs["excluded_urls"] >= excluded
    assert daily_news_sources.repeated_story({"title": OLD, "url": "https://other.test/new"},
                                           collect.call_args.kwargs["recent_stories"])
    assert closing.call_count == (1 if edition == "after_close" else 0)
    selected = render.call_args.args[0]
    assert selected["title"] == NEW and selected["presentation"] == "white_story_v1"
    assert selected["delivery_queue_id"] == f"{DAY}-{slot}"
    assert runner["write_story"].call_count == 2
    runner["validate_artifact"].assert_called_once()
    runner["defer"].assert_called_once()
    runner["upload_artifact"].assert_not_called()
    retries.clear_unavailable(DAY, slot, "test")
    assert "unfilmable_story" not in store.records[f"/contents/review-retry/{DAY}-{slot}.json"]


def test_no_alternate_chain_or_overnight_reselection(setup):
    _, store = setup
    miss = FootageMetadataNoMatch(1, reason="no_compatible_white_beat")
    miss.unfilmable_story = {"title": OLD}
    first = retries.record_unavailable(DAY, "tech_files", "test", START, miss)
    assert not first["retry_exhausted"]
    api = State([])
    api.records.update(store.records)
    config = {**CONFIG, "slots": [s for s in CONFIG["slots"] if s["id"] == "tech_files"]}
    tomorrow = START + timedelta(hours=16)
    assert drain.recover(api, tomorrow, config, editorial_day=DAY)[0]["status"] == "stale_slot_dropped"
    assert not api.sent
    assert retries.record_unavailable(DAY, "tech_files", "test", START + timedelta(minutes=25), miss)["retry_exhausted"]
    late = retries.record_unavailable(DAY, "news", "test", START.replace(hour=20, minute=50), miss)
    assert late["retry_exhausted"] and "unfilmable_story" not in late


def test_pending_queue_prevents_alternate(setup):
    runner, _ = setup
    runner["queue"].return_value.read.return_value = ({"state": "queued"}, "sha")
    runner["collect_fresh_reports"].return_value = reports(OLD, "daily_news")
    runner["render_with_visual_recovery"].side_effect = FootageMetadataNoMatch(1, reason="no_compliant_white_cut")
    with pytest.raises(FootageMetadataNoMatch) as failed:
        job.main()
    assert not hasattr(failed.value, "unfilmable_story")
    runner["defer"].assert_not_called()


def test_metadata_exhaustion_retires_only_the_unbound_claim(setup, monkeypatch):
    from tests.test_story_claims import MemoryClaims
    from tools import story_claims

    runner, _ = setup
    backend = MemoryClaims()
    claims = story_claims.StoryClaims(backend)
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setattr(story_claims, "enabled", lambda slot: True)
    monkeypatch.setattr(story_claims, "store", lambda token: claims)
    original = reports(OLD, "daily_news")
    runner["collect_fresh_reports"].return_value = original
    runner["render_with_visual_recovery"].side_effect = FootageMetadataNoMatch(1, reason="no_compliant_white_cut")
    with pytest.raises(FootageMetadataNoMatch):
        job.main()
    assert [row["state"] for row in backend.document["claims"].values()] == ["rejected"]
    with pytest.raises(story_claims.ClaimBlocked):
        claims.reserve(DAY, "news", original, START)
    assert claims.reserve(DAY, "hot", reports(NEW, "daily_news"), START)
    runner["defer"].assert_not_called()


def test_provider_outage_never_drops_a_story(setup):
    from tools.openrouter_client import FootageReviewUnavailable
    runner, _ = setup
    runner["collect_fresh_reports"].return_value = reports(OLD, "daily_news")
    runner["render_with_visual_recovery"].side_effect = FootageReviewUnavailable("stock timeout")
    with pytest.raises(FootageReviewUnavailable) as error:
        job.main()
    record = retries.record_unavailable(DAY, "news", "test", START, error.value)
    assert "unfilmable_story" not in record
    assert record["reason"] == "footage_review_provider_unavailable"
    runner["defer"].assert_not_called()


def test_opening_mechanism_in_verified_passage_without_word_video(tmp_path):
    from tools.white_opening_preflight import prepare_white_opening, OpeningVisualUnfilmable
    speech = "The regulator announced a fine against TikTok."
    quote = "The decision requires TikTok to change features such as infinite scrolling."
    script = {"title": speech, "narration": speech, "date": DAY,
              "scenes": [{"narration": speech, "visual_query": "regulator announcing fine",
                          "evidence": [{"source_id": "a", "quote": quote}]}],
              "sources": [{"id": "a", "text": quote}]}
    result = prepare_white_opening(script, tmp_path, slot="hot")
    assert result["scenes"][0]["visual_query"] == "smartphone scrolling short videos"
    assert result["scenes"][0]["narration"] == speech
    with pytest.raises(OpeningVisualUnfilmable):
        prepare_white_opening({**script, "sources": []}, tmp_path, slot="hot")


@pytest.mark.parametrize("edition", ["tech_files", "daily_news", "after_close"])
def test_motion_graphics_only_for_supported_body_beats(edition):
    from tools.tech_meme_graphic import checked_graphic, graphic_record
    script = {"presentation": "white_story_v1", "date": DAY, "edition": edition,
              "sources": reports(NEW, edition), "scene_timing": [{}, {"start": 5, "end": 12}],
              "scenes": [{}, {"narration": NEW, "evidence": [{"source_id": "s0", "quote": NEW}]}]}
    record = graphic_record(script, 1)
    assert checked_graphic(script, 1, record)
    for override in ({"presentation": None}, {"replay": True}, {"edition": "tech_backup"}):
        with pytest.raises(ValueError):
            checked_graphic({**script, **override}, 1, record)
    with pytest.raises(ValueError):
        checked_graphic(script, 0, record)
    script["scenes"][1]["evidence"][0]["quote"] = OLD
    with pytest.raises(ValueError, match="Unverified"):
        graphic_record(script, 1)


def test_recovery_keeps_tech_meme_on_unfinished_same_day_work(setup, monkeypatch):
    runner, _ = setup
    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("REEL_EDITION", "daily_news")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("REPLAY_SOURCE_RUN", "123")
    approved = {"date": DAY, "edition": "daily_news", "slot": "hot", "title": NEW,
                "narration": "A railway opens.", "sources": reports(NEW, "daily_news"),
                "scenes": [{"narration": "A railway opens.", "visual_query": "railway"}]}
    runner["resume_script"].return_value = approved
    assert job.main() == {"queued": True}
    runner["write_story"].assert_not_called()
    cut = runner["render_with_visual_recovery"].call_args.args[0]
    assert cut["presentation"] == "white_story_v1" and cut["delivery_queue_id"] == f"{DAY}-hot"
    assert cut["sources"] == approved["sources"]
