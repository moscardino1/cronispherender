"""Exercise the real drain policy across clocks, expiry, and publication receipts."""
import base64
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from tools import delivery_queue, reel_pacing
from tools.reel_delivery_policy import DeliveryExpired
from tools.reel_run_result import report

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('drain', ROOT / '.github/scripts/dispatch_due_reels.py')
drain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drain)
CONFIG = json.loads((ROOT / 'editorial/reel_schedule.json').read_text())


def episode(day, slot):
    return {'id': f'{day}-{slot}', 'slot': slot, 'date': day, 'state': 'queued',
            'not_before': f'{day}T09:00:00-05:00', 'dispatches': []}


class State:
    def __init__(self, episodes):
        self.records = {'/contents/reel-delivery-queue/' + e['id'] + '.json': e for e in episodes}
        self.sent = []

    def request(self, path, *, method='GET', body=None, **kwargs):
        if path.endswith('/runs'):
            return {'workflow_runs': []}
        if path == '/contents/reel-delivery-queue':
            return [{'name': Path(p).name} for p in self.records if '/reel-delivery-queue/' in p]
        if method == 'PUT':
            self.records[path] = json.loads(base64.b64decode(body['content']))
            return {}
        if path.endswith('/dispatches'):
            self.sent.append(body['inputs'])
            return {}
        if path in self.records:
            return {'content': base64.b64encode(json.dumps(self.records[path]).encode()).decode(), 'sha': 'sha'}
        return None

    def publish(self, key, now):
        path = '/contents/reel-delivery-queue/' + key + '.json'
        saved = self.records[path]
        saved.update(state='published', instagram_reel_media_id='media-' + key, delivered_at=now.isoformat())
        lane = next(s for s in CONFIG['slots'] if s['id'] == saved['slot'])
        self.records[f"/contents/{lane['ledger']}/{saved['date']}.json"] = dict(saved)
        clock = Mock(read=Mock(return_value=({'key': key}, 'sha')))
        def write(record, sha):
            self.records['/contents/reel-pacing/current.json'] = record
            return True
        clock.write.side_effect = write
        with patch.object(reel_pacing, 'PublicationClock', return_value=clock):
            reel_pacing.confirm('token', key, saved['instagram_reel_media_id'], now=now)


def test_full_drain_prioritizes_todays_news_then_oldest_evergreen_across_cutoff():
    state = State([episode('2026-11-19', 'origins'), episode('2026-11-18', 'origins'),
                   episode('2026-11-20', 'news')])
    def sweep(stamp):
        now = datetime.fromisoformat(stamp)
        with patch.object(drain, 'recover', return_value=[]):
            return drain.recover_due(state, now, CONFIG)
    evening = datetime.fromisoformat('2026-11-20T21:00:00-05:00') - reel_pacing.gap() + timedelta(minutes=1)
    sweep(evening.isoformat())
    assert [s['queue_id'] for s in state.sent] == ['2026-11-20-news']
    sweep((evening + timedelta(seconds=1)).isoformat())  # Dispatch lease covers eventual consistency.
    assert len(state.sent) == 1
    state.publish('2026-11-20-news', evening)
    sweep('2026-11-20T20:50:00-05:00')
    for day in ('2026-11-18', '2026-11-19'):
        assert state.records[f'/contents/reel-delivery-queue/{day}-origins.json']['not_before'] == '2026-11-21T09:00:00-05:00'
    sweep('2026-11-20T21:00:00-05:00')
    assert len(state.sent) == 1  # 21:00 is outside the window, not a third evening slot.
    sweep('2026-11-21T09:50:00-05:00')
    assert state.sent[-1]['queue_id'] == '2026-11-18-origins'  # No 13:30 lane gate.
    morning = datetime.fromisoformat('2026-11-21T09:50:00-05:00')
    state.publish('2026-11-18-origins', morning)
    next_due = morning + reel_pacing.gap()
    sweep((next_due - timedelta(seconds=1)).isoformat())
    assert len(state.sent) == 2
    sweep(next_due.isoformat())
    assert state.sent[-1]['queue_id'] == '2026-11-19-origins'
    state.publish('2026-11-19-origins', next_due)
    sweep('2026-11-21T16:00:00-05:00')
    assert len(state.sent) == 3


def test_review_held_queue_retries_after_reset_despite_manual_repair_runs():
    queued = episode('2026-11-20', 'origins')
    queued['dispatches'] = ['2026-11-22T09:02:14-05:00']
    state = State([queued])
    state.records['/contents/review-retry/2026-11-20-origins.json'] = {
        'not_before': '2026-11-22T11:52:53-05:00', 'reason': 'review_unavailable'}
    runs = {slot['workflow']: {'workflow_runs': []} for slot in CONFIG['slots']}
    origins_workflow = next(slot['workflow'] for slot in CONFIG['slots'] if slot['id'] == 'origins')
    runs[origins_workflow] = {'workflow_runs': [
        {'status': 'completed', 'head_branch': 'main'} for _ in range(4)]}
    now = datetime.fromisoformat('2026-11-22T13:50:00-05:00')
    statuses = drain.recover_queue(state, now, CONFIG, workflow_runs=runs)
    assert statuses[0]['status'] == 'queued_episode_dispatched'
    assert state.sent == [{'publish': 'true', 'queue_id': queued['id']}]
    saved = state.records['/contents/reel-delivery-queue/2026-11-20-origins.json']
    assert len(saved['dispatches']) == 2
    saved['dispatches'].append('2026-11-22T14:00:00-05:00')
    saved.pop('lease_until')
    statuses = drain.recover_queue(state, datetime.fromisoformat('2026-11-22T14:10:00-05:00'),
                                   CONFIG, workflow_runs=runs)
    assert statuses[0]['status'] == 'queued_daily_budget_retained'
    assert len(state.sent) == 1


