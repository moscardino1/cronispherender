from copy import deepcopy
from datetime import datetime, timedelta
import json
from unittest.mock import Mock, patch

import pytest

from tools import reel_pacing as pacing
from tools.delivery_queue import defer

NOW = datetime.fromisoformat("2026-11-17T13:30:00-05:00")


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        record = None
        revision = 0

        def read(self):
            return deepcopy(self.record), str(self.revision) if self.record else None

        def write(self, record, sha):
            expected = str(self.revision) if self.record else None
            if sha != expected:
                return False
            self.record = deepcopy(record)
            self.revision += 1
            return True
    clock = Clock()
    monkeypatch.setattr(pacing, "PublicationClock", lambda token: clock)
    return clock


def test_only_one_lane_can_reserve_and_confirmation_spaces_from_actual_publication(clock):
    assert pacing.ready_at("token", key="2026-11-17-origins", reserve=True, now=NOW) is None
    assert pacing.ready_at("token", key="2026-11-17-news", reserve=True, now=NOW) == NOW + pacing.gap() + timedelta(minutes=20)
    # A resumed copy of the same job still has the existing episode ledger's
    # atomic intent/reconciliation check; pacing itself must not strand it.
    assert pacing.ready_at("token", key="2026-11-17-origins", reserve=True, now=NOW) is None
    pacing.confirm("token", "2026-11-17-origins", "media-1", now=NOW + timedelta(minutes=7))
    due = NOW + pacing.gap() + timedelta(minutes=7)
    assert pacing.ready_at("token", key="news", now=due - timedelta(seconds=1)) == due
    assert pacing.ready_at("token", key="news", reserve=True, now=due) is None


def test_atomic_conflict_queues_loser_instead_of_approving_both(clock, monkeypatch):
    original_write = clock.write
    def competing_write(record, sha):
        original_write({**record, "key": "2026-11-17-news"}, sha)
        return False
    monkeypatch.setattr(clock, "write", competing_write)
    assert pacing.ready_at("token", key="2026-11-17-origins", reserve=True, now=NOW) == NOW + pacing.gap() + timedelta(minutes=20)
    assert clock.record["key"] == "2026-11-17-news"


def test_uncertain_publication_keeps_spacing_and_never_confirms_a_different_episode(clock):
    pacing.ready_at("token", key="2026-11-17-origins", reserve=True, now=NOW)
    with pytest.raises(RuntimeError, match="reservation changed"):
        pacing.confirm("token", "2026-11-17-news", "wrong", now=NOW)
    assert pacing.ready_at("token", key="news", now=NOW + timedelta(minutes=10)) == NOW + pacing.gap() + timedelta(minutes=20)


def test_gap_crossing_cutoff_queues_exact_episode_for_next_morning(clock, tmp_path):
    published = NOW.replace(hour=21, minute=0) - pacing.gap()
    pacing.ready_at("token", key="2026-11-17-origins", reserve=True, now=published)
    pacing.confirm("token", "2026-11-17-origins", "media-1", now=published)
    script = {"narration": "Saved approved reporting.", "sources": [{"url": "original"}]}
    (tmp_path / "script.json").write_text(json.dumps(script))
    queue = Mock()
    queue.read.return_value = (None, None)
    with patch("tools.delivery_queue.DeliveryQueue", return_value=queue):
        result = defer(tmp_path, "news", "2026-11-17", "token", now=published + timedelta(minutes=30), reserve=True)
    assert result["queued"] and not result["published"]
    record = queue.write.call_args.args[0]
    assert record["script"] == script and record["reason"] == "minimum_publish_gap"
    assert record["not_before"] == "2026-11-18T09:00:00-05:00"
    assert clock.record["key"] == "2026-11-17-origins"


def test_outside_window_never_reserves_a_publication(clock, tmp_path):
    (tmp_path / "script.json").write_text('{"narration":"Unpublished story"}')
    queue = Mock()
    queue.read.return_value = (None, None)
    with patch("tools.delivery_queue.DeliveryQueue", return_value=queue):
        assert defer(tmp_path, "origins", "2026-11-17", "token", now=NOW.replace(hour=22), reserve=True)["queued"]
    assert clock.record is None


def test_unreached_clock_record_does_not_block_or_delay_the_next_run(clock, monkeypatch):
    clock.record = {"key": "2026-11-17-hot-777", "state": "reserved",
                    "reserved_at": NOW.isoformat(),
                    "not_before": (NOW + timedelta(hours=2)).isoformat()}
    clock.revision = 1
    monkeypatch.setattr(pacing, "_clock_record_unreached", lambda token, record: True)
    assert pacing._ready_at("token", now=NOW, key="2026-11-17-hot-999", reserve=True,
                            fresh_owner="e" * 64, strict=True, candidate={}) is None
    assert clock.record["key"] == "2026-11-17-hot-999"


def test_reserved_clock_record_from_a_sending_attempt_still_blocks(clock, monkeypatch):
    clock.record = {"key": "2026-11-17-hot-777", "state": "reserved",
                    "reserved_at": NOW.isoformat(),
                    "not_before": (NOW + timedelta(hours=2)).isoformat()}
    clock.revision = 1
    monkeypatch.setattr(pacing, "_clock_record_unreached", lambda token, record: False)
    with pytest.raises(RuntimeError, match="outcome is unresolved"):
        pacing._ready_at("token", now=NOW, key="2026-11-17-hot-999", reserve=True,
                         fresh_owner="e" * 64, strict=True, candidate={})
