from datetime import datetime
import importlib.util
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest

from tools import delivery_queue, reel_pacing
from tools.reel_delivery_policy import DeliveryExpired, queue_priority, stale_news

TZ = ZoneInfo('America/Toronto')


def clock(value):
    return datetime.fromisoformat(value).replace(tzinfo=TZ)


def news(day='2026-11-30'):
    return {'id': day + '-news', 'slot': 'news', 'date': day, 'state': 'queued',
            'not_before': '2026-12-01T09:00:00-05:00', 'dispatches': []}


@pytest.mark.parametrize('stamp,expected', [
    ('2026-11-30T23:54:00', False), ('2026-12-01T00:13:00', False),
    ('2026-12-01T09:00:00', False), ('2026-12-01T11:59:59', False),
    ('2026-12-01T12:00:00', True), ('2026-12-01T12:00:01', True),
    ('2026-12-01T15:00:00', True), ('2026-12-02T01:00:00', True),
])
def test_news_grace_boundary(stamp, expected):
    assert stale_news(news(), clock(stamp)) is expected


@pytest.mark.parametrize('raw', ['', None, '2026-13-45', '11/30/2026', 20261130, '20261130'])
def test_invalid_date_is_stale(raw):
    assert stale_news(news(raw) if isinstance(raw, str) else {'slot': 'news', 'date': raw}, clock('2026-12-01T09:00:00'))


def test_future_non_news_and_dst():
    now = clock('2026-12-01T09:00:00')
    assert stale_news(news('2026-12-02'), now) and stale_news(news('2030-01-01'), now)
    assert not stale_news({'slot': 'origins', 'date': '2020-01-01'}, now)
    assert not stale_news(news('2026-03-08'), clock('2026-03-09T11:30:00'))
    assert stale_news(news('2026-03-08'), clock('2026-03-09T12:30:00'))
    assert not stale_news(news('2026-11-01'), clock('2026-11-02T11:30:00'))


def test_queue_priority_today_before_carry_and_old_order():
    now = clock('2026-12-01T08:00:00')
    today, carried = news('2026-12-01'), news()
    other = {'slot': 'origins', 'date': '2026-01-01', 'id': 'evergreen'}
    assert sorted([carried, other, today], key=lambda r: queue_priority(r, now)) == [today, carried, other]
    first, second = {**today, 'id': 'a'}, {**today, 'id': 'b'}
    assert sorted([second, first], key=lambda r: queue_priority(r, now)) == [first, second]


def test_request_preserves_then_delivers_then_expires(monkeypatch):
    saved = news()
    store = Mock(read=Mock(return_value=(saved, 'sha')))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    class FixedDatetime(datetime):
        value = clock('2026-12-01T00:13:00')
        @classmethod
        def now(cls, tz=None):
            return cls.value
    monkeypatch.setattr(delivery_queue, 'datetime', FixedDatetime)
    with pytest.raises(ValueError, match='not due yet'):
        delivery_queue.request('token', saved['id'])
    store.write.assert_not_called()
    FixedDatetime.value = clock('2026-12-01T09:00:00')
    assert delivery_queue.request('token', saved['id']) == saved
    FixedDatetime.value = clock('2026-12-01T12:30:00')
    with pytest.raises(DeliveryExpired):
        delivery_queue.request('token', saved['id'])
    assert store.write.call_args.args[0]['reason'] == 'stale_news'


def fixtures():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('queue_grace_fixture', root / 'tests/test_reel_queue_drain.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_watchdog_preserves_dispatches_and_expires():
    module = fixtures()
    for stamp, expected in [('2026-12-01T00:13:00', 'outside_publishing_window'),
                            ('2026-12-01T09:00:00', 'queued_episode_dispatched'),
                            ('2026-12-01T12:30:00', 'expired')]:
        saved = news()
        state = module.State([saved])
        result = module.drain.recover_queue(state, clock(stamp), module.CONFIG)
        assert result[0]['status'] == expected
        stored = state.records['/contents/reel-delivery-queue/2026-11-30-news.json']
        assert stored['state'] == ('expired' if expected == 'expired' else 'queued')
        assert len(state.sent) == (1 if expected == 'queued_episode_dispatched' else 0)


def test_today_not_due_does_not_block_eligible_carried_item():
    module = fixtures()
    today, carried = news('2026-12-01'), news()
    today['not_before'] = '2026-12-01T11:00:00-05:00'
    state = module.State([today, carried])
    result = module.drain.recover_queue(state, clock('2026-12-01T09:30:00'), module.CONFIG)
    assert result[0]['status'] == 'queued_not_due'
    assert result[1]['status'] == 'queued_episode_dispatched'
    assert state.sent[0]['queue_id'] == carried['id']


def test_defer_yesterday_retained_future_skipped(tmp_path, monkeypatch):
    (tmp_path / 'script.json').write_text('{"narration":"verified"}')
    store = Mock(read=Mock(return_value=(None, None)))
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    now = clock('2026-12-01T00:13:00')
    with patch.object(reel_pacing, 'ready_at', return_value=None):
        result = delivery_queue.defer(tmp_path, 'news', '2026-11-30', 'token', now=now, enqueue=True)
    assert result['queued']
    future = delivery_queue.defer(tmp_path, 'news', '2026-12-02', 'token', now=now)
    assert future['reason'] == 'stale_news'
