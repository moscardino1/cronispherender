from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from tests.test_forced_news_sources import DAY, NOW, URLS, runner, save_preview
from tests.test_reel_queue_drain import CONFIG, State, drain, episode
from tools import delivery_queue as queue, reel_pacing as pacing
from tools import run_evening_briefing_job as job

LOCAL_NOW = NOW.astimezone(queue.TZ)
KEY = f"{DAY}-news"
OLD_SCRIPT = {"title": "Automatic News", "narration": "Automatic narration.", "sources": [{"url": URLS[1]}]}
NEW_SCRIPT = {"title": "Forced News", "narration": "Reviewed narration.", "sources": [{"url": URLS[0], "forced": True}]}


def automatic():
    return {**episode(DAY, "news"), "script": OLD_SCRIPT, "source_run_id": "123"}


@pytest.mark.parametrize("updates,message", [
    ({"state": "published"}, "Today's News is already published or expired; cannot replace"),
    ({"state": "expired"}, "Today's News is already published or expired; cannot replace"),
    ({"state": "publishing"}, "Today's News is already published or expired; cannot replace"),
    ({"slot": "origins"}, "Queue record is not today's News"),
    ({"date": "2026-12-01"}, "Queue record is not today's News"),
    ({"dispatches": [LOCAL_NOW.isoformat()]}, "Today's News was already handed to delivery; cannot replace"),
    ({"lease_until": (LOCAL_NOW + timedelta(minutes=1)).isoformat()}, "Today's News delivery is leased; cannot replace"),
    ({"script": NEW_SCRIPT}, "Today's queued News was already forced; cannot replace"),
])
def test_replacement_refuses_unsafe_or_nonautomatic_queue_records(updates, message):
    record = {**automatic(), **updates}
    with pytest.raises(ValueError) as exc:
        queue.replaceable_queued_news(record, DAY, None, LOCAL_NOW)
    assert str(exc.value) == message
    with pytest.raises(ValueError, match=message):
        job.forced_news_preflight(DAY, None, record, replace=True, now=LOCAL_NOW)


def test_preflight_accepts_empty_or_idle_automatic_queue_only():
    for record in (None, automatic(), {**automatic(), "lease_until": (LOCAL_NOW - timedelta(minutes=1)).isoformat()}):
        assert queue.replaceable_queued_news(record, DAY, None, LOCAL_NOW) is None
        job.forced_news_preflight(DAY, None, record, replace=True, now=LOCAL_NOW)
    with pytest.raises(ValueError, match="would collide"):
        job.forced_news_preflight(DAY, None, automatic())
    with pytest.raises(ValueError, match="would collide"):
        job.forced_news_preflight(DAY, {"state": "publishing"}, None, replace=True)
    with pytest.raises(ValueError, match="has a ledger entry"):
        queue.replaceable_queued_news(None, DAY, {}, LOCAL_NOW)
    with pytest.raises(ValueError, match="record is stale"):
        queue.replaceable_queued_news(automatic(), DAY, None, LOCAL_NOW + timedelta(days=2))


@pytest.fixture
def queue_files(tmp_path, monkeypatch):
    (tmp_path / "script.json").write_text(json.dumps(NEW_SCRIPT))
    (tmp_path / "video_quality.json").write_text('{"render_run_id":"456"}')
    store = Mock(read=Mock(return_value=(automatic(), "old-sha")))
    monkeypatch.setattr(queue, "DeliveryQueue", Mock(return_value=store))
    monkeypatch.setattr(pacing, "ready_at", Mock(return_value=None))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    return tmp_path, store


def test_replacement_writes_once_with_expected_sha_and_old_story_audit(queue_files, capsys):
    folder, store = queue_files
    override = {"at": LOCAL_NOW.isoformat(), "previous_key": "origins"}
    result = queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, replace=True, pacing_override=override)
    assert result["replaced"] is True and result["queue_id"] == KEY
    record, sha = store.write.call_args.args
    store.write.assert_called_once()
    assert sha == "old-sha"
    assert record["script"] == NEW_SCRIPT and record["source_run_id"] == "456"
    assert record["dispatches"] == [] and record["not_before"] == LOCAL_NOW.isoformat()
    assert record["pacing_override"] == override
    assert record["replaced"] == {"at": LOCAL_NOW.isoformat(), "reason": "forced_replace",
                                  "story_title": OLD_SCRIPT["title"], "narration": OLD_SCRIPT["narration"],
                                  "source_urls": [URLS[1]], "source_run_id": "123"}
    assert json.loads((folder / "delivery_queue.json").read_text()) == result
    assert "Replaced queued automatic News: Automatic News (run 123)" in (folder / "summary.md").read_text()
    assert f"DELIVERY_REPLACED {KEY} Automatic News (run 123)" in capsys.readouterr().out


