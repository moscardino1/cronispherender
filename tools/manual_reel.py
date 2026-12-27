"""The on-demand White Story contract shared by Actions and the receiver."""
from datetime import date, datetime, time, timedelta
from hmac import compare_digest
import os
import re

from tools.publishing_window import TZ, in_window, next_window, slot_for
from tools.us_equity_close import session_close

VERSION = "manual-white-reel-v1"
YESTERDAY_FALLBACK = "fresh_hot_yesterday_v1"
PUBLISH_ENABLED = False  # Preview rollout. Legacy jobs still own production.
HEADER = "X-Cronisphere-Manual-Reel"
AUTH = "X-Cronisphere-Manual-Reel-Secret"
WORKFLOW = ".github/workflows/run-one-reel.yml"
SERIES = {
    "Hot News": ("hot", "daily_news"),
    "Tech Files": ("tech_files", "tech_files"),
    "Daily Brief / After the Close": ("news", "after_close"),
}


class Held(RuntimeError):
    def __init__(self, reason, not_before=None):
        super().__init__(reason)
        self.reason = reason
        self.not_before = not_before.isoformat() if not_before else None


def enabled():
    return PUBLISH_ENABLED and os.getenv("MANUAL_REEL_ONLY") == "1"


def receiver_authorized(value):
    secret = os.getenv("MANUAL_REEL_RECEIVER_SECRET", "")
    return bool(secret and value and compare_digest(secret.encode(), value.encode()))


def use_after_close(now):
    local = now.astimezone(TZ)
    close = session_close(local.date())
    return close is not None and local.time() >= close


def require_date(day, edition, now=None):
    now = (now or datetime.now(TZ)).astimezone(TZ)
    if day != now.date().isoformat():
        raise ValueError("A manual Reel requires today's Toronto editorial date")
    if edition == "after_close" and not use_after_close(now):
        raise ValueError("After the Close requires today's completed US equity session")


def has_today_reporting(sources, day):
    return any(datetime.fromisoformat(source["published_at"]).astimezone(TZ).date().isoformat() == day
               for source in sources)


def previous_day_reporting(sources, day):
    yesterday = date.fromisoformat(day) - timedelta(days=1)
    try:
        return bool(sources) and all(datetime.fromisoformat(source["published_at"]).astimezone(TZ).date() == yesterday
                                     for source in sources)
    except (KeyError, TypeError, ValueError):
        return False


def require_format(artifact, *, publish=False):
    from tools import white_spoken, white_story
    from tools.nautico_music import MISSING, valid_pick
    from tools.scheduled_photo_card import planned

    script, quality = artifact["script"], artifact["quality"]
    if (script.get("manual_reel") != VERSION or script.get("presentation") != white_story.FORMAT
            or script.get("white_spoken") != white_spoken.VERSION or not planned(script)
            or script.get("white_story_meme_hold") != white_story.EXTENDED_MEME_HOLD):
        raise ValueError("Export lacks the current manual White Story contract. Start an explicit fresh build.")
    fallback = script.get("fresh_hot_source_window")
    if fallback not in (None, YESTERDAY_FALLBACK):
        raise ValueError("Unknown Fresh Hot source window")
    if fallback:
        from tools.white_story import HOT_MEME
        if (script.get("one_button_hot") != HOT_MEME or script.get("slot") != "hot"
                or script.get("edition") != "daily_news"
                or not previous_day_reporting(script["sources"], script["date"])):
            raise Held("fresh_hot_previous_day_sources_unverified")
    elif script["edition"] != "tech_files" and not has_today_reporting(script["sources"], script["date"]):
        raise Held("no_reporting_from_today")
    if script["edition"] == "daily_news" and not use_after_close(datetime.now(TZ)) and re.search(
            r"\b(?:today['’]s (?:market |trading )?close|(?:markets?|stocks?|shares|wall street) closed today)\b",
            script["narration"], re.I):
        raise Held("current_market_close_not_completed")
    music = script.get("nautico_music")
    if quality.get("nautico_music") != music or (music != MISSING and not valid_pick(music)):
        raise ValueError("Export lacks exact Nautico music provenance")
    if publish and script.get("locked_preview"):
        raise Held("locked_preview_is_not_publishable")
    if publish and music == MISSING:
        raise Held("MUSIC_NOT_APPLIED")


