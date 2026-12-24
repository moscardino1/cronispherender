from datetime import datetime, timedelta
import os
from unittest.mock import Mock

import pytest

from tools import delivery_queue, evening_publish, hot_export_diagnostic as diagnostic
from tools import instagram_graph, manual_reel, one_button_hot as hot
from tools.manual_reel_stage import require_run_id
from tools.publishing_window import TZ


AT = datetime(2026, 12, 23, 19, 10, tzinfo=TZ)
RUN = "private-hot-diagnostic-fixture"


def snapshot(at=AT):
    return {"as_of": at.isoformat(), "recent_colors": ["pink"], "last_track": "mgltng",
            "previous_meme_art": [], "history": [{"title": "Intel develops Falcon processors",
            "narration": "The Falcon chip is a new component.", "urls": ["https://arstechnica.com/falcon"]}]}


@pytest.mark.parametrize("change", ["stale", "empty", "bad_color", "bad_url"])
def test_snapshot_rejects_incomplete_or_invalid_history(change):
    data = snapshot(AT - timedelta(hours=5) if change == "stale" else AT)
    if change == "empty":
        data["history"] = []
    if change == "bad_color":
        data["recent_colors"] = ["gray"]
    if change == "bad_url":
        data["history"][0]["urls"] = ["http://arstechnica.com/falcon"]
    with pytest.raises((ValueError, hot.story_claims.ClaimBlocked)):
        diagnostic.snapshot_policy(data, AT)


def test_environment_isolated_in_new_process(tmp_path):
    import subprocess
    import sys

    result = subprocess.run([sys.executable, "-c", """
from pathlib import Path
import os
from tools.hot_export_diagnostic import isolate_environment
import sys
root = Path(sys.argv[1]); isolate_environment(root, 'private-hot-diagnostic-fixture', root / 'kit')
assert os.environ['OPENROUTER_API_KEY'] == 'fixture'
assert os.environ['GITHUB_RUN_ID'] == 'private-hot-diagnostic-fixture'
assert not any(key in os.environ for key in ('GH_TOKEN','IG_GRAPH_ACCESS_TOKEN','GITHUB_CONTENT_LOG_TOKEN',
                                             'ACTIONS_ID_TOKEN_REQUEST_URL','TELEGRAM_WEBHOOK_SECRET','DASHBOARD_SECRET'))
assert os.environ['OPENROUTER_RATE_LIMIT_CACHE'].startswith(str(root))
""", str(tmp_path)], check=True, capture_output=True, env={**os.environ, "OPENROUTER_API_KEY": "fixture",
        **dict.fromkeys(("GH_TOKEN", "IG_GRAPH_ACCESS_TOKEN", "GITHUB_CONTENT_LOG_TOKEN",
                         "ACTIONS_ID_TOKEN_REQUEST_URL", "TELEGRAM_WEBHOOK_SECRET", "DASHBOARD_SECRET"), "fixture")})
    assert not result.stdout


def test_legacy_hold_is_unchanged_and_diagnostic_never_creates_worker(tmp_path, monkeypatch):
    day = AT.date().isoformat()
    monkeypatch.setenv("GITHUB_RUN_ID", RUN)
    monkeypatch.setenv("IG_GRAPH_USER_ID", "123")
    monkeypatch.setenv("GITHUB_CONTENT_LOG_REPO", "owner/repo")
    monkeypatch.setattr(hot, "now", lambda: AT)
    live_grant = Mock()
    monkeypatch.setattr(hot, "require_enabled", live_grant)
    monkeypatch.setattr(hot, "first_marker", lambda token: (None, False))
    (tmp_path / "fixture-kit").write_bytes(b"fixture")
    monkeypatch.setattr(hot, "music_file", lambda: tmp_path / "fixture-kit")
    monkeypatch.setattr(instagram_graph, "_receipt_request", lambda *args: {"id": "123", "username": hot.ACCOUNT})
    record = {"state": "queued", "dispatches": ["2026-12-23T18:23:23-05:00"]}
    ledger = {"state": "publishing"}
    reads = []

    def queue_read(self, key):
        reads.append(key)
        return record if key == day + "-news" else None, None

    monkeypatch.setattr(delivery_queue.DeliveryQueue, "read", queue_read)
    monkeypatch.setattr(evening_publish, "ledger_for", lambda edition, token, slot="news":
                        Mock(read=lambda d: (ledger if d == day and edition == "daily_news" and slot == "news" else None, None)))
    for verify_only in (True, False):
        with pytest.raises(manual_reel.Held, match="legacy_dispatch_requires_reconciliation_" + day + "-news"):
            hot.context("fixture", AT, verify_only=verify_only)
    assert live_grant.call_count >= 1 and reads
    reads.clear()
    forbidden = Mock(side_effect=AssertionError("Diagnostic accessed a delivery capability"))
    for name in ("Worker", "context", "submit", "first_marker", "receipt", "state_token"):
        monkeypatch.setattr(hot, name, forbidden)
    monkeypatch.setattr(evening_publish, "publish", forbidden)
    monkeypatch.setattr(instagram_graph, "_receipt_request", forbidden)
    monkeypatch.setattr(hot.requests.sessions.Session, "request", forbidden)
    complete = Mock(return_value={"export_passed": True})
    monkeypatch.setattr(diagnostic, "verify_local", complete)
    monkeypatch.setattr(hot, "build_hot_candidate", lambda policy, kit, finish: finish(tmp_path, policy["date"]))
    assert diagnostic.run(snapshot(), RUN) == {"export_passed": True}
    complete.assert_called_once_with(tmp_path, day, RUN)
    forbidden.assert_not_called()
    assert not reads and record["state"] == "queued" and ledger["state"] == "publishing"
    with pytest.raises(ValueError, match="numeric run ID"):
        require_run_id(RUN)


def test_diagnostic_rejects_changed_bytes_and_normal_delivery_identity(tmp_path, monkeypatch):
    snap = Mock(side_effect=[{"caption.txt": b"before"}, {"caption.txt": b"after"}])
    check = Mock()
    monkeypatch.setattr(diagnostic, "_bytes", snap)
    monkeypatch.setattr(hot, "check_export", check)
    with pytest.raises(ValueError, match="diagnostic-only run identity"):
        diagnostic.verify_local(tmp_path, str(AT.date()), "12345")
    with pytest.raises(ValueError, match="bytes changed"):
        diagnostic.verify_local(tmp_path, str(AT.date()), RUN)
    check.assert_called_once_with(tmp_path, str(AT.date()), RUN)
