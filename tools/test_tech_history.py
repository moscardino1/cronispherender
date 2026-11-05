import json
from copy import deepcopy
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from tools import tech_history as history
from tools.tech_history_state import HistoryLedger


def test_catalog_extends_original_dates_with_distinct_source_reviewed_stories():
    catalog = history.load_catalog()
    assert len(catalog["episodes"]) == 25
    assert len({e["id"] for e in catalog["episodes"]}) == 25
    first, remaining = history.select_episode(date(2026, 9, 28), catalog)
    assert first["id"] == "coffee-webcam" and remaining == 26
    assert history.select_episode(date(2026, 10, 12), catalog)[0]["id"] == "email-at-sign"
    assert history.select_episode(date(2026, 10, 17), catalog)[1] == 7
    assert history.select_episode(date(2026, 10, 18), catalog)[0]["id"] == "wifi-radio-echoes"
    assert history.select_episode(date(2026, 10, 24), catalog)[1] == 0
    with pytest.raises(RuntimeError, match="exhausted"):
        history.select_episode(date(2026, 10, 25), catalog)
    with pytest.raises(ValueError, match="not launched"):
        history.select_episode(date(2026, 9, 27), catalog)


def test_saturday_scandals_preserve_every_origin_without_repeats():
    catalog = history.load_catalog()
    start = date.fromisoformat(catalog["launch_date"])
    selected = [history.select_episode(start + timedelta(days=i), catalog)[0] for i in range(27)]
    assert len({e["id"] for e in selected}) == 27
    assert [e["id"] for e in selected if history.series_name(e) == "Tech Origins"] == [e["id"] for e in catalog["episodes"]]
    assert selected[:12] == catalog["episodes"][:12]
    assert selected[12]["id"] == "theranos-hidden-machines"
    assert selected[19]["id"] == "volkswagen-test-mode"
    # If the reviewed special queue ends, available Origins fill later Saturdays.
    catalog["episodes"].extend(deepcopy(catalog["episodes"][:8]))
    assert history.series_name(history.select_episode(date(2026, 10, 24), catalog)[0]) == "Tech Origins"


def test_scandals_caption_and_marker_identify_the_correct_series():
    episode, _ = history.select_episode(date(2026, 10, 10), history.load_catalog())
    caption = history.build_caption(episode, "2026-10-10")
    assert "[Tech Scandals: 2026-10-10 / theranos-hidden-machines]" in caption
    assert "Tech Origins" not in caption
    assert all(s["narration"] in " ".join(caption.split()) for s in episode["scenes"])


@pytest.mark.parametrize("start", ["2026-10-11", "2026-11-07"])
def test_weekly_schedule_rejects_wrong_weekday_or_unfilled_gap(tmp_path, start):
    catalog = history.load_catalog()
    catalog["weekly_series"]["start_date"] = start
    target = tmp_path / "catalog.json"
    target.write_text(json.dumps(catalog))
    with pytest.raises(ValueError):
        history.load_catalog(target)


@pytest.mark.parametrize("mutation", ["duplicate", "filler", "source", "ending", "long_hook"])
def test_catalog_quality_gates(tmp_path, mutation):
    catalog = deepcopy(history.load_catalog())
    episode = catalog["episodes"][0]
    if mutation == "duplicate":
        catalog["episodes"].append(episode)
    elif mutation == "filler":
        episode["scenes"][2]["narration"] += " Welcome back."
    elif mutation == "source":
        episode["source"]["url"] = "no source"
    elif mutation == "ending":
        episode["scenes"][2]["narration"] = episode["scenes"][2]["narration"].rstrip(".?!")
    else:
        episode["scenes"][0]["narration"] = "Long " * 15 + episode["scenes"][0]["narration"]
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog))
    with pytest.raises(ValueError):
        history.load_catalog(path)


def test_history_caption_is_clean_and_preserves_duplicate_marker():
    episode = history.load_catalog()["episodes"][0]
    caption = history.build_caption(episode, "2026-09-28")
    assert episode["source"]["url"] not in caption
    assert history.marker_for("2026-09-28", episode) in caption
    assert "Historical source" not in caption and "https://" not in caption
    assert episode["question"] in caption
    for scene in episode["scenes"]:
        assert scene["narration"] in " ".join(caption.split())
    with pytest.raises(ValueError, match="caption"):
        history.build_caption({**episode, "question": "x" * 2200 + "?"}, "2026-09-28")


def test_every_complete_story_fits_instagram_caption_limit():
    catalog = history.load_catalog()
    for index, episode in enumerate(history.all_episodes(catalog)):
        day = date.fromisoformat(catalog["launch_date"]) + timedelta(days=index)
        caption = history.build_caption(episode, day.isoformat())
        assert len(caption) <= 2200
        assert all(scene["narration"] in " ".join(caption.split()) for scene in episode["scenes"])