def ledger_preflight(token, day, slot, *, inspect_dispatch=None, fresh_hot=False):
    """Treat older queue entries as evidence and require reconciliation before reuse."""
    from tools.delivery_queue import DeliveryQueue
    from tools.evening_publish import ledger_for
    from tools.run_evening_briefing_job import PEER_LANES

    before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    receipts = []
    queue = DeliveryQueue(token)
    for edition, news_slot in PEER_LANES:
        lane = slot_for(edition, news_slot)
        ledger = ledger_for(edition, token, slot=news_slot)
        from tools.evening_publish import FreshRunLedger, HotLedger
        if fresh_hot and isinstance(ledger, FreshRunLedger):
            ledger = HotLedger(token)
        for stamp in (day, before):
            dispatch_checked = False
            queued, queue_sha = queue.read(f"{stamp}-{lane}")
            if fresh_hot and stamp == "2026-12-23" and lane == "news" and queued:
                from tools.dec23_unknown_fence import BINDING

                record, intent_sha = ledger.read(stamp)
                # Only the exact known legacy pair can be ignored as a delivery
                # reservation. Its story is still excluded by the candidate gate.
                if (queue_sha == BINDING["queue"]["git_blob_sha1"]
                        and intent_sha == BINDING["intent"]["git_blob_sha1"]
                        and queued.get("state") == "queued"
                        and record and record.get("state") == "publishing"):
                    continue
            # Rows visited here are historical evidence, not the candidate
            # currently being sent. Their lease, dispatch, and intent rules
            # below remain authoritative. The new-candidate fence runs at
            # submit and again at the final provider boundary.
            if queued and queued.get("state") == "queued" and (queued.get("dispatches") or queued.get("lease_until")):
                if inspect_dispatch:
                    record, _ = ledger.read(stamp)
                    dispatch_checked = inspect_dispatch(record, stamp, lane) is True
                if not dispatch_checked:
                    raise Held(f"legacy_dispatch_requires_reconciliation_{stamp}-{lane}")
            if queued and stamp == day and lane == slot:
                raise Held("legacy_queue_retained_for_reconciliation")
            record, _ = ledger.read(stamp)
            if not record:
                continue
            if record.get("state") == "publishing" and not dispatch_checked:
                raise Held(f"uncertain_intent_{stamp}-{lane}")
            if stamp == day and record.get("state") == "published":
                receipts.append(record)
    return receipts


def check_account(now, saved, *, durable=(), media=None, enforce_time=True, enforce_cap=True):
    """Use actual Instagram receipts for direct posts as well as pipeline sends."""
    from tools.daily_news_sources import repeated_story
    from tools.instagram_graph import recent_reel_receipts
    from tools.reel_pacing import gap

    if enforce_time and not in_window(now):
        raise Held("outside_publishing_window", next_window(now))
    start = datetime.combine(now.date(), time.min, tzinfo=TZ)
    media = recent_reel_receipts(min(now - gap(), start - timedelta(days=2))) if media is None else media
    today = {row["id"] for row in media if row["timestamp"].astimezone(TZ).date() == now.date()}
    day = now.date().isoformat()
    today.update(row["instagram_reel_media_id"] for row in durable
                 if row.get("instagram_reel_media_id") and row.get("date", day) == day)
    from tools.reel_cadence import PILOT

    if enforce_cap and len(today) >= PILOT.cap:
        raise Held("three_Reels_already_confirmed")
    stories = [{"title": row["caption"].splitlines()[0], "narration": row["caption"]}
               for row in media if row.get("caption", "").strip()]
    if any(repeated_story(source, [*durable, *stories]) for source in saved["sources"]):
        raise Held("development_already_published")
    next_at = max((row["timestamp"] + gap() for row in media), default=now)
    if enforce_time and next_at > now:
        raise Held("minimum_publish_gap", next_at if in_window(next_at) else next_window(next_at))
