"""Collect idempotent 24-hour and 7-day Instagram performance snapshots."""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests
from dotenv import load_dotenv

HISTORY_PATH = Path("data/post_history.json")
STORE_PATH = Path("data/instagram_insights.json")
ANALYTICS_DIR = Path("output/analytics")
WINDOWS = (("24h", timedelta(hours=24)), ("7d", timedelta(days=7)))
INSIGHT_METRICS = ("reach", "views", "saved", "shares", "total_interactions", "follows", "profile_activity")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _github_settings(path: str) -> tuple[str, str, str, str] | None:
    token = os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
    repo = (os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")).strip()
    branch = os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main").strip()
    if not token or not repo or not branch:
        return None
    return token, repo, branch, path


def _github_read(path: str) -> tuple[dict[str, Any], str | None]:
    settings = _github_settings(path)
    if not settings:
        return {}, None
    token, repo, branch, remote_path = settings
    response = requests.get(
        f"https://api.github.com/repos/{repo}/contents/{remote_path}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        params={"ref": branch}, timeout=(5, 20),
    )
    if response.status_code == 404:
        return {}, None
    response.raise_for_status()
    payload = response.json()
    decoded = base64.b64decode(str(payload.get("content") or "").encode("ascii"), validate=False)
    parsed = json.loads(decoded.decode("utf-8"))
    return (parsed if isinstance(parsed, dict) else {}), payload.get("sha")


def _load_remote_first(path: Path) -> dict[str, Any]:
    try:
        remote, _ = _github_read(path.as_posix())
        if remote:
            return remote
    except (requests.RequestException, RuntimeError, ValueError, json.JSONDecodeError):
        pass
    return _read_json(path)


def _merge_store(remote: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    snapshots: dict[tuple[str, str], dict[str, Any]] = {}
    accounts: dict[str, dict[str, Any]] = {}
    for source in (remote, local):
        for item in source.get("media_snapshots", []) if isinstance(source.get("media_snapshots"), list) else []:
            if isinstance(item, dict) and item.get("media_id") and item.get("window"):
                snapshots[(str(item["media_id"]), str(item["window"]))] = item
        for item in source.get("account_snapshots", []) if isinstance(source.get("account_snapshots"), list) else []:
            if isinstance(item, dict) and item.get("captured_at"):
                accounts[str(item["captured_at"])[:10]] = item
    return {
        "schema_version": 1,
        "updated_at": local.get("updated_at") or remote.get("updated_at"),
        "account_snapshots": sorted(accounts.values(), key=lambda row: str(row.get("captured_at"))),
        "media_snapshots": sorted(snapshots.values(), key=lambda row: (str(row.get("published_at")), str(row.get("media_id")), str(row.get("window")))),
    }


def _save_store(store: dict[str, Any]) -> dict[str, Any]:
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    persistence: dict[str, Any] = {"attempted": False, "github_persisted": False, "error": None}
    settings = _github_settings(STORE_PATH.as_posix())
    if settings:
        persistence["attempted"] = True
        token, repo, branch, path = settings
        try:
            remote, sha = _github_read(path)
            store = _merge_store(remote, store)
            body = json.dumps(store, ensure_ascii=False, indent=2) + "\n"
            payload: dict[str, Any] = {"message": "Update Instagram insights snapshots", "content": base64.b64encode(body.encode()).decode(), "branch": branch}
            if sha:
                payload["sha"] = sha
            response = requests.put(
                f"https://api.github.com/repos/{repo}/contents/{path}",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
                json=payload, timeout=(5, 25),
            )
            response.raise_for_status()
            persistence["github_persisted"] = True
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            persistence["error"] = str(exc)
            print(f"⚠️ GitHub persistence failed; keeping local copy only: {exc}", flush=True)
    temp = STORE_PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(STORE_PATH)
    return persistence


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _published_posts(history: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for post in history.get("posts", []) if isinstance(history.get("posts"), list) else []:
        publish = post.get("publish") if isinstance(post, dict) and isinstance(post.get("publish"), dict) else {}
        media_id = str(publish.get("instagram_media_id") or "").strip()
        published_at = _parse_time(publish.get("published_at"))
        if media_id and published_at:
            result.append({"media_id": media_id, "published_at": published_at, "slot": post.get("slot"), "topic": post.get("topic"), "run_id": post.get("id"), "editorial_format": post.get("editorial_format")})
    return result


class GraphClient:
    def __init__(self) -> None:
        self.token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
        self.account_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
        self.version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
        if not self.token or not self.account_id:
            raise RuntimeError("Instagram credentials are missing")

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        response = requests.get(f"https://graph.facebook.com/{self.version}/{path}", headers={"Authorization": f"Bearer {self.token}"}, params=params, timeout=(5, 30))
        payload = response.json()
        if response.status_code >= 400 or "error" in payload:
            error = payload.get("error") or {}
            raise RuntimeError(f"Instagram read failed: HTTP {response.status_code}, code {error.get('code')}")
        return payload

    def account(self) -> dict[str, Any]:
        return self._get(self.account_id, {"fields": "username,followers_count,media_count"})

    def media(self, media_id: str) -> dict[str, Any]:
        return self._get(media_id, {"fields": "id,timestamp,permalink,media_type,like_count,comments_count"})

    def insights(self, media_id: str) -> tuple[dict[str, Any], list[str]]:
        values: dict[str, Any] = {}
        unavailable: list[str] = []
        try:
            data = self._get(f"{media_id}/insights", {"metric": ",".join(INSIGHT_METRICS)}).get("data", [])
            for row in data:
                if isinstance(row, dict) and row.get("name"):
                    values[str(row["name"])] = _metric_value(row)
            unavailable.extend(metric for metric in INSIGHT_METRICS if metric not in values)
            return values, unavailable
        except RuntimeError:
            pass
        for metric in INSIGHT_METRICS:
            try:
                data = self._get(f"{media_id}/insights", {"metric": metric}).get("data", [])
                if data:
                    values[metric] = _metric_value(data[0])
                else:
                    unavailable.append(metric)
            except RuntimeError:
                unavailable.append(metric)
        return values, unavailable


def _metric_value(row: dict[str, Any]) -> Any:
    values = row.get("values")
    if isinstance(values, list) and values and isinstance(values[-1], dict):
        return values[-1].get("value")
    return row.get("value")


def collect(*, now: datetime | None = None, client: Any | None = None, save: Callable[[dict[str, Any]], dict[str, Any] | None] = _save_store) -> dict[str, Any]:
    load_dotenv()
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    graph = client or GraphClient()
    history = _load_remote_first(HISTORY_PATH)
    store = _load_remote_first(STORE_PATH)
    store = _merge_store({}, store)
    existing = {(str(row.get("media_id")), str(row.get("window"))) for row in store["media_snapshots"]}
    collected = 0
    skipped_future = 0
    errors: list[dict[str, str]] = []
    for post in _published_posts(history):
        for window, age in WINDOWS:
            key = (post["media_id"], window)
            if key in existing:
                continue
            if current < post["published_at"] + age:
                skipped_future += 1
                continue
            try:
                basic = graph.media(post["media_id"])
                insights, unavailable = graph.insights(post["media_id"])
                row = {
                    **post, "published_at": post["published_at"].isoformat(), "window": window,
                    "captured_at": current.isoformat(), "permalink": basic.get("permalink"),
                    "media_type": basic.get("media_type"), "likes": basic.get("like_count"),
                    "comments": basic.get("comments_count"), **insights,
                    "unavailable_metrics": sorted(set(unavailable)),
                }
                store["media_snapshots"].append(row)
                existing.add(key)
                collected += 1
            except Exception as exc:
                errors.append({"media_id": post["media_id"], "window": window, "error": str(exc)})
    try:
        account = graph.account()
        day = current.date().isoformat()
        store["account_snapshots"] = [row for row in store["account_snapshots"] if str(row.get("captured_at", ""))[:10] != day]
        store["account_snapshots"].append({"captured_at": current.isoformat(), "username": account.get("username"), "followers_count": account.get("followers_count"), "media_count": account.get("media_count")})
    except Exception as exc:
        errors.append({"media_id": "account", "window": "daily", "error": str(exc)})
    store["updated_at"] = current.isoformat()
    persistence = save(store) or {}
    if persistence.get("attempted") and not persistence.get("github_persisted"):
        errors.append({"media_id": "persistence", "window": "save", "error": persistence.get("error") or "GitHub persistence failed"})
    scorecards = write_scorecards(store)
    return {"ok": not errors, "collected": collected, "skipped_future": skipped_future, "errors": errors, "snapshots": len(store["media_snapshots"]), "persistence": persistence, "scorecards": scorecards}


def scorecard_rows(store: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for item in store.get("media_snapshots", []):
        if not isinstance(item, dict):
            continue
        reach = _number(item.get("reach"))
        likes, comments = _number(item.get("likes")), _number(item.get("comments"))
        saves, shares = _number(item.get("saved")), _number(item.get("shares"))
        interactions = item.get("total_interactions")
        complete_interactions = all(
            isinstance(item.get(k), (int, float)) for k in ("likes", "comments", "saved", "shares")
        )
        if interactions is not None:
            interactions = _number(interactions)
        elif complete_interactions:
            interactions = likes + comments + saves + shares
        follows = _number(item.get("follows"))
        published, captured = _parse_time(item.get("published_at")), _parse_time(item.get("captured_at"))
        save_share_available = all(isinstance(item.get(k), (int, float)) for k in ("saved", "shares"))
        row = {key: item.get(key) for key in (
            "media_id", "window", "captured_at", "published_at", "media_type",
            "slot", "editorial_format", "topic", "permalink",
        )}
        row.update({
            "reach": item.get("reach"), "views": item.get("views"),
            "likes": item.get("likes"), "comments": item.get("comments"),
            "saves": item.get("saved"), "shares": item.get("shares"),
            "total_interactions": interactions, "follows": item.get("follows"),
            "profile_activity": item.get("profile_activity"),
            "interaction_rate": round(interactions / reach, 6) if reach and interactions is not None else None,
            "follow_rate": round(follows / reach, 6) if reach and item.get("follows") is not None else None,
            "save_share_rate": round((saves + shares) / reach, 6) if reach and save_share_available else None,
            "actual_age_hours": round((captured - published).total_seconds() / 3600, 2) if captured and published else None,
            "unavailable_metrics": item.get("unavailable_metrics", []),
        })
        rows.append(row)
    return rows


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def write_scorecards(store: dict[str, Any]) -> dict[str, str]:
    ANALYTICS_DIR.mkdir(parents=True, exist_ok=True)
    rows = scorecard_rows(store)
    json_path = ANALYTICS_DIR / "instagram_scorecard.json"
    csv_path = ANALYTICS_DIR / "instagram_scorecard.csv"
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fields = list(rows[0].keys()) if rows else ["media_id", "window", "captured_at"]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return {"json": str(json_path), "csv": str(csv_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(collect(), ensure_ascii=False))


if __name__ == "__main__":
    main()