@pytest.mark.parametrize("status", [409, 422])
def test_replacement_lost_cas_is_not_retried(queue_files, status):
    folder, store = queue_files
    store.write.side_effect = RuntimeError(f"History state HTTP {status}; publication is blocked")
    with pytest.raises(RuntimeError) as exc:
        queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, replace=True)
    assert str(exc.value) == "Today's News queue changed while replacing; nothing was replaced"
    store.write.assert_called_once()
    assert not (folder / "delivery_queue.json").exists()


def test_final_queue_read_rejects_new_dispatch_before_writing(queue_files):
    folder, store = queue_files
    store.read.return_value = ({**automatic(), "dispatches": [LOCAL_NOW.isoformat()]}, "new-sha")
    with pytest.raises(ValueError, match="already handed to delivery"):
        queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, replace=True)
    store.write.assert_not_called()


def test_missing_prior_record_creates_normal_enqueue_and_other_slots_are_refused(queue_files):
    folder, store = queue_files
    store.read.return_value = (None, None)
    with pytest.raises(ValueError, match="Only today's queued News"):
        queue.defer(folder, "origins", DAY, "token", now=LOCAL_NOW, replace=True)
    store.read.assert_not_called()
    result = queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, replace=True)
    assert result["queued"] and "replaced" not in result
    record, = store.write.call_args.args
    assert "replaced" not in record and "pacing_override" not in record and record["script"] == NEW_SCRIPT


def test_nonreplacement_preserves_existing_story_and_rejects_override_race(queue_files):
    folder, store = queue_files
    with pytest.raises(ValueError, match="queued before the forced story"):
        queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, enqueue=True, pacing_override={"at": LOCAL_NOW.isoformat()})
    store.write.assert_not_called()
    result = queue.defer(folder, "news", DAY, "token", now=LOCAL_NOW, enqueue=True)
    record, sha = store.write.call_args.args
    assert sha == "old-sha"
    assert record == {**automatic(), "not_before": LOCAL_NOW.isoformat(), "reason": "ready_for_delivery"}
    assert result["queued"] and "replaced" not in result


class Clock:
    def __init__(self, record):
        self.record = record
        self.sha = "previous-sha"
        self.writes = []
        self.losses = 0

    def read(self):
        return self.record, self.sha

    def write(self, record, sha):
        self.writes.append((record, sha))
        if self.losses:
            self.losses -= 1
            return False
        assert sha == self.sha
        self.record = record
        self.sha = f"sha-{len(self.writes)}"
        return True


def published_clock():
    return {"key": f"{DAY}-origins", "state": "published",
            "not_before": (LOCAL_NOW + timedelta(hours=2)).isoformat()}


def test_forced_clock_skips_only_own_gap_then_confirmation_restores_configured_gap(monkeypatch):
    previous = published_clock()
    clock = Clock(previous)
    monkeypatch.setattr(pacing, "PublicationClock", Mock(return_value=clock))
    result = pacing.reserve_forced("token", KEY, now=LOCAL_NOW)
    assert result["previous"] == previous
    assert pacing.ready_at("token", now=LOCAL_NOW, key=KEY, reserve=True) is None
    assert pacing.ready_at("token", now=LOCAL_NOW, key=previous["key"], reserve=True) == LOCAL_NOW + pacing.gap() + timedelta(minutes=20)
    assert pacing.reserve_forced("token", KEY, now=LOCAL_NOW)["reservation"] == clock.record
    assert len(clock.writes) == 1
    pacing.confirm("token", KEY, "instagram-id", now=LOCAL_NOW)
    assert clock.record["state"] == "published" and clock.record["not_before"] == (LOCAL_NOW + pacing.gap()).isoformat()