@pytest.fixture
def today(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 28, 15, 30, tzinfo=history.TZ)
    monkeypatch.setattr(history, "datetime", Clock)
    monkeypatch.setattr("tools.publishing_window.in_window", lambda *a, **k: True)
    # delivery_queue imports the function directly; patch its bound reference
    # too so these publication tests do not depend on the real time of day.
    monkeypatch.setattr("tools.delivery_queue.in_window", lambda *a, **k: True)
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "fake-token")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "fake-id")
    return "2026-09-28"


def fake_render(tmp_path):
    return {"video": str(tmp_path / "reel.mp4"), "cover": str(tmp_path / "cover.jpg"),
            "caption": "Test", "quality": {"sha256": "digest", "passed": True}}


def test_preview_never_constructs_remote_ledger_or_publishes(tmp_path):
    with patch("tools.tech_history_state.HistoryLedger") as ledger, \
         patch.object(history, "render_episode", return_value=fake_render(tmp_path)), \
         patch("tools.instagram_graph.publish_reel") as publish:
        result = history.run_tech_history("2026-09-28", output_dir=tmp_path)
    assert result["published"] is False
    ledger.assert_not_called()
    publish.assert_not_called()


@pytest.mark.parametrize("persistent", [False, True])
def test_long_origin_is_rewritten_once_before_any_footage_work(tmp_path, persistent):
    episode = history.load_catalog()["episodes"][0]
    result = fake_render(tmp_path)
    effects = [history.NarrationDurationError(75), history.NarrationDurationError(74) if persistent else result]
    with patch("tools.tech_video_editor.prepare_episode", return_value=(episode, {})) as prepare, \
         patch.object(history, "_render_episode", side_effect=effects) as render:
        if persistent:
            with pytest.raises(history.NarrationDurationError):
                history.render_episode(episode, "2026-09-28", tmp_path)
        else:
            assert history.render_episode(episode, "2026-09-28", tmp_path) == result
    assert render.call_count == prepare.call_count == 2
    correction = prepare.call_args.kwargs["correction"]
    assert "75.00s" in correction and "51s at normal speech speed" in correction


def test_old_or_future_date_cannot_publish(today):
    for day in ["2026-09-27", "2026-09-29"]:
        with pytest.raises(ValueError, match="today"):
            history.run_tech_history(day, publish=True)


def test_intent_must_be_durable_before_instagram_call(today, tmp_path):
    events = []
    ledger = Mock(read=Mock(return_value=(None, None)))
    ledger.write.side_effect = lambda record, sha=None: events.append(record["state"]) or "sha"
    def publish(*args, **kwargs):
        events.append("instagram")
        return {"instagram_reel_media_id": "42", "reel_posted": True}
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch.object(history, "render_episode", return_value=fake_render(tmp_path)), \
         patch("tools.instagram_graph.publish_reel", side_effect=publish), \
         patch("tools.instagram_graph.publish_video_story", return_value={"video_story_posted": True,
                                                                       "instagram_video_story_media_id": "43"}) as story:
        result = history.run_tech_history(today, publish=True, output_dir=tmp_path)
    assert result["published"] and result["video_story_posted"]
    assert events == ["publishing", "instagram", "published", "published", "published"]
    assert ledger.write.call_args.args[0]["story_state"] == "published"
    story.assert_called_once_with(str(tmp_path / "reel.mp4"), str(tmp_path))


def test_failed_intent_or_failed_render_never_posts(today, tmp_path):
    ledger = Mock(read=Mock(return_value=(None, None)), write=Mock(side_effect=RuntimeError("state conflict")))
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch.object(history, "render_episode", return_value=fake_render(tmp_path)) as render, \
         patch("tools.instagram_graph.publish_reel") as publish:
        with pytest.raises(RuntimeError, match="state conflict"):
            history.run_tech_history(today, publish=True, output_dir=tmp_path)
        render.side_effect = RuntimeError("no licensed photos")
        with pytest.raises(RuntimeError, match="licensed photos"):
            history.run_tech_history(today, publish=True, output_dir=tmp_path)
    publish.assert_not_called()


