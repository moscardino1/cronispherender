"""Durable cooldowns for unfinished review work, separate from approved delivery."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import json
import os

from tools.tech_history_state import HistoryLedger
from tools.publishing_window import TZ, next_window

_resets = {}


class ReviewRetryState(HistoryLedger):
    def read_path(self, path):
        response = self._request("GET", path, allowed=(200, 404), params={"ref": self.branch})
        if response.status_code == 404:
            return {}, None
        data = response.json()
        return json.loads(base64.b64decode(data["content"])), data["sha"]

    def write_path(self, path, record, sha):
        self._ensure_branch()
        body = {"message": "Review retry cooldown", "branch": self.branch,
                "content": base64.b64encode(json.dumps(record).encode()).decode()}
        if sha:
            body["sha"] = sha
        self._request("PUT", path, allowed=(200, 201), json=body)


def _store(token=None):
    token = token or os.getenv("GITHUB_TOKEN", "")
    return ReviewRetryState(token) if token and os.getenv("GITHUB_REPOSITORY") else None


def draft_retry(day, slot, token, now):
    """Read the recovery hold without changing it or consuming a retry."""
    store = _store(token)
    if store is None:
        return None, None
    from tools.reel_delivery_policy import pending_review_retry

    record, _ = store.read_path(f"/contents/review-retry/{day}-{slot}.json")
    due = pending_review_retry(record, now)
    if due:
        return {"date": day, "skipped": True, "reason": "review_retry_wait", "not_before": due}, None
    return None, record.get("unfilmable_story")


def provider_reset(provider, token=None):
    if provider in _resets:
        return _resets[provider]
    store = _store(token)
    if not store:
        return 0.0
    try:
        record, _ = store.read_path("/contents/review-quota/current.json")
        _resets.update({key: float(record.get(key, 0) or 0) for key in ("groq", "openrouter", "groq_text", "openrouter_text")})
        return _resets[provider]
    except (RuntimeError, ValueError, OSError):
        return 0.0


def remember_provider(provider, reset, token=None):
    store = _store(token)
    if not store or reset <= datetime.now(timezone.utc).timestamp():
        return
    _resets[provider] = float(reset)
    path = "/contents/review-quota/current.json"
    try:
        record, sha = store.read_path(path)
        record[provider] = max(float(record.get(provider, 0) or 0), float(reset))
        store.write_path(path, record, sha)
    except (RuntimeError, ValueError, OSError):
        pass


def record_unavailable(day, slot, token=None, now=None, error=None):
    """Hold a failed checkpoint; never create an approved delivery record."""
    store = _store(token)
    if not store:
        return None
    now = now or datetime.now(TZ)
    path = f"/contents/review-retry/{day}-{slot}.json"
    record, sha = store.read_path(path)
    today = now.astimezone(TZ).date().isoformat()
    count = record.get("defers", 0) + 1 if record.get("count_date") == today else 1
    provider = getattr(error, 'provider', None)
    reset_at = getattr(error, 'reset_at', None)
    from tools.openrouter_client import FootageReviewUnavailable, ProvidersUnavailable
    from tools.white_footage import FootageMetadataNoMatch
    if isinstance(error, ProvidersUnavailable):
        resets = [reset_at] if reset_at else []
    else:
        resets = [reset_at or provider_reset(provider, token)] if provider in {'groq', 'openrouter'} else [provider_reset(provider, token) for provider in ("groq", "openrouter")]
    future = [r for r in resets if r > now.timestamp()]
    if isinstance(error, (FootageReviewUnavailable, FootageMetadataNoMatch)):
        from tools.reel_delivery_policy import FOOTAGE_METADATA_HOLD, FOOTAGE_REVIEW_HOLD, footage_retry_at
        due = footage_retry_at({"slot": slot, "date": day}, now, min(future) if future else None) if count <= 2 else None
        reason = FOOTAGE_METADATA_HOLD if isinstance(error, FootageMetadataNoMatch) else FOOTAGE_REVIEW_HOLD
        if isinstance(error, FootageMetadataNoMatch) and error.reason != FOOTAGE_METADATA_HOLD:
            record["footage_detail"] = error.reason
            # A blind retry cannot improve an exhausted shot plan. Only a fresh
            # automatic story may use the remaining same-day recovery opportunity.
            alternate = getattr(error, "unfilmable_story", None)
            if (alternate and due and due.astimezone(TZ).date().isoformat() == day
                    and not record.get("unfilmable_story")):
                record["unfilmable_story"] = alternate
                print(f"TECH_MEME {day}-{slot} reason={error.reason} "
                      f"next=select_different_story not_before={due.isoformat()}", flush=True)
            else:
                due = None
        else:
            record.pop("footage_detail", None)
        record["retry_exhausted"] = due is None
        due = due or now + timedelta(days=2)
    elif isinstance(error, ProvidersUnavailable):
        if count <= 2:
            due = (datetime.fromtimestamp(min(future), TZ) + timedelta(minutes=5)
                   if future else now + timedelta(hours=2))
            reason = "provider_unavailable"
        else:
            tomorrow = now.astimezone(TZ).date() + timedelta(days=1)
            due = datetime.combine(tomorrow, next_window(now).timetz(), tzinfo=TZ)
            if future:
                due = max(due, datetime.fromtimestamp(min(future), TZ) + timedelta(minutes=5))
            reason = "review_unavailable_daily_limit"
        record["provider_statuses"] = error.statuses
        if slot == "tech_drawn" and (os.getenv("GITHUB_EVENT_NAME") == "schedule"
                                    or os.getenv("RECOVER_DRAWN") == "true") and not any(
                os.getenv(name) for name in ("TECH_DRAWN_TOPIC_ID", "DELIVERY_QUEUE_ID", "REUSE_DRAWN_RUN_ID")):
            record["weekly_source_run"] = os.getenv("GITHUB_RUN_ID")
        else:
            record.pop("weekly_source_run", None)
        record.pop("provider", None)
        record.pop("modality", None)
    elif future:
        due = datetime.fromtimestamp(min(future), TZ) + timedelta(minutes=5)
        reason = "review_quota"
    elif count <= 2:
        due = now + timedelta(hours=2)
        reason = "review_unavailable"
    else:
        tomorrow = now.astimezone(TZ).date() + timedelta(days=1)
        due = datetime.combine(tomorrow, next_window(now).timetz(), tzinfo=TZ)
        reason = "review_unavailable_daily_limit"
    record.update(id=f"{day}-{slot}", count_date=today, defers=count,
                  not_before=due.isoformat(), reason=reason)
    if not isinstance(error, ProvidersUnavailable):
        record.pop("provider_statuses", None)
    if provider:
        record.update(provider=provider, modality=getattr(error, 'modality', None))
    store.write_path(path, record, sha)
    return record


def clear_unavailable(day, slot, token=None):
    store = _store(token)
    if not store:
        return
    path = f"/contents/review-retry/{day}-{slot}.json"
    record, sha = store.read_path(path)
    if record:
        record.pop("unfilmable_story", None)
        record.update(not_before=datetime.now(TZ).isoformat(), reason="review_recovered", defers=0, retry_exhausted=False)
        store.write_path(path, record, sha)


def deterministic_class(exc):
    from tools.openrouter_client import ReviewUnavailable, DailyFreeQuotaExhausted
    from tools.tech_video_review import VisualPlanRejected, MissingVideoProvenance
    from tools.evening_script import EditorialRejected, VisualMetadataUnavailable
    if isinstance(exc, (ReviewUnavailable, DailyFreeQuotaExhausted)):
        return None
    if isinstance(exc, (VisualPlanRejected, MissingVideoProvenance, VisualMetadataUnavailable)):
        return 'visual'
    if isinstance(exc, EditorialRejected):
        return 'writer'
    if type(exc) is RuntimeError:
        if str(exc).startswith('Scene visual metadata could not be repaired'):
            return 'visual'
        if str(exc).startswith('Automatic editorial revision exhausted'):
            return 'writer'
    return None


def record_deterministic(day, slot, exc, token=None):
    kind = deterministic_class(exc)
    code_sha = os.getenv('GITHUB_SHA', '')
    store = _store(token)
    if not kind or not code_sha or not store:
        return None
    path = f'/contents/det-failure/{day}-{slot}.json'
    record, sha = store.read_path(path)
    attempts = int(record.get('attempts', 0)) + 1 if record.get('code_sha') == code_sha else 1
    result = {'code_sha': code_sha, 'class': kind, 'error': type(exc).__name__,
              'attempts': attempts, 'failed_at': datetime.now(timezone.utc).isoformat()}
    store.write_path(path, result, sha)
    return result


def clear_deterministic(day, slot, token=None):
    store = _store(token)
    if not store:
        return
    path = f'/contents/det-failure/{day}-{slot}.json'
    record, sha = store.read_path(path)
    if record:
        store.write_path(path, {**record, 'attempts': 0}, sha)
