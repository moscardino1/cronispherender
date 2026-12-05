from datetime import datetime, timedelta, timezone
import json
from unittest.mock import Mock

import pytest

from tests.test_reel_queue_drain import CONFIG, State, drain, episode
from tools import delivery_queue, evening_publish, evening_script, evening_sources, reel_replay
from tools.reel_delivery_policy import DeliveryExpired
from tools.run_evening_briefing_job import resume_script


class AfterSources(Exception):
    pass


def test_validate_artifact_carries_only_bound_queue_time(tmp_path, monkeypatch):
    monkeypatch.setattr(evening_publish, 'FILES', {})
    recorded = []
    def validate(source, day, *, now=None):
        recorded.append(now or datetime.now(timezone.utc))
        return source
    monkeypatch.setattr(evening_publish, 'validate_source', validate)
    monkeypatch.setattr(evening_publish, 'validate_draft', lambda *a, **k: (_ for _ in ()).throw(AfterSources()))
    real_now = datetime.now(timezone.utc)
    day = real_now.date().isoformat()
    sources = [{'published_at': (real_now - timedelta(hours=4)).isoformat()}]
    gate = real_now - timedelta(hours=3)
    bound = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources}, 'gated_at': gate.isoformat()}
    cases = [(bound, False, True), (None, False, False),
             ({**bound, 'script': {'sources': [{'different': True}]}}, False, False),
             ({**bound, 'date': '2001-01-01'}, False, False), (bound, True, False),
             ({**bound, 'gated_at': (real_now - timedelta(hours=13)).isoformat()}, False, False),
             ({k: v for k, v in bound.items() if k != 'gated_at'}, False, False),
             ({**bound, 'gated_at': 'garbage'}, False, False)]
    for queue, pilot, is_bound in cases:
        script = {'date': day, 'version': evening_publish.VERSION, 'pilot': pilot, 'replay': False, 'sources': sources}
        (tmp_path / 'script.json').write_text(json.dumps(script))
        recorded.clear()
        with pytest.raises(AfterSources):
            evening_publish.validate_artifact(tmp_path, day, pilot=pilot, queued=queue)
        assert len(recorded) == 1
        if is_bound:
            assert recorded[0] == gate
        else:
            assert recorded[0] != gate and abs((datetime.now(timezone.utc) - recorded[0]).total_seconds()) < 60


def test_validate_artifact_rejects_future_source_with_bound_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(evening_publish, 'FILES', {})
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    sources = [{'published_at': (now + timedelta(hours=1)).isoformat()}]
    script = {'date': day, 'version': evening_publish.VERSION, 'pilot': False, 'replay': False, 'sources': sources}
    (tmp_path / 'script.json').write_text(json.dumps(script))
    bound = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources},
             'gated_at': (now - timedelta(hours=3)).isoformat()}
    with pytest.raises(ValueError, match='stale or from the future'):
        evening_publish.validate_artifact(tmp_path, day, queued=bound)


def test_resume_script_uses_carried_source_only_for_bound_queue(tmp_path, monkeypatch):
    calls = []
    def carried(source, day, queue):
        calls.append(('carried', queue))
    def strict(source, day):
        calls.append(('strict', None))
    def replay(source, day):
        calls.append(('replay', None))
    monkeypatch.setattr(evening_publish, 'validate_queued_source', carried)
    monkeypatch.setattr(evening_sources, 'validate_source', strict)
    monkeypatch.setattr(reel_replay, 'validate_replay_source', replay)
    monkeypatch.setattr(evening_script, 'validate_draft', lambda *a, **k: (_ for _ in ()).throw(AfterSources()))
    day = datetime.now(timezone.utc).date().isoformat()
    sources = [{'published_at': datetime.now(timezone.utc).isoformat()}]
    script = {'date': day, 'version': evening_publish.VERSION, 'replay': False, 'edition': 'daily_news',
              'sources': sources, 'fact_review': {'supported': True, 'natural_spoken': True,
              'coherent': True, 'visuals_relevant': True, 'issues': [], 'narration_issues': []}}
    queue = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources}}
    for item, expected in [(queue, 'carried'), (None, 'strict'),
                           ({**queue, 'script': {'sources': [{'other': True}]}}, 'strict'),
                           ({**queue, 'date': '2001-01-01'}, 'strict'), ('not a dict', 'strict')]:
        (tmp_path / 'script.json').write_text(json.dumps(script))
        calls.clear()
        with pytest.raises(AfterSources):
            resume_script(tmp_path, day, 'daily_news', queued=item)
        assert calls == [(expected, item if expected == 'carried' else None)]
    script['replay'] = True
    (tmp_path / 'script.json').write_text(json.dumps(script))
    calls.clear()
    with pytest.raises(AfterSources):
        resume_script(tmp_path, day, 'daily_news', replay=True, queued=queue)
    assert calls == [('replay', None)]


