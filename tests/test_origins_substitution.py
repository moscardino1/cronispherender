import base64
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from tools import origins_substitution as skips, reel_checkpoint, reel_run_result
from tools import run_tech_history_job as job, tech_history, tech_history_artifact
from tools.tech_video_review import VisualPlanRejected
from tools.wikipedia_origins import START, load_pool, seed_at, seed_for

DAY = "2026-12-02"
SKIPPED = "wikipedia-6097297"
CUTOFF = "2026-12-03T01:30:00+00:00"
CATALOG = {"launch_date": DAY, "episodes": []}


@pytest.fixture
def github(monkeypatch):
    records = {}
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "test/repo")
    monkeypatch.setenv("GITHUB_SHA", "test-sha")

    def request(method, path, **kw):
        if path.startswith("/git/ref/"):
            return Mock(status_code=200)
        if method == "PUT":
            assert path.startswith(skips.DIRECTORY + "/")
            assert path not in records and "sha" not in kw["json"]
            assert kw["json"]["branch"] == "cronisphere-history-state"
            records[path] = json.loads(base64.b64decode(kw["json"]["content"]))
            return Mock(status_code=201)
        if path == skips.DIRECTORY:
            files = [{"type": "file"} for name in records if name.startswith(path + "/")]
            return Mock(status_code=200 if files else 404, json=lambda: files)
        if path in records:
            return Mock(status_code=200, json=lambda: {
                "content": base64.b64encode(json.dumps(records[path]).encode()), "sha": "fixture"})
        return Mock(status_code=404)
    monkeypatch.setattr(skips.OriginsSubstitutions, "_request", Mock(side_effect=request))
    return records


def test_selection_and_unreadable_state(github, monkeypatch):
    day = date.fromisoformat(DAY)
    default = seed_for(day)
    assert tech_history.select_episode(day, CATALOG) == default
    replacement = skips.record(DAY, SKIPPED)
    assert tech_history.select_episode(day, CATALOG) == seed_at(replacement["replacement_index"])
    replacement = github[f"{skips.DIRECTORY}/{DAY}.json"]
    replacement["skipped_id"] = "wrong"
    assert tech_history.select_episode(day, CATALOG) == default
    replacement.update(skipped_id=SKIPPED, date="2026-12-01")
    assert tech_history.select_episode(day, CATALOG) == default
    monkeypatch.setattr(skips.OriginsSubstitutions, "_request", Mock(side_effect=RuntimeError))
    assert tech_history.select_episode(day, CATALOG) == default


def test_record_is_create_only_and_allocates_from_tail(github):
    record = skips.record(DAY, SKIPPED)
    assert record["replacement_index"] == len(load_pool()) - 1
    assert skips.record(DAY, SKIPPED) == record
    next_day = date.fromisoformat(DAY) + timedelta(days=1)
    next_record = skips.record(next_day.isoformat(), seed_for(next_day)[0]["id"])
    assert next_record["replacement_index"] == record["replacement_index"] - 1


def test_create_conflict_rereads_winning_record(github, monkeypatch):
    winning = skips.record(DAY, SKIPPED)
    path = f"{skips.DIRECTORY}/{DAY}.json"
    github.clear()

    def race(self, path, record, sha):
        github[path] = winning
        raise RuntimeError("History state HTTP 422; publication is blocked")
    monkeypatch.setattr(skips.OriginsSubstitutions, "write_path", race)
    assert skips.record(DAY, SKIPPED) == winning
    assert list(github) == [path]


@pytest.mark.parametrize("block", ["ledger", "queue", "margin", "limit", "catalog"])
def test_record_refuses_protected_or_out_of_budget_slots(github, block):
    day, identity = DAY, SKIPPED
    if block == "ledger":
        github[f"/contents/tech-history/{DAY}.json"] = {"state": "deferred"}
    elif block == "queue":
        github[f"/contents/reel-delivery-queue/{DAY}-origins.json"] = {"state": "queued"}
    elif block == "margin":
        target = START + timedelta(days=len(load_pool()) - 61)
        day, identity = target.isoformat(), seed_for(target)[0]["id"]
    elif block == "limit":
        github.update({f"{skips.DIRECTORY}/{i}.json": {} for i in range(20)})
    else:
        identity = "catalog-story"
    before = github.copy()
    assert skips.record(day, identity) is None
    assert github == before


@pytest.mark.parametrize("case", ["first", "second", "other_code", "other_scene", "other_error",
                                  "catalog", "queued", "preview", "replacement"])