def test_forced_clock_refuses_active_reservation_and_limits_conflict_retries(monkeypatch):
    clock = Clock({**published_clock(), "state": "reserved", "reserved_at": (LOCAL_NOW - timedelta(minutes=29)).isoformat()})
    monkeypatch.setattr(pacing, "PublicationClock", Mock(return_value=clock))
    with pytest.raises(RuntimeError, match="Another episode is publishing"):
        pacing.reserve_forced("token", KEY, now=LOCAL_NOW)
    assert not clock.writes
    clock.record["reserved_at"] = (LOCAL_NOW - timedelta(minutes=31)).isoformat()
    clock.losses = 2
    with pytest.raises(RuntimeError, match="Publication clock changed repeatedly; forced delivery waits"):
        pacing.reserve_forced("token", KEY, now=LOCAL_NOW)
    assert len(clock.writes) == 2
    clock.losses = 1
    assert pacing.reserve_forced("token", KEY, now=LOCAL_NOW)["reservation"] == clock.record
    assert len(clock.writes) == 4


def configure_dispatch(monkeypatch, *, publish=False, replace=True):
    monkeypatch.setenv("NEWS_SOURCE_URLS", "\n".join(URLS[:2]))
    monkeypatch.setenv("NEWS_REPLACE_QUEUED", str(replace).lower())
    if publish:
        monkeypatch.setenv("PUBLISH_EVENING", "true")
        monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
        save_preview(Path("output/evening_briefing"), URLS[:2])


def test_replace_without_urls_exits_before_any_collaborator(runner, monkeypatch):
    monkeypatch.setenv("NEWS_REPLACE_QUEUED", "true")
    with pytest.raises(ValueError, match="replace_queued_news requires source_urls"):
        job.main()
    for collaborator in runner.values():
        collaborator.assert_not_called()


def test_preview_checks_replaceability_without_writing_or_reserving(runner, monkeypatch):
    configure_dispatch(monkeypatch)
    store = runner["queue"].return_value
    store.read.return_value = (automatic(), "sha")
    assert job.main() == {"published": False}
    runner["collect_explicit_reports"].assert_called_once()
    store.write.assert_not_called()
    runner["defer"].assert_not_called()
    runner["reserve_forced"].assert_not_called()
    store.read.return_value = ({**automatic(), "dispatches": [LOCAL_NOW.isoformat()]}, "sha")
    runner["collect_explicit_reports"].reset_mock()
    with pytest.raises(ValueError, match="already handed to delivery"):
        job.main()
    runner["collect_explicit_reports"].assert_not_called()
    store.write.assert_not_called()


@pytest.mark.parametrize("hour,minute,override", [(8, 59, False), (11, 0, True), (21, 0, False)])
def test_only_in_window_approved_dispatch_calls_reservation(runner, monkeypatch, hour, minute, override):
    configure_dispatch(monkeypatch, publish=True)
    runner["queue"].return_value.read.return_value = (automatic(), "sha")
    now = LOCAL_NOW.replace(hour=hour, minute=minute)
    job.datetime.now.return_value = now
    runner["reserve_forced"].return_value = {"previous": published_clock(), "reservation": {"key": KEY}}

    def verify_reservation(*args, **kwargs):
        if override:
            runner["reserve_forced"].assert_called_once_with("test", KEY, now=now)
        return {"queued": True}

    runner["defer"].side_effect = verify_reservation
    assert job.main() == {"queued": True}
    kwargs = runner["defer"].call_args.kwargs
    assert kwargs["replace"] is True
    assert ("pacing_override" in kwargs) is override
    if override:
        assert kwargs["pacing_override"]["previous_key"] == published_clock()["key"]
    else:
        runner["reserve_forced"].assert_not_called()


@pytest.mark.parametrize("new_owner", [False, True])
def test_failed_queue_commit_restores_clock_only_if_reservation_is_still_owned(runner, monkeypatch, new_owner):
    configure_dispatch(monkeypatch, publish=True)
    original = published_clock()
    reservation = {**original, "key": KEY, "state": "reserved"}
    result = {"previous": original, "reservation": reservation}
    runner["reserve_forced"].return_value = result
    clock = Clock(reservation if not new_owner else {**reservation, "key": "new-owner"})
    monkeypatch.setattr(pacing, "PublicationClock", Mock(return_value=clock))
    runner["defer"].side_effect = ValueError("Queue write lost")
    with pytest.raises(ValueError, match="Queue write lost"):
        job.main()
    assert clock.writes == ([] if new_owner else [(original, "previous-sha")])


