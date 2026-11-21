"""Shared queue ordering and expiry rules; no provider or network dependencies."""
from tools.publishing_window import TZ


class DeliveryExpired(ValueError):
    """A stale queued news episode must not enter production or publication."""


def stale_news(record, now):
    return record.get("slot") == "news" and record.get("date") != now.astimezone(TZ).date().isoformat()


def expired_record(record, now):
    result = {**record, "state": "expired", "reason": "stale_news",
              "expired_at": now.isoformat()}
    result.pop("lease_until", None)
    return result


def queue_priority(record, now):
    fresh_news = record.get("slot") == "news" and not stale_news(record, now)
    return (0 if fresh_news else 1, record.get("date", ""), record.get("id", ""))
