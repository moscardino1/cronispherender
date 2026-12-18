"""Shared queue ordering and expiry rules; no provider or network dependencies."""
from datetime import date, datetime, timedelta

from tools.publishing_window import NEWS_SLOTS, TZ, in_window, next_window

FRESH_SLOTS = NEWS_SLOTS | {"tech_files"}
NEWS_FRESHNESS_CARRY = timedelta(hours=12)

NEWS_GRACE_HOUR = 12
FOOTAGE_METADATA_HOLD = "footage_metadata_no_match"
FOOTAGE_REVIEW_HOLD = "footage_review_provider_unavailable"
WHITE_REPAIR_RUNNING = "held_white_story_repair_running"
WHITE_REPAIR_FAILED = "held_white_story_repair_failed"
WHITE_REPAIR_ORIGINAL = "held_flawed_white_story_export"
MAX_WHITE_REPAIR_ATTEMPTS = 3


def pending_review_retry(record, now):
    """Return the stored retry deadline while new draft work is on hold."""
    due = record.get("not_before")
    return due if due and datetime.fromisoformat(due) > now else None


def footage_retry_at(record, now, reset_at=None):
    """Schedule a bounded retry only while this story can still be delivered."""
    reset = datetime.fromtimestamp(reset_at, TZ) + timedelta(minutes=5) if reset_at else now
    due = max(now + timedelta(minutes=20), reset)
    if not in_window(due):
        due = next_window(due)
    return None if stale_news(record, due) else due



class DeliveryExpired(ValueError):
    """A stale queued news episode must not enter production or publication."""


def stale_news(record, now):
    if record.get('slot') not in FRESH_SLOTS:
        return False
    raw = record.get('date')
    try:
        if not isinstance(raw, str):
            return True
        day = date.fromisoformat(raw)
        if day.isoformat() != raw:
            return True
    except ValueError:
        return True
    local = now.astimezone(TZ)
    today = local.date()
    if day == today:
        return False
    return not (day == today - timedelta(days=1) and local.hour < NEWS_GRACE_HOUR)


def expired_record(record, now):
    result = {**record, "state": "expired", "reason": "stale_news",
              "expired_at": now.isoformat()}
    result.pop("lease_until", None)
    return result


def queue_priority(record, now):
    if record.get("slot") in FRESH_SLOTS and not stale_news(record, now):
        return (0, -date.fromisoformat(record['date']).toordinal(), record.get('id', ''))
    return (1, record.get("date", ""), record.get("id", ""))
