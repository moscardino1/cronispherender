"""The single Eastern publishing-window definition (stdlib only)."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Toronto")
START, CUTOFF = time(9), time(21)
NEWS_SLOTS = frozenset({"news", "hot"})


def slot_for(edition, news_slot="news"):
    if news_slot not in NEWS_SLOTS or (news_slot == "hot" and edition not in {"after_close", "daily_news"}):
        raise ValueError("Invalid slot for this reel edition")
    return {"tech_files": "tech_files", "tech_backup": "origins"}.get(edition, news_slot)


def slot_time(slot):
    import json
    from pathlib import Path
    config = json.loads((Path(__file__).resolve().parents[1] / "editorial/reel_schedule.json").read_text())
    return time.fromisoformat(next(s["time"] for s in config["slots"] if s["id"] == slot))


class WindowClosedBeforePublish(RuntimeError):
    """No media_publish request was sent; safe to retain a deferred intent."""


def require_window():
    if not in_window():
        raise WindowClosedBeforePublish("Publishing window closed before media_publish; queue this episode")


def in_window(now=None):
    local = (now or datetime.now(TZ)).astimezone(TZ)
    return START <= local.time().replace(tzinfo=None) < CUTOFF


def next_window(now=None):
    local = (now or datetime.now(TZ)).astimezone(TZ)
    day = local.date() if local.time().replace(tzinfo=None) < START else local.date() + timedelta(days=1)
    return datetime.combine(day, START, tzinfo=TZ)