def test_stale_news_expires_even_outside_window_and_evergreen_does_not():
    old_news = episode('2026-11-19', 'news')
    state = State([old_news, episode('2026-11-18', 'origins'), episode('2026-11-20', 'tech_files')])
    now = datetime.fromisoformat('2026-11-21T03:00:00-05:00')
    statuses = drain.recover_queue(state, now, CONFIG)
    assert any(s['status'] == 'expired' for s in statuses)
    expired = state.records['/contents/reel-delivery-queue/2026-11-19-news.json']
    assert expired['state'] == 'expired' and expired['reason'] == 'stale_news'
    assert all(r['state'] == 'queued' for r in state.records.values() if r.get('slot') != 'news')
    assert not state.sent
    assert not any(s['status'] == 'expired' for s in drain.recover_queue(state, now, CONFIG))


def test_worker_refuses_stale_news_after_a_delayed_queue_dispatch(monkeypatch):
    now = datetime.fromisoformat('2026-11-21T12:30:00-05:00')
    queued = episode('2026-11-20', 'news')
    store = Mock(read=Mock(return_value=(queued, 'sha')))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    monkeypatch.setattr(delivery_queue, 'datetime', Mock(now=Mock(return_value=now)))
    with pytest.raises(DeliveryExpired):
        delivery_queue.request('token', queued['id'])
    assert store.write.call_args.args[0]['state'] == 'expired'
    from tools.evening_publish import publication_guard
    with pytest.raises(DeliveryExpired):
        publication_guard(queued['date'], now=now, edition='daily_news', replay=True, queue_record=queued)
    evergreen = episode('2026-10-01', 'origins')
    publication_guard(evergreen['date'], now=now, edition='tech_backup', replay=True, queue_record=evergreen)
    current_news = episode('2026-11-21', 'news')
    publication_guard(current_news['date'], now=now, edition='daily_news', queue_record=current_news)


def test_worker_keeps_yesterdays_news_until_noon(monkeypatch):
    now = datetime.fromisoformat('2026-11-21T09:50:00-05:00')
    queued = episode('2026-11-20', 'news')
    store = Mock(read=Mock(return_value=(queued, 'sha')))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr(delivery_queue, 'datetime', clock)
    assert delivery_queue.request('token', queued['id']) == queued
    store.write.assert_not_called()


def test_prepared_producer_enqueues_even_when_publication_clock_is_free(tmp_path, monkeypatch):
    (tmp_path / 'script.json').write_text('{"narration":"Verified reporting"}')
    store = Mock(read=Mock(return_value=(None, None)))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    with patch.object(reel_pacing, 'ready_at', return_value=None):
        result = delivery_queue.defer(tmp_path, 'tech_files', '2026-11-20', 'token',
            now=datetime.fromisoformat('2026-11-20T10:00:00-05:00'), enqueue=True)
    assert result['queued'] and not result['published']
    assert store.write.call_args.args[0]['reason'] == 'ready_for_delivery'


@pytest.mark.parametrize('result,prefix', [
    ({'published': True, 'instagram_reel_media_id': '42'}, 'PUBLISHED'),
    ({'queued': True, 'queue_id': '2026-11-20-origins'}, 'QUEUED'),
    ({'skipped': True, 'reason': 'already_published'}, 'SKIPPED already_published'),
    ({'ok': True}, 'SKIPPED no_publication'),
])
def test_run_summary_distinguishes_delivery_from_green_queue(result, prefix, tmp_path, monkeypatch, capsys):
    summary = tmp_path / 'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    assert report(lambda: result, 'origins') == result
    assert capsys.readouterr().out.startswith(prefix)
    assert summary.read_text().strip().startswith(prefix)
    assert '## Shipped below bar' in summary.read_text()


def test_expiry_is_skipped_but_real_failure_stays_failed(tmp_path, monkeypatch):
    summary = tmp_path / 'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    def stale():
        raise DeliveryExpired('stale_news 2026-11-19-news')
    assert report(stale, 'news')['skipped']
    def broken():
        raise RuntimeError('provider unavailable')
    with pytest.raises(RuntimeError):
        report(broken, 'news')
    assert 'SKIPPED stale_news' in summary.read_text() and 'FAILED' in summary.read_text()


def test_watchdog_white_files_acknowledges_only_the_bound_receipt():
    day = "2026-12-11"
    queued = {**episode(day, "tech_files"), "format": "tech-files-white-card-v1", "binding": {"video_sha256": "x"}}
    state = State([queued])
    lane = next(slot for slot in CONFIG["slots"] if slot["id"] == "tech_files")
    receipt_path = f"/contents/{lane['ledger']}/{day}.json"
    state.records[receipt_path] = {"state": "published", "instagram_reel_media_id": "receipt",
                                   "files_queue_id": queued["id"], "files_binding": {"video_sha256": "wrong"}}
    now = datetime.fromisoformat(f"{day}T13:00:00-05:00")
    assert drain.recover_queue(state, now, CONFIG)[0]["status"] == "queued_publication_uncertain"
    assert not state.sent
    state.records[receipt_path]["files_binding"] = queued["binding"]
    assert drain.recover_queue(state, now, CONFIG)[0]["status"] == "published"
    assert not state.sent
