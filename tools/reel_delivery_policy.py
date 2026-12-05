"""Shared queue ordering and expiry rules; no provider or network dependencies."""
from datetime import date, timedelta

from tools.publishing_window import NEWS_SLOTS, TZ

FRESH_SLOTS = NEWS_SLOTS | {"tech_files"}
NEWS_FRESHNESS_CARRY = timedelta(hours=12)

NEWS_GRACE_HOUR = 12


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
