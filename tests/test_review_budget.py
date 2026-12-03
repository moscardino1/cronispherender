import base64
from datetime import datetime
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from tools import openrouter_client as client, review_budget as budget, review_retry_state as retry
from tools.evening_script import EditorialRejected
from tools.reel_run_result import report


class Store:
    def __init__(self):
        self.records = {}
        self.conflicts = 0
    def read_path(self, path):
        return dict(self.records.get(path, {})), 'sha' if path in self.records else None
    def write_path(self, path, data, sha):
        if self.conflicts:
            self.conflicts -= 1
            raise RuntimeError('History state HTTP 409')
        self.records[path] = data


@pytest.fixture
def state(monkeypatch):
    store = Store()
    monkeypatch.setattr(budget, '_store', lambda *a: store)
    monkeypatch.setattr(retry, '_store', lambda *a: store)
    monkeypatch.setenv('GITHUB_SHA', 'code-one')
    tokens = budget.start('news')
    yield store
    budget.stop(tokens)


def test_failed_http_request_is_counted_and_flushed(state, monkeypatch):
    response = Mock(status_code=429, headers={}, __enter__=Mock(), __exit__=Mock(return_value=False))
    response.__enter__.return_value = response
    monkeypatch.setattr(client.requests, 'post', lambda *a, **k: response)
    monkeypatch.setattr(client, '_check_daily_quota', lambda response: None)
    monkeypatch.setattr(client.time, 'sleep', lambda *a: None)
    with client.review_request_budget():
        client._review_request('key', {}, client.time.monotonic() + 1)
    budget.flush()
    assert state.records[f'/contents/review-budget/{budget._day()}.json']['openrouter']['news'] == 1


def test_flush_retries_conflicts_without_failing(state):
    budget.record_call()
    state.conflicts = 2
    budget.flush()
    assert state.records[f'/contents/review-budget/{budget._day()}.json']['openrouter']['news'] == 1
    state.conflicts = 3
    budget.flush()


def test_review_budget_config_is_consistent_with_schedule():
    config = budget.config()
    lane_shares = config['lane_share']
    schedule_path = Path(__file__).resolve().parents[1] / 'editorial' / 'reel_schedule.json'
    schedule = json.loads(schedule_path.read_text())
    scheduled_lanes = {slot['id'] for slot in schedule['slots']}
    budgeted_lanes = {'news', 'origins', 'tech_files', 'tech_drawn'}

    assert sum(lane_shares.values()) + config['reserve'] == config['daily_limit']
    assert scheduled_lanes & budgeted_lanes <= lane_shares.keys()
    assert config['min_to_start_footage'] <= min(lane_shares.values())
    assert config['deterministic_max_attempts'] == {'visual': 2, 'writer': 2}


def test_remaining_and_reset(state):
    path = f'/contents/review-budget/{budget._day()}.json'
    state.records[path] = {'openrouter': {'news': 299}}
    budget.record_call()
    assert budget.remaining('news') == 0
    with pytest.raises(client.ReviewUnavailable) as exc:
        budget.require_lane_budget('news', 1)
    assert exc.value.provider == 'openrouter' and exc.value.modality == 'vision'
    assert datetime.fromtimestamp(exc.value.reset_at, client.timezone.utc).hour == 0


def test_unreadable_store_is_fail_open(monkeypatch, state):
    monkeypatch.setattr(state, 'read_path', Mock(side_effect=RuntimeError('offline')))
    assert budget.remaining('news') is None
    budget.require_lane_budget('news', 6)


def test_missing_video_provenance_is_classified_as_visual():
    from tools.tech_video_review import MissingVideoProvenance
    assert retry.deterministic_class(MissingVideoProvenance('missing')) == 'visual'


def test_deterministic_attempts_and_clear(monkeypatch, state):
    monkeypatch.setenv('EDITORIAL_DATE', '2026-11-30')
    monkeypatch.setattr('tools.below_bar_report.write_outcome_report', lambda *a: None)
    def failure():
        raise EditorialRejected('rejected')
    for expected in (1, 2):
        with pytest.raises(EditorialRejected):
            report(failure, 'news')
        assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == expected
    monkeypatch.setenv('GITHUB_SHA', 'code-two')
    with pytest.raises(EditorialRejected):
        report(failure, 'news')
    assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == 1
    report(lambda: {'queued': True, 'queue_id': '2026-11-30-news'}, 'news')
    assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == 0


