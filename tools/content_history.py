from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from tools.editorial_trace import read_decision_trace
from tools.run_manifest import read_run_manifest

HISTORY_PATH = Path("data/post_history.json")


def record_content_history(output_dir: str | Path, *, status: str, result: dict[str, Any] | None = None) -> dict[str, Any]:
    output_path = Path(output_dir)
    entry = _build_entry(output_path, status=status, result=result or {})
    if not entry:
        return {}

    local_history = _append_local_history(entry)
    _push_github_history(local_history)
    return entry


def _build_entry(output_dir: Path, *, status: str, result: dict[str, Any]) -> dict[str, Any]:
    content = _read_json(output_dir / "content.json")
    manifest = read_run_manifest(output_dir)
    trace = read_decision_trace(output_dir)
    source_decision = trace.get("source_decision") if isinstance(trace.get("source_decision"), dict) else {}
    selected = source_decision.get("selected") if isinstance(source_decision.get("selected"), dict) else {}
    quality = trace.get("quality") if isinstance(trace.get("quality"), dict) else {}
    images_trace = trace.get("images") if isinstance(trace.get("images"), dict) else {}
    images = images_trace.get("background_sources") if isinstance(images_trace.get("background_sources"), list) else []

    topic = content.get("topic") or manifest.get("topic") or result.get("topic")
    if not topic:
        return {}

    return {
        "id": output_dir.name,
        "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "status": status,
        "slot": manifest.get("scheduled_slot") or result.get("slot"),
        "editorial_format": manifest.get("editorial_format"),
        "visual_style": manifest.get("visual_style"),
        "topic": topic,
        "selected_source": {
            "title": selected.get("title"),
            "source": selected.get("source"),
            "url": selected.get("url"),
            "published": selected.get("published"),
            "score": selected.get("score"),
        },
        "slides": content.get("slides") or [],
        "caption": content.get("caption") or "",
        "hashtags": content.get("hashtags") or [],
        "images": images,
        "quality": {
            "status": quality.get("status"),
            "reason": quality.get("reason"),
            "attempts": quality.get("attempts") or quality.get("attempt"),
        },
        "publish": {
            "publish_status": manifest.get("publish_status"),
            "posted": bool(manifest.get("posted")),
            "instagram_media_id": manifest.get("instagram_media_id"),
            "published_at": manifest.get("published_at"),
        },
    }


def _append_local_history(entry: dict[str, Any]) -> dict[str, Any]:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    history = _read_json(HISTORY_PATH)
    posts = history.get("posts") if isinstance(history.get("posts"), list) else []
    posts = [post for post in posts if not (isinstance(post, dict) and post.get("id") == entry.get("id"))]
    posts.append(entry)
    posts.sort(key=lambda post: str(post.get("recorded_at", "")))
    history = {"posts": posts}
    temp_path = HISTORY_PATH.with_suffix(".json.tmp")
    temp_path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(HISTORY_PATH)
    return history


def _push_github_history(history: dict[str, Any]) -> None:
    token = os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
    repo = os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")
    branch = os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main").strip()
    path = os.getenv("GITHUB_CONTENT_LOG_PATH", "data/post_history.json").strip()
    if not token or not repo or not branch or not path:
        return

    api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    sha = None
    remote_history: dict[str, Any] = {}
    try:
        get_response = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=(5, 20))
        if get_response.status_code == 200:
            response_data = get_response.json()
            sha = response_data.get("sha")
            encoded_content = str(response_data.get("content") or "")
            if encoded_content:
                decoded_content = base64.b64decode(encoded_content.encode("ascii"), validate=False)
                parsed_history = json.loads(decoded_content.decode("utf-8"))
                if isinstance(parsed_history, dict):
                    remote_history = parsed_history
        elif get_response.status_code != 404:
            get_response.raise_for_status()
    except (requests.RequestException, ValueError, json.JSONDecodeError):
        return

    merged_history = _merge_histories(remote_history, history)
    content = json.dumps(merged_history, ensure_ascii=False, indent=2) + "\n"
    payload = {
        "message": "Update Cronisphere content history",
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    try:
        put_response = requests.put(api_url, headers=headers, json=payload, timeout=(5, 25))
        put_response.raise_for_status()
    except requests.RequestException:
        return


def _merge_histories(remote: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    posts_by_id: dict[str, dict[str, Any]] = {}
    anonymous_posts: list[dict[str, Any]] = []
    for history in (remote, local):
        posts = history.get("posts") if isinstance(history.get("posts"), list) else []
        for post in posts:
            if not isinstance(post, dict):
                continue
            post_id = str(post.get("id") or "").strip()
            if post_id:
                posts_by_id[post_id] = post
            else:
                anonymous_posts.append(post)
    posts = [*posts_by_id.values(), *anonymous_posts]
    posts.sort(key=lambda post: str(post.get("recorded_at", "")))
    return {"posts": posts[-500:]}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