def test_worker_drops_only_eligible_story(github, case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CRONISPHERE_PUBLIC_URL", "https://example.test")
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test")
    monkeypatch.setenv("PEXELS_API_KEY", "test")
    monkeypatch.setenv("EDITORIAL_DATE", DAY)
    monkeypatch.setenv("PUBLISH_HISTORY", str(case != "preview").lower())
    for name in ("REUSE_HISTORY_ARTIFACT", "GITHUB_EVENT_NAME", "RESTORE_REEL_RUN", "DELIVERY_QUEUE_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(job, "datetime", Mock(now=lambda *_: datetime.fromisoformat(DAY + "T18:00:00-05:00")))
    queued = {"date": DAY, "script": {}} if case == "queued" else None
    monkeypatch.setattr("tools.delivery_queue.request", lambda token: queued)
    monkeypatch.setattr("tools.tech_history_state.HistoryLedger", Mock(return_value=Mock(read=lambda _: (None, None))))
    restore = Mock()
    monkeypatch.setattr(reel_checkpoint, "restore", restore)
    monkeypatch.setattr("tools.tech_video_queue.restore_ready", Mock(return_value=False))
    monkeypatch.setattr(tech_history, "load_catalog", lambda: CATALOG)
    if case == "catalog":
        monkeypatch.setattr(tech_history, "select_episode", Mock(return_value=({"id": "catalog-story"}, 0)))
    if case != "first":
        github[f"/contents/det-failure/{DAY}-origins.json"] = {
            "class": "visual", "code_sha": "other" if case == "other_code" else "test-sha", "attempts": 1}
    previous = skips.record(DAY, SKIPPED) if case == "replacement" else None
    message = skips.FAILURE_PREFIX
    if case == "other_scene":
        message = message.replace("Scene 0", "Scene 1")
    exc = RuntimeError(message) if case == "other_error" else VisualPlanRejected(message)
    def fail(episode, day, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "narration.wav").write_bytes(b"checkpoint")
        raise exc
    render = Mock(side_effect=fail)
    monkeypatch.setattr(tech_history, "render_episode", render)
    with pytest.raises(type(exc)) as raised:
        job.main()
    assert raised.value is exc and render.call_count == 1
    assert getattr(exc, "story_dropped", False) == (case == "second")
    assert Path(f"output/tech_history/{DAY}").exists() == (case != "second")
    assert bool(skips.read(DAY)) == (case in {"second", "replacement"})
    if previous:
        assert restore.call_args.kwargs == {"not_before": previous["created_at"], "publish_intent": True}
        assert render.call_args.args[0]["id"] == previous["replacement_id"]


@pytest.mark.parametrize("explicit_run", [False, True])
def test_checkpoint_cutoff_ignores_old_and_unknown_artifacts(github, explicit_run, tmp_path, monkeypatch):
    name = reel_checkpoint.key("origins", DAY)
    artifacts = [{"id": 4, "name": name}, {"id": 3, "name": name, "created_at": "2026-12-03T01:29:00Z"},
                 {"id": 2, "name": name, "created_at": "2026-12-03T01:31:00Z"}]
    monkeypatch.setattr(reel_checkpoint.requests, "get", Mock(return_value=Mock(json=lambda: {"artifacts": artifacts})))
    download = Mock()
    monkeypatch.setattr(reel_checkpoint, "_restore_artifact", download)
    restore = reel_checkpoint.restore_run if explicit_run else reel_checkpoint.restore
    args = ("origins", DAY, tmp_path, "123") if explicit_run else ("origins", DAY, tmp_path)
    assert restore(*args)
    assert download.call_args.args[0]["id"] == 4
    assert restore(*args, not_before=CUTOFF)
    assert download.call_args.args[0]["id"] == 2
    artifacts.pop()
    download.reset_mock()
    assert not restore(*args, not_before=CUTOFF)
    download.assert_not_called()


@pytest.mark.parametrize("drop", [True, False])
def test_report_resets_only_dropped_story(github, drop, monkeypatch):
    monkeypatch.setenv("EDITORIAL_DATE", DAY)
    monkeypatch.delenv("DELIVERY_QUEUE_ID", raising=False)
    from tools import review_retry_state
    clear, count = Mock(), Mock()
    monkeypatch.setattr(review_retry_state, "clear_deterministic", clear)
    monkeypatch.setattr(review_retry_state, "record_deterministic", count)
    audit = Mock()
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", audit)
    error = VisualPlanRejected(skips.FAILURE_PREFIX)
    error.story_dropped = drop
    with pytest.raises(VisualPlanRejected):
        reel_run_result._report(Mock(side_effect=error), "origins")
    if drop:
        clear.assert_called_once_with(DAY, "origins", "fake-token")
        count.assert_not_called()
        audit.assert_not_called()
    else:
        clear.assert_not_called()
        count.assert_called_once_with(DAY, "origins", error, "fake-token")
        audit.assert_called_once()


def test_artifact_requires_durable_replacement_identity(github, tmp_path, monkeypatch):
    replacement = seed_at(len(load_pool()) - 1)[0]
    monkeypatch.setattr(tech_history, "load_catalog", lambda: CATALOG)
    for filename, _ in tech_history_artifact.FILES.values():
        (tmp_path / filename).write_bytes(b"fixture")
    (tmp_path / "script.json").write_text(json.dumps({"date": DAY, "id": replacement["id"]}))
    from tools.tech_history_branding import BODY_LAYOUT
    (tmp_path / "video_quality.json").write_text(json.dumps({"body_layout": BODY_LAYOUT}))
    review = Mock(side_effect=RuntimeError("Reached independent review"))
    monkeypatch.setattr("tools.tech_video_review.require_automated_review", review)
    with pytest.raises(ValueError, match="does not match the reviewed episode"):
        tech_history_artifact.validate_artifact(tmp_path, DAY, token="fake-token")
    review.assert_not_called()
    skips.record(DAY, SKIPPED)
    with pytest.raises(RuntimeError, match="Reached independent review"):
        tech_history_artifact.validate_artifact(tmp_path, DAY, token="fake-token")
    assert review.call_args.args[0] == replacement