@pytest.mark.parametrize("failure", ["story_intent", "story_publish", "story_record"])
def test_story_failure_never_republishes_reel(today, tmp_path, failure):
    writes = []
    record = None
    def write(value, sha=None):
        nonlocal record
        writes.append(value)
        if failure == "story_intent" and value.get("story_state") == "publishing":
            raise RuntimeError("State conflict")
        if failure == "story_record" and value.get("story_state") == "published":
            raise RuntimeError("State conflict")
        record = value
        return "sha"
    ledger = Mock(read=Mock(return_value=(None, None)), write=Mock(side_effect=write))
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch.object(history, "render_episode", return_value=fake_render(tmp_path)) as render, \
         patch("tools.instagram_graph.publish_reel", return_value={"instagram_reel_media_id": "42"}) as reel, \
         patch("tools.instagram_graph.publish_video_story", return_value={"instagram_video_story_media_id": "43"}) as story:
        if failure == "story_publish":
            story.side_effect = RuntimeError("Lost response")
        result = history.run_tech_history(today, publish=True, output_dir=tmp_path)
        assert result["published"] and result["story_state"] == "unconfirmed"
        assert "Story" in result["warning"]
        ledger.read.return_value = (record, "sha")
        assert history.run_tech_history(today, publish=True, output_dir=tmp_path)["skipped"]
    reel.assert_called_once()
    render.assert_called_once()
    assert story.call_count == (0 if failure == "story_intent" else 1)


def test_published_day_is_skipped_without_rendering(today):
    ledger = Mock(read=Mock(return_value=({"date": today, "state": "published", "instagram_reel_media_id": "42"}, "sha")))
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch.object(history, "render_episode") as render:
        assert history.run_tech_history(today, publish=True)["skipped"]
    render.assert_not_called()


def test_uncertain_attempt_does_not_retry_or_render(today):
    ledger = Mock(read=Mock(return_value=({"date": today, "state": "publishing", "marker": "marker"}, "sha")))
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch("tools.tech_history_state.find_published", return_value=None), \
         patch.object(history, "render_episode") as render:
        with pytest.raises(RuntimeError, match="uncertain"):
            history.run_tech_history(today, publish=True)
    render.assert_not_called()
    ledger.write.assert_not_called()


def test_uncertain_attempt_reconciles_existing_media(today):
    ledger = Mock(read=Mock(return_value=({"date": today, "state": "publishing", "marker": "marker"}, "sha")))
    with patch("tools.tech_history_state.HistoryLedger", return_value=ledger), \
         patch("tools.tech_history_state.find_published", return_value="42"), \
         patch("tools.instagram_graph.publish_reel") as publish:
        result = history.run_tech_history(today, publish=True)
    assert result["instagram_reel_media_id"] == "42" and result["skipped"]
    assert ledger.write.call_args.args[0]["state"] == "published"
    publish.assert_not_called()


def test_remote_ledger_never_writes_deployed_branch(monkeypatch):
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "test/repo")
    monkeypatch.setenv("TECH_HISTORY_STATE_BRANCH", "main")
    with pytest.raises(RuntimeError, match="separate"):
        HistoryLedger("fake")


def test_ledger_atomic_create_has_no_sha_and_never_retries_conflict(monkeypatch):
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "test/repo")
    monkeypatch.setenv("TECH_HISTORY_STATE_BRANCH", "history-state")
    ledger = HistoryLedger("fake")
    with patch.object(ledger, "_ensure_branch"), \
         patch("tools.tech_history_state.requests.request", return_value=Mock(status_code=409)) as call:
        with pytest.raises(RuntimeError, match="409"):
            ledger.write({"date": "2026-09-28", "state": "publishing"})
    assert call.call_count == 1
    assert "sha" not in call.call_args.kwargs["json"]
    assert call.call_args.kwargs["json"]["branch"] == "history-state"


def test_timed_captions_use_post_style_without_losing_words(tmp_path):
    from tools.video_briefing import write_captions
    text = "Unusually complicated engineering descriptions still deserve readable complete captions"
    words = [{"text": w, "start": i, "end": i + .8} for i, w in enumerate(text.split())]
    target = tmp_path / "captions.ass"
    write_captions(words, target, post_style=True)
    result = target.read_text()
    assert "Roboto,58,&H00000000" in result
    lines = [line.split(",", 9)[-1] for line in result.splitlines() if line.startswith("Dialogue:")]
    assert " ".join(lines) == text
    assert all(len(line) <= 34 for line in lines)


def test_reviewed_visual_plans_override_generic_news_matching():
    from tools.youtube_daily import DailyStory
    from tools.reel_visuals import subject_queries
    story = DailyStory("tech_history", "The markets for Bluetooth", "", [], "", visual_queries=[("headphones", ["headphones"])])
    assert subject_queries(story) == [("headphones", ("headphones",))]


