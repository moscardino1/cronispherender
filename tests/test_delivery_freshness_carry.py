from datetime import datetime
import json
from unittest.mock import Mock, patch

import pytest

from tools import delivery_queue, reel_pacing
from tools.evening_publish import carried_now, validate_queued_source
from tools.reel_delivery_policy import queue_priority, stale_news


def dt(value):
    return datetime.fromisoformat(value)


def source(stamp='2026-11-28T01:12:07+00:00'):
    return {'published_at': stamp, 'edition': 'daily_news', 'newsroom': 'The Verge',
            'publisher': 'The Verge', 'url': 'https://www.theverge.com/test', 'author': 'Reporter',
            'title': 'Technology news', 'text': 'Technology ' * 100}


def queued(stamp='2026-11-30T01:03:30+00:00'):
    return {'state': 'queued', 'slot': 'news', 'gated_at': stamp}


def test_sunday_source_carried_but_not_past_twelve_hours():
    validate_queued_source(source(), '2026-11-29', queued(), now=dt('2026-11-30T01:12:57+00:00'))
    validate_queued_source(source(), '2026-11-29', queued(), now=dt('2026-11-30T13:02:30+00:00'))
    with pytest.raises(ValueError, match='stale'):
        validate_queued_source(source(), '2026-11-29', queued(), now=dt('2026-11-30T13:04:30+00:00'))
    with pytest.raises(ValueError, match='stale'):
        validate_queued_source(source(), '2026-11-29', queued(), now=dt('2026-11-30T13:30:00+00:00'))
    with pytest.raises(ValueError, match='stale'):
        validate_queued_source(source(), '2026-11-29', queued('2026-11-30T01:13:00+00:00'), now=dt('2026-11-30T01:14:00+00:00'))


@pytest.mark.parametrize('stamp', [None, 'garbage', 123, '2026-11-30T01:03:30', '2026-11-30T01:13:00+00:00'])
def test_invalid_gate_time_fails_closed(stamp):
    now = dt('2026-11-30T01:12:57+00:00')
    assert carried_now(queued(stamp), now) == now
    with pytest.raises(ValueError):
        validate_queued_source(source(), '2026-11-29', queued(stamp), now=now)


def test_missing_gate_wrong_lane_and_future_source():
    now = dt('2026-11-30T01:12:57+00:00')
    for record in (None, {'state': 'queued', 'slot': 'news'}, {**queued(), 'slot': 'tech_files'}):
        assert carried_now(record, now) == now
        with pytest.raises(ValueError):
            validate_queued_source(source(), '2026-11-29', record, now=now)
    with pytest.raises(ValueError):
        validate_queued_source(source('2026-11-30T01:13:00+00:00'), '2026-11-29', queued(), now=now)


@pytest.mark.parametrize('stamp', [None, 'garbage', '2026-11-28T01:12:07'])
def test_invalid_source_timestamp_is_rejected(stamp):
    with pytest.raises(ValueError, match='stale or from the future'):
        validate_queued_source(source(stamp), '2026-11-29', queued(), now=dt('2026-11-30T01:12:57+00:00'))


def test_weekday_24_hour_limit_is_carried():
    item = source('2026-11-29T18:00:00+00:00')
    gate = queued('2026-11-30T17:59:00+00:00')
    validate_queued_source(item, '2026-11-30', gate, now=dt('2026-11-30T18:05:00+00:00'))
    with pytest.raises(ValueError):
        validate_queued_source(item, '2026-11-30', gate, now=dt('2026-12-01T06:01:00+00:00'))


def test_queue_preserves_original_gate_on_update_supersede_and_retain(tmp_path, monkeypatch):
    saved = {'narration': 'same', 'sources': [{'url': 'x'}], 'date': '2026-11-30'}
    (tmp_path / 'script.json').write_text(json.dumps(saved))
    (tmp_path / 'video_quality.json').write_text(json.dumps({'render_run_id': 'one'}))
    store = Mock()
    records = []
    store.read.side_effect = lambda key: (records[-1], 'sha') if records else (None, None)
    store.write.side_effect = lambda record, *args: records.append(record.copy())
    monkeypatch.setattr(delivery_queue, 'DeliveryQueue', lambda token: store)
    now = dt('2026-11-30T10:00:00-05:00')
    gate = dt('2026-11-30T14:59:00+00:00')
    with patch.object(reel_pacing, 'ready_at', return_value=None):
        delivery_queue.defer(tmp_path, 'news', '2026-11-30', 'token', now=now, enqueue=True, gated_at=gate)
        (tmp_path / 'video_quality.json').write_text(json.dumps({'render_run_id': 'two'}))
        delivery_queue.defer(tmp_path, 'news', '2026-11-30', 'token', now=now, enqueue=True, gated_at=now)
    saved['delivery_queue_id'] = '2026-11-30-news'
    (tmp_path / 'script.json').write_text(json.dumps(saved))
    (tmp_path / 'video_quality.json').write_text(json.dumps({'render_run_id': 'three'}))
    delivery_queue.retain_validated_export(tmp_path, '2026-11-30-news', 'token')
    assert len(records) == 3
    assert all(record['gated_at'] == gate.isoformat() for record in records)


def test_november_30_news_survives_overnight_with_bound_gate():
    item = source('2026-11-30T18:00:00-05:00')
    gate = queued('2026-12-01T04:54:00+00:00')
    validate_queued_source(item, '2026-11-30', gate, now=dt('2026-12-01T14:00:00+00:00'))
    with pytest.raises(ValueError):
        validate_queued_source(item, '2026-11-30', None, now=dt('2026-12-01T14:00:00+00:00'))
    with pytest.raises(ValueError):
        validate_queued_source(item, '2026-11-30', gate, now=dt('2026-12-01T17:30:00+00:00'))


@pytest.mark.parametrize('day,local_time,expected', [
    ('2026-12-04', '12:48', True),
    ('2026-12-04', '12:00', True),
    ('2026-12-04', '11:59', False),
    ('2026-12-03', '11:59', True),
    ('2026-12-05', '12:48', False),
])
def test_tech_files_use_news_date_grace_and_priority(day, local_time, expected):
    record = {'slot': 'tech_files', 'date': day, 'id': f'{day}-tech_files'}
    now = dt(f'2026-12-05T{local_time}:00-05:00')
    assert stale_news(record, now) is expected
    assert queue_priority(record, now)[0] == (1 if expected else 0)


@pytest.mark.parametrize('slot', ['origins', 'tech_drawn', 'carousel'])
def test_old_evergreen_slots_do_not_expire(slot):
    record = {'slot': slot, 'date': '2026-12-01'}
    now = dt('2026-12-05T12:48:00-05:00')
    assert not stale_news(record, now)
    assert queue_priority(record, now)[0] == 1