def test_restoring_an_initially_absent_clock_uses_reservation_sha(monkeypatch):
    reservation = {"key": KEY, "state": "reserved"}
    clock = Mock(branch="cronisphere-history-state", read=Mock(return_value=(reservation, "new-sha")))
    clock._request.return_value.status_code = 200
    monkeypatch.setattr(pacing, "PublicationClock", Mock(return_value=clock))
    job.restore_forced_pacing("token", {"previous": None, "reservation": reservation})
    assert clock._request.call_args.args == ("DELETE", pacing.PATH)
    assert clock._request.call_args.kwargs["json"]["sha"] == "new-sha"
    clock.write.assert_not_called()


def test_nonforced_publish_keeps_existing_defer_arguments(runner, monkeypatch):
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    assert job.main() == {"queued": True}
    assert runner["defer"].call_args.kwargs.keys() == {"enqueue", "gated_at"}
    runner["reserve_forced"].assert_not_called()


@pytest.mark.parametrize("mode,expected", [
    ("eligible", "queued_episode_dispatched"), ("unmarked", "queued_spacing_wait"),
    ("other_owner", "queued_spacing_wait"), ("published_clock", "queued_spacing_wait"),
    ("outside", "outside_publishing_window"), ("lease", "queued_waiting"), ("active_run", "already_running"),
    ("review_hold", "review_retry_wait"), ("deterministic_hold", "deterministic_failure_hold"),
    ("budget", "queued_daily_budget_retained"), ("future", "queued_not_due"),
])
def test_watchdog_bypasses_spacing_only_for_due_override_owner(monkeypatch, mode, expected):
    now = LOCAL_NOW.replace(hour=21) if mode == "outside" else LOCAL_NOW
    due = now + timedelta(hours=2)
    record = episode(DAY, "news")
    if mode != "unmarked":
        record["pacing_override"] = {"at": now.isoformat()}
    if mode == "lease":
        record["lease_until"] = due.isoformat()
    if mode == "future":
        record["not_before"] = due.isoformat()
    if mode == "budget":
        record["dispatches"] = [now.isoformat()] * CONFIG["max_attempts_per_slot_per_day"]
    state = State([record])
    state.records["/contents/reel-pacing/current.json"] = {
        "state": "published" if mode == "published_clock" else "reserved",
        "key": f"{DAY}-origins" if mode == "other_owner" else KEY, "not_before": due.isoformat(),
    }
    if mode == "review_hold":
        state.records[f"/contents/review-retry/{KEY}.json"] = {"not_before": due.isoformat()}
    if mode == "active_run":
        real_request = state.request
        monkeypatch.setattr(state, "request", lambda path, **kwargs: (
            {"workflow_runs": [{"status": "in_progress", "head_branch": "main"}]} if path.endswith("/runs")
            else real_request(path, **kwargs)))
    monkeypatch.setattr(drain, "recover", Mock(return_value=[]))
    monkeypatch.setattr(drain, "deterministic_hold", Mock(return_value=mode == "deterministic_hold"))
    statuses = drain.recover_due(state, now, CONFIG)
    assert statuses[0]["status"] == expected
    assert bool(state.sent) is (mode == "eligible")
    if expected == "queued_spacing_wait":
        assert state.records[f"/contents/reel-delivery-queue/{KEY}.json"]["not_before"] == due.isoformat()


def test_workflow_exposes_default_off_replacement_without_rescheduling():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / ".github/workflows/daily-youtube-summary.yml").read_text(), Loader=yaml.BaseLoader)
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["replace_queued_news"]["type"] == "boolean" and inputs["replace_queued_news"]["default"] == "false"
    assert {"source_urls", "reuse_run_id", "single_source"} <= inputs.keys()
    assert workflow["on"]["schedule"] == [{"cron": "30 17 * * *", "timezone": "America/Toronto"}]
    job = workflow["jobs"]["evening-reel"]
    assert job["concurrency"] == {"group": "cronisphere-news-reel", "cancel-in-progress": "false"}
    step = next(step for step in job["steps"] if step.get("name") == "Source, write, render and publish")
    assert step["env"]["NEWS_REPLACE_QUEUED"] == "${{ inputs.replace_queued_news }}"