def test_unsuitable_cached_clip_is_rejected_again_not_grandfathered(tmp_path):
    from tools.youtube_daily import DailyStory, _download_daily_stock_clip
    story = DailyStory("tech_history", "A webcam", "", [], "2026-09-28",
                       visual_queries=[("webcam", ("webcam",))])
    (tmp_path / "clip_00.mp4").write_bytes(b"x" * 100001)
    (tmp_path / "clip_00.json").write_text(json.dumps({
        "stock_provider": "Wikimedia Commons", "stock_remote_id": "123",
        "stock_title": "Interview with a nude webcam model", "stock_query": "webcam",
        "stock_license_url": "https://creativecommons.org/licenses/by/3.0/"}))
    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=[]), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()):
        with pytest.raises(RuntimeError, match="Could not download"):
            _download_daily_stock_clip(story, {}, tmp_path, 0, 12, set())


def test_history_routes_require_auth_and_default_to_preview(monkeypatch, tmp_path):
    import app
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    monkeypatch.setattr(app, "STATUS_DIR", tmp_path)
    client = app.app.test_client()
    assert client.post("/api/tech-history").status_code == 404
    assert client.get("/api/tech-history-status").status_code == 404
    with patch.object(app.threading, "Thread") as thread:
        response = client.post("/api/tech-history", json={"date": "2026-09-28"}, headers={"X-Scheduled-Post-Secret": "test-secret"})
        try:
            assert response.status_code == 202
            assert thread.call_args.kwargs["args"][1] is False
            assert app.youtube_daily_lock.locked()
            busy = client.post("/api/tech-history", json={"date": "2026-09-28"}, headers={"X-Scheduled-Post-Secret": "test-secret"})
            assert busy.status_code == 409
        finally:
            app.youtube_daily_lock.release()


def test_history_worker_releases_render_lock_on_failure(monkeypatch, tmp_path):
    import app
    monkeypatch.setattr(app, "STATUS_DIR", tmp_path)
    app.youtube_daily_lock.acquire()
    with patch.object(history, "run_tech_history", side_effect=RuntimeError("quality failed")):
        app._run_tech_history("2026-09-28", False)
    assert not app.youtube_daily_lock.locked()
    assert app.tech_history_status["state"] == "failed"


def test_schedule_is_additional_eastern_and_dst_aware():
    from pathlib import Path
    workflow = Path(".github/workflows/daily-tech-history.yml").read_text()
    assert 'cron: "30 15 * * *"' in workflow
    assert 'timezone: "America/Toronto"' in workflow
    assert "group: cronisphere-tech-origins" in workflow
    assert Path(".github/workflows/daily-youtube-summary.yml").exists()
    assert datetime(2026, 9, 28, 15, 30, tzinfo=history.TZ).utcoffset() == timedelta(hours=-4)
    assert datetime(2026, 11, 5, 15, 30, tzinfo=history.TZ).utcoffset() == timedelta(hours=-5)


@pytest.mark.parametrize("stamp,event,skip", [
    ("2026-10-15T00:41:00-04:00", "schedule", True),
    ("2026-10-15T15:29:59-04:00", "schedule", True),
    ("2026-11-05T00:41:00-05:00", "schedule", True),
    ("2026-10-15T15:30:00-04:00", "schedule", False),
    ("2026-10-15T20:15:00-04:00", "schedule", False),
    ("2026-10-15T00:41:00-04:00", "workflow_dispatch", False),
])
def test_delayed_origin_schedule_does_not_start_tomorrows_episode(stamp, event, skip, monkeypatch, capsys):
    from tools.run_tech_history_job import main
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.delenv("CRONISPHERE_PUBLIC_URL", raising=False)
    with patch("tools.run_tech_history_job.datetime") as clock, \
         patch("tools.tech_history_state.HistoryLedger") as ledger, \
         patch("tools.tech_history.render_episode") as render:
        clock.now.return_value = datetime.fromisoformat(stamp)
        if skip:
            main()
            assert "skipping before rendering" in capsys.readouterr().out
        else:
            with pytest.raises(KeyError, match="CRONISPHERE_PUBLIC_URL"):
                main()  # An on-time or manual job proceeds to configuration.
    ledger.assert_not_called()
    render.assert_not_called()


@pytest.mark.parametrize("offset,recovery,allowed", [(0,False,True),(-1,False,False),(-1,True,True),(1,True,False)])
def test_recovery_is_explicit_and_never_publishes_future(offset, recovery, allowed):
    from datetime import date, timedelta
    from tools.tech_history import publication_day_guard
    today = date(2026,10,6)
    if allowed:
        publication_day_guard(today + timedelta(days=offset), today, recovery)
    else:
        with pytest.raises(ValueError):
            publication_day_guard(today + timedelta(days=offset), today, recovery)
