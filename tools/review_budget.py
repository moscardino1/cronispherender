"""Best-effort durable per-lane OpenRouter usage, counted before each POST."""
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from tools.review_retry_state import _store

CONFIG = Path(__file__).resolve().parents[1] / 'editorial' / 'review_budget.json'
current_lane = ContextVar('review_lane', default=None)
_counts = ContextVar('review_lane_counts', default=None)


def config():
    return json.loads(CONFIG.read_text())


def start(lane):
    return current_lane.set(lane), _counts.set({})


def stop(tokens):
    current_lane.reset(tokens[0])
    _counts.reset(tokens[1])


def _day():
    return datetime.now(timezone.utc).date().isoformat()


def record_call():
    lane, counts = current_lane.get(), _counts.get()
    if lane and counts is not None:
        key = (_day(), lane)
        counts[key] = counts.get(key, 0) + 1


def remaining(lane):
    if not lane or lane not in config()['lane_share']:
        return None
    try:
        store = _store()
        if store is None:
            return None
        record, _ = store.read_path(f'/contents/review-budget/{_day()}.json')
        used = int(record.get('openrouter', {}).get(lane, 0))
        return max(0, config()['lane_share'][lane] - used - (_counts.get() or {}).get((_day(), lane), 0))
    except (RuntimeError, ValueError, TypeError, OSError, KeyError):
        return None


def require_lane_budget(lane, needed):
    available = remaining(lane)
    if available is not None and available < needed:
        from tools.openrouter_client import ReviewUnavailable
        now = datetime.now(timezone.utc)
        reset = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        raise ReviewUnavailable('Lane review budget spent', provider='openrouter', modality='vision', reset_at=reset.timestamp())


def flush():
    counts = _counts.get() or {}
    try:
        store = _store()
    except (RuntimeError, ValueError, OSError):
        store = None
    if not store:
        return
    for day in sorted({day for day, _ in counts}):
        path = f'/contents/review-budget/{day}.json'
        for attempt in range(3):
            try:
                record, sha = store.read_path(path)
                lanes = record.setdefault('openrouter', {})
                for (item_day, lane), count in counts.items():
                    if item_day == day:
                        lanes[lane] = int(lanes.get(lane, 0)) + count
                store.write_path(path, record, sha)
                break
            except (RuntimeError, ValueError, TypeError, OSError, KeyError):
                if attempt == 2:
                    print('::warning::Unable to persist review budget', flush=True)
