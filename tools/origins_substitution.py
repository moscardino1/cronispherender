"""Durable, create-only replacement of an unfilmable Wikipedia Origins seed."""
from datetime import date, datetime, timezone
import os

from tools.review_retry_state import ReviewRetryState
from tools.wikipedia_origins import START, load_pool

DIRECTORY = "/contents/origins-skip"
REASON = "repeated_scene_0_footage_rejection"
FAILURE_PREFIX = "Scene 0: no visually relevant licensed clip within the search budget"


class OriginsSubstitutions(ReviewRetryState):
    def __init__(self, token):
        super().__init__(token)
        if self.branch != "cronisphere-history-state":
            raise RuntimeError("Origins substitutions require the history state branch")


def _store(token):
    token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_CONTENT_LOG_TOKEN")
    return OriginsSubstitutions(token) if token else None


def _read(store, day):
    record, sha = store.read_path(f"{DIRECTORY}/{day}.json")
    if sha is None:
        return None
    if (not isinstance(record, dict) or record.get("date") != day
            or record.get("reason") != REASON or type(record.get("replacement_index")) is not int
            or not all(isinstance(record.get(key), str) and record[key] for key in
                       ("skipped_id", "replacement_id", "code_sha", "created_at"))
            or datetime.fromisoformat(record["created_at"].replace("Z", "+00:00")).utcoffset() is None):
        raise ValueError("Invalid Origins substitution")
    return record


def read(day, token=None):
    try:
        day = date.fromisoformat(day).isoformat()
        store = _store(token)
        return _read(store, day) if store else None
    except (RuntimeError, OSError, ValueError, KeyError, TypeError):
        print("::warning::origins substitution unreadable", flush=True)
        return None


def record(day, skipped_id, token=None):
    try:
        target = date.fromisoformat(day)
        day = target.isoformat()
        store = _store(token)
        sha = os.getenv("GITHUB_SHA")
        if not store or not sha:
            return None
        previous = _read(store, day)
        if previous:
            return previous
        pool = load_pool()
        index = (target - START).days
        if not 0 <= index < len(pool) or pool[index]["id"] != skipped_id:
            return None
        for path in (store._path(day), f"/contents/reel-delivery-queue/{day}-origins.json"):
            _, existing_sha = store.read_path(path)
            if existing_sha is not None:
                return None
        listing = store._request("GET", DIRECTORY, allowed=(200, 404), params={"ref": store.branch})
        count = 0 if listing.status_code == 404 else sum(
            item["type"] == "file" for item in listing.json())
        replacement = len(pool) - 1 - count
        if count >= 20 or replacement <= index + 60:
            return None
        result = {"date": day, "skipped_id": skipped_id,
                  "replacement_id": pool[replacement]["id"], "replacement_index": replacement,
                  "reason": REASON, "created_at": datetime.now(timezone.utc).isoformat(), "code_sha": sha}
        try:
            store.write_path(f"{DIRECTORY}/{day}.json", result, None)
        except RuntimeError as exc:
            if not str(exc).startswith(("History state HTTP 409;", "History state HTTP 422;")):
                raise
            return _read(store, day)
        return result
    except (RuntimeError, OSError, ValueError, KeyError, TypeError):
        print("::warning::origins substitution could not be recorded", flush=True)
        return None


def repeated_failure(day, token):
    sha = os.getenv("GITHUB_SHA")
    if not sha:
        return False
    try:
        store = _store(token)
        if store is None:
            return False
        failure, _ = store.read_path(f"/contents/det-failure/{day}-origins.json")
        return (failure.get("class") == "visual" and failure.get("code_sha") == sha
                and type(failure.get("attempts")) is int and failure["attempts"] >= 1)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError):
        print("::warning::origins prior failure unreadable", flush=True)
        return False