def test_review_unavailable_preserves_existing_hold(monkeypatch, state):
    monkeypatch.setenv('EDITORIAL_DATE', '2026-11-30')
    monkeypatch.setattr('tools.below_bar_report.write_outcome_report', lambda *a: None)
    def unavailable():
        raise client.ReviewUnavailable('unavailable')
    with pytest.raises(client.ReviewUnavailable):
        report(unavailable, 'news')
    assert '/contents/review-retry/2026-11-30-news.json' in state.records
    assert '/contents/det-failure/2026-11-30-news.json' not in state.records


def test_watchdog_hold_is_bound_to_code_and_attempts(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('drain_budget', root / '.github/scripts/dispatch_due_reels.py')
    drain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drain)
    monkeypatch.setenv('GITHUB_SHA', 'current')
    record = {'code_sha': 'current', 'class': 'writer', 'attempts': 1}
    api = Mock(request=Mock(side_effect=lambda *a, **kw: {'content': base64.b64encode(json.dumps(record).encode()).decode()}))
    assert not drain.deterministic_hold(api, '2026-11-30-news')
    record['attempts'] = 2
    assert drain.deterministic_hold(api, '2026-11-30-news')
    record.update({'class': 'visual', 'attempts': 1})
    assert not drain.deterministic_hold(api, '2026-11-30-news')
    record['attempts'] = 2
    assert drain.deterministic_hold(api, '2026-11-30-news')
    record['code_sha'] = 'older'
    assert not drain.deterministic_hold(api, '2026-11-30-news')


def drain_fixture():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('queue_test_fixture', root / 'tests/test_reel_queue_drain.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('kind,attempts', [('visual', 2), ('writer', 2)])
def test_recover_queue_holds_then_new_commit_dispatches(monkeypatch, kind, attempts):
    module = drain_fixture()
    queued = module.episode('2026-11-30', 'origins')
    state = module.State([queued])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': kind, 'attempts': attempts}
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    now = datetime.fromisoformat('2026-11-30T14:00:00-05:00')
    result = module.drain.recover_queue(state, now, module.CONFIG)
    assert result[0]['status'] == 'deterministic_failure_hold' and not state.sent
    monkeypatch.setenv('GITHUB_SHA', 'new-code')
    result = module.drain.recover_queue(state, now, module.CONFIG)
    assert result[0]['status'] == 'queued_episode_dispatched' and len(state.sent) == 1


def test_recover_queue_dispatches_after_first_visual_failure(monkeypatch):
    module = drain_fixture()
    queued = module.episode('2026-11-30', 'origins')
    state = module.State([queued])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 1}
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    result = module.drain.recover_queue(state, datetime.fromisoformat('2026-11-30T14:00:00-05:00'), module.CONFIG)
    assert result[0]['status'] == 'queued_episode_dispatched' and len(state.sent) == 1


def test_recover_holds_then_new_commit_dispatches(monkeypatch):
    module = drain_fixture()
    state = module.State([])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 2}
    slot = next(s for s in module.CONFIG['slots'] if s['id'] == 'origins')
    config = {**module.CONFIG, 'slots': [slot]}
    now = datetime.fromisoformat('2026-11-30T14:00:00-05:00')
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    assert module.drain.recover(state, now, config)[0]['status'] == 'deterministic_failure_hold'
    assert not state.sent
    monkeypatch.setenv('GITHUB_SHA', 'new-code')
    assert module.drain.recover(state, now, config)[0]['status'] == 'recovery_dispatched'
    assert len(state.sent) == 1


def test_recover_dispatches_after_first_visual_failure(monkeypatch):
    module = drain_fixture()
    state = module.State([])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 1}
    slot = next(s for s in module.CONFIG['slots'] if s['id'] == 'origins')
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    result = module.drain.recover(state, datetime.fromisoformat('2026-11-30T14:00:00-05:00'),
                                  {**module.CONFIG, 'slots': [slot]})
    assert result[0]['status'] == 'recovery_dispatched' and len(state.sent) == 1
