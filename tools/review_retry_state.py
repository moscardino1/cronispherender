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


def provider_reset(provider, token=None):
    if provider in _resets:
        return _resets[provider]
    store = _store(token)
    if not store:
        return 0.0
    try:
        record, _ = store.read_path("/contents/review-quota/current.json")
        _resets.update({key: float(record.get(key, 0) or 0) for key in ("groq", "openrouter")})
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
    resets = [reset_at or provider_reset(provider, token)] if provider in {'groq', 'openrouter'} else [provider_reset(provider, token) for provider in ("groq", "openrouter")]
    future = [r for r in resets if r > now.timestamp()]
    if future:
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
        record.update(not_before=datetime.now(TZ).isoformat(), reason="review_recovered", defers=0)
        store.write_path(path, record, sha)