def test_stale_tech_files_defer_skips_before_reading_artifact_and_expires_queue(tmp_path, monkeypatch):
    now = datetime.fromisoformat('2026-12-05T12:48:00-05:00')
    record = episode('2026-12-04', 'tech_files')
    store = Mock(read=Mock(return_value=(record, 'sha')))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', Mock(return_value=store))
    result = delivery_queue.defer(tmp_path, 'tech_files', record['date'], 'token', now=now, reserve=True)
    assert result == {'ok': True, 'skipped': True, 'reason': 'stale_news', 'queue_id': record['id']}
    store.write.assert_called_once_with({**record, 'state': 'expired', 'reason': 'stale_news',
                                         'expired_at': now.isoformat()}, 'sha')
    with pytest.raises(ValueError, match="Only today's queued News"):
        delivery_queue.defer(tmp_path, 'tech_files', record['date'], 'token', now=now, replace=True)


def test_stale_tech_files_request_raises_delivery_expired(monkeypatch):
    now = datetime.fromisoformat('2026-12-05T12:48:00-05:00')
    record = episode('2026-12-04', 'tech_files')
    store = Mock(read=Mock(return_value=(record, 'sha')))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', Mock(return_value=store))
    monkeypatch.setattr(delivery_queue, 'datetime', Mock(now=Mock(return_value=now)))
    with pytest.raises(DeliveryExpired, match=record['id']):
        delivery_queue.request('token', record['id'])
    assert store.write.call_args.args[0]['state'] == 'expired'
    with pytest.raises(DeliveryExpired, match=record['id']):
        evening_publish.publication_guard(record['date'], now=now, edition='tech_files', queue_record=record)


@pytest.mark.parametrize('have_current_episode', [False, True])
def test_watchdog_expires_old_tech_files_without_blocking_today(have_current_episode):
    now = datetime.fromisoformat('2026-12-05T12:48:00-05:00')
    config = {**CONFIG, 'slots': [slot for slot in CONFIG['slots'] if slot['id'] == 'tech_files']}
    old = {**episode('2026-12-04', 'tech_files'), 'lease_until': '2026-12-05T13:00:00-05:00'}
    today = episode('2026-12-05', 'tech_files')
    state = State([old, today] if have_current_episode else [old])
    statuses = drain.recover_due(state, now, config)
    expired = state.records[f"/contents/reel-delivery-queue/{old['id']}.json"]
    assert expired['state'] == 'expired' and 'lease_until' not in expired
    assert any(item.get('queue_id') == old['id'] and item['status'] == 'expired' for item in statuses)
    expected_inputs = {'publish': 'true', 'queue_id': today['id']} if have_current_episode else {'publish': 'true'}
    assert state.sent == [expected_inputs]


def test_watchdog_does_not_regenerate_tech_files_already_marked_expired_during_grace():
    now = datetime.fromisoformat('2026-12-05T11:59:00-05:00')
    config = {**CONFIG, 'slots': [slot for slot in CONFIG['slots'] if slot['id'] == 'tech_files']}
    old = {**episode('2026-12-04', 'tech_files'), 'state': 'expired'}
    state = State([old])
    assert drain.recover(state, now, config, editorial_day=old['date'])[0]['status'] == 'stale_news_not_regenerated'
    assert not state.sent
