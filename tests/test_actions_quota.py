from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

from tools import actions_quota, openrouter_client

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 15, 23, 0, tzinfo=timezone.utc)


def test_billing_snapshot_projects_remaining_and_alerts_at_95_percent(capsys):
    run = {"status": "completed", "conclusion": "success", "run_started_at": "2026-12-15T22:32:00Z",
           "updated_at": "2026-12-15T22:49:00Z"}
    api = Mock(request=Mock(return_value={"workflow_runs": [run]}))
    forecast = actions_quota.project(api, NOW)
    assert forecast["estimated_used_minutes"] == 1901
    assert forecast["remaining_minutes"] == 99
    assert forecast["renewal"] == "2027-01-01T00:00:00+00:00"
    assert forecast["mode"] == "protected_only" and forecast["protected_shortfall_minutes"] > 0
    actions_quota.emit(forecast)
    assert "at or above 95%" in capsys.readouterr().out


def test_renewal_restores_optional_dispatch_only_with_a_usable_forecast():
    api = Mock(request=Mock(return_value={"workflow_runs": []}))
    assert actions_quota.project(api, datetime(2027, 1, 1, 5, tzinfo=timezone.utc))["mode"] == "four_slots"
    api.request.side_effect = RuntimeError("unavailable")
    result = actions_quota.project(api, datetime(2027, 1, 1, 5, tzinfo=timezone.utc))
    assert result["mode"] == "protected_only" and not result["usage_available"]


def test_empty_queue_completion_skips_later_api_calls():
    spec = spec_from_file_location("dispatcher", ROOT / ".github/scripts/dispatch_due_reels.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    api = Mock(request=Mock(return_value=[]))
    assert module.recover_due(api, NOW, {"slots": []}, queue_only=True) == [
        {"slot": "publisher", "status": "queue_empty"}]
    api.request.assert_called_once_with("/contents/reel-delivery-queue", ref="cronisphere-history-state")


def test_workflows_keep_protected_reels_and_cheap_ci():
    def workflow(name):
        return yaml.load((ROOT / ".github/workflows" / name).read_text(), Loader=yaml.BaseLoader)

    ci = workflow("brand-contract.yml")
    assert set(ci["on"]) == {"pull_request", "workflow_dispatch"}
    assert "**/*.md" in ci["on"]["pull_request"]["paths-ignore"]
    assert ci["concurrency"]["cancel-in-progress"] == "true"
    assert [step.get("if") for step in ci["jobs"]["verify"]["steps"] if step.get("name", "").startswith("Check ")] == [
        "github.event_name == 'workflow_dispatch'"] * 2
    assert len(workflow("retry-runner-failures.yml")["on"]["schedule"]) == 2
    for name in ("daily-tech-files.yml", "daily-youtube-summary.yml"):
        assert workflow(name)["on"]["schedule"]
    for name in ("daily-hot-news.yml", "daily-tech-history.yml", "daily-tech-backup.yml",
                 "hourly-format-lab.yml", "instagram-insights.yml", "tech-drawn.yml"):
        assert set(workflow(name)["on"]) == {"workflow_dispatch"}


@pytest.mark.parametrize("endpoint", ["review", "writing"])
@pytest.mark.parametrize("failure", ["429", "timeout"])
def test_actions_provider_errors_exit_without_sleep(monkeypatch, endpoint, failure):
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    response = Mock(status_code=429, headers={"Retry-After": "90"})
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    post = Mock(return_value=response)
    if failure == "timeout":
        post.side_effect = requests.Timeout()
    sleep = Mock()
    monkeypatch.setattr(openrouter_client.requests, "post", post)
    monkeypatch.setattr(openrouter_client.time, "sleep", sleep)
    monkeypatch.setattr(openrouter_client, "_check_daily_quota", lambda _: None)
    deadline = openrouter_client.time.monotonic() + 60
    with pytest.raises(openrouter_client.ReviewUnavailable, match="provider unavailable") as result:
        with openrouter_client.review_request_budget():
            if endpoint == "review":
                openrouter_client._review_request("key", {"model": "test", "messages": [{"content": []}]}, deadline)
            else:
                openrouter_client._json_post_with_retry(deadline=deadline)
    assert result.value.provider == "openrouter"
    assert bool(result.value.reset_at) == (failure == "429")
    post.assert_called_once()
    sleep.assert_not_called()
