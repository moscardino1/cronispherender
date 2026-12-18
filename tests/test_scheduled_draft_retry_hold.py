"""Replay the delayed Dec 17 evening run without providers or publication."""
from datetime import datetime
from io import BytesIO
import json
import os
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from tests.test_forced_news_sources import runner
from tools import reel_checkpoint, review_retry_state
from tools import run_evening_briefing_job as job

DAY = "2026-12-17"
START = datetime.fromisoformat("2026-12-17T20:37:43-05:00")
HOLD = {"id": f"{DAY}-news", "reason": "footage_metadata_no_match",
        "footage_detail": "no_compatible_white_beat", "retry_exhausted": True,
        "not_before": "2026-12-19T17:53:34.743788-05:00"}


@pytest.fixture
def scheduled(runner, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("REEL_EDITION", "after_close")
    monkeypatch.setenv("REEL_SLOT", "news")
    monkeypatch.setenv("SCHEDULED_WHITE_STORY", "1")
    job.datetime.now.return_value = START
    state = Mock(read_path=Mock(return_value=(HOLD, "hold-sha")))
    monkeypatch.setattr(review_retry_state, "_store", lambda _token: state)
    # Fail any unexpected real HTTP request, even if it bypasses runner mocks.
    def forbidden(*args, **kwargs):
        pytest.fail("Replay attempted network, provider, stock or render work")
    monkeypatch.setattr("requests.sessions.Session.request", forbidden)
    monkeypatch.setattr("tools.openrouter_client.generate_json", forbidden)
    monkeypatch.setattr("tools.openrouter_client.review_json", forbidden)
    monkeypatch.setattr("tools.youtube_daily._search_stock_video_candidates", forbidden)
    monkeypatch.setattr(job, "collect_reports", forbidden)
    for boundary in ("write_story", "collect_fresh_reports", "render_with_visual_recovery"):
        runner[boundary].side_effect = forbidden
    return runner, state


def assert_held(result, state):
    assert result == {"date": DAY, "skipped": True, "reason": "review_retry_wait",
                      "not_before": HOLD["not_before"]}
    state.read_path.assert_called_once_with(f"/contents/review-retry/{DAY}-news.json")
    state.write_path.assert_not_called()


@pytest.mark.parametrize("archive", [False, True], ids=["unfinished-fixture", "exact-837-checkpoint"])
def test_scheduled_unfinished_draft_skips_without_stock_or_providers(scheduled, archive):
    runner, state = scheduled

    def restore(kind, day, folder, *, publish_intent):
        assert (kind, day, publish_intent) == ("news", DAY, True)
        if archive:
            path = os.getenv("CRONISPHERE_NEWS_ARCHIVE")
            if not path:
                pytest.skip("CRONISPHERE_NEWS_ARCHIVE is needed for the exact replay")
            with ZipFile(path) as zipped:
                payload = zipped.read("checkpoint.zip")
            with ZipFile(BytesIO(payload)) as checkpoint:
                key = json.loads(checkpoint.read("checkpoint.json"))["key"]
            reel_checkpoint.unpack(payload, folder, key, publish_intent=True, producer=50177175259)
        else:
            (folder / "script.json").write_text(json.dumps({"date": day, "sources": []}))
        assert (folder / "script.json").exists()
        assert not (folder / "evening-briefing.mp4").exists()
        return True

    runner["restore"].side_effect = restore
    assert_held(job.main(), state)
    runner["restore"].assert_called_once()
    for boundary in ("resume_script", "wait_for_deployment", "validate_artifact", "defer", "upload_artifact"):
        runner[boundary].assert_not_called()


@pytest.mark.parametrize("valid", [True, False], ids=["approved", "invalid-export"])
def test_scheduled_finished_export_must_validate_before_bypassing_hold(scheduled, valid):
    runner, state = scheduled
    script = {"date": DAY, "edition": "after_close", "presentation": "white_story_v1",
              "delivery_queue_id": f"{DAY}-news", "sources": []}

    def restore(kind, day, folder, *, publish_intent):
        for name, _ in job.FILES.values():
            (folder / name).write_bytes(b"fixture")
        return True

    runner["restore"].side_effect = restore
    runner["resume_script"].return_value = script
    runner["validate_artifact"].return_value = {"script": script}
    if not valid:
        runner["validate_artifact"].side_effect = ValueError("Invalid checked export")
        assert_held(job.main(), state)
        runner["defer"].assert_not_called()
    else:
        assert job.main() == {"queued": True}
        runner["defer"].assert_called_once()
        assert runner["defer"].call_args.args == (Path("output/evening_briefing"), "news", DAY, "test")
        assert runner["defer"].call_args.kwargs["enqueue"]
        state.write_path.assert_not_called()
    runner["validate_artifact"].assert_called()
    runner["upload_artifact"].assert_not_called()



def test_approved_queue_artifact_can_reach_normal_delivery(scheduled, monkeypatch):
    runner, state = scheduled
    from tools import delivery_queue

    key = f"{DAY}-news"
    script = {"date": DAY, "edition": "after_close", "presentation": "white_story_v1",
              "delivery_queue_id": key, "sources": []}
    queue = {"id": key, "slot": "news", "date": DAY, "script": script, "source_run_id": "123"}
    def restore(kind, day, folder, run_id, *, publish_intent):
        assert (kind, day, run_id, publish_intent) == ("news", DAY, "123", True)
        for name, _ in job.FILES.values():
            (folder / name).write_bytes(b"fixture")
        return True

    runner["request"].return_value = queue
    runner["restore_run"].side_effect = restore
    runner["resume_script"].return_value = script
    runner["validate_artifact"].return_value = {"script": script}
    runner["defer"].return_value = None
    runner["upload_artifact"].return_value = {"published": True, "instagram_reel_media_id": "fixture-receipt"}
    monkeypatch.setattr(job, "restore_queue_script", Mock())
    monkeypatch.setattr(delivery_queue, "retain_validated_export", Mock())

    assert job.main()["published"] is True
    assert runner["upload_artifact"].call_args.args[2]["queue_id"] == key
    runner["validate_artifact"].assert_called()
    state.read_path.assert_not_called()
    state.write_path.assert_not_called()


def test_due_hold_no_longer_blocks_scheduled_work(monkeypatch):
    state = Mock(read_path=Mock(return_value=(HOLD, "hold-sha")))
    monkeypatch.setattr(review_retry_state, "_store", lambda _token: state)
    now = datetime.fromisoformat(HOLD["not_before"])
    assert review_retry_state.draft_retry(DAY, "news", "test", now) == (None, None)
    state.write_path.assert_not_called()
