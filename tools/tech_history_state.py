"""Durable, fail-closed publication intents, isolated from the deployed branch.

An intent is committed BEFORE contacting Instagram. An uncertain publish is never
retried blindly, including after Render loses its ephemeral filesystem.
"""
from __future__ import annotations

import base64
import json
import os
import re

import requests


class HistoryLedger:
    def __init__(self, token: str = ""):
        token = token or os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
        repo = os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")
        self.branch = os.getenv("TECH_HISTORY_STATE_BRANCH", "cronisphere-history-state")
        if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise RuntimeError("Tech history requires a GitHub content-history token and repository for duplicate protection")
        if self.branch in {"main", "master", os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main")} or not re.fullmatch(r"[\w-]+", self.branch):
            raise RuntimeError("History publication state must use a separate, non-deployed branch")
        self.base = f"https://api.github.com/repos/{repo}"
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def _request(self, method, path, *, allowed=(200,), **kwargs):
        try:
            response = requests.request(method, self.base + path, headers=self.headers, timeout=(5, 25), **kwargs)
        except requests.RequestException as exc:
            raise RuntimeError("History state request failed; publication is blocked") from exc
        if response.status_code not in allowed:
            raise RuntimeError(f"History state HTTP {response.status_code}; publication is blocked")
        return response

    def _ensure_branch(self):
        found = self._request("GET", f"/git/ref/heads/{self.branch}", allowed=(200, 404))
        if found.status_code == 200:
            return
        main = self._request("GET", "/git/ref/heads/" + os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main")).json()
        made = self._request("POST", "/git/refs", allowed=(201, 422),
                             json={"ref": f"refs/heads/{self.branch}", "sha": main["object"]["sha"]})
        if made.status_code == 422:
            self._request("GET", f"/git/ref/heads/{self.branch}")

    @staticmethod
    def _path(day):
        from datetime import date
        return "/contents/tech-history/" + date.fromisoformat(day).isoformat() + ".json"

    def read(self, day):
        response = self._request("GET", self._path(day), allowed=(200, 404), params={"ref": self.branch})
        if response.status_code == 404:
            return None, None
        data = response.json()
        record = json.loads(base64.b64decode(data["content"]))
        if record.get("date") != day or record.get("state") not in {
                "publishing", "published", "deferred", "owner_reconciled_no_send"}:
            raise RuntimeError("Invalid history publication record; review required")
        return record, data["sha"]

    def write(self, record, sha=None):
        self._ensure_branch()
        payload = {"message": f"Record tech history {record['date']} {record['state']}", "branch": self.branch,
                   "content": base64.b64encode(json.dumps(record, indent=2).encode()).decode()}
        if sha:
            payload["sha"] = sha
        response = self._request("PUT", self._path(record["date"]), allowed=(200, 201), json=payload)
        return response.json()["content"]["sha"]


def find_published(marker: str, *, caption_digest: str | None = None) -> str | None:
    """Reconcile an uncertain attempt, without ever reissuing media_publish."""
    from hashlib import sha256
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user = os.getenv("IG_GRAPH_USER_ID", "").strip()
    if not token or not user:
        raise RuntimeError("Instagram credentials are missing")
    endpoint = f"https://graph.facebook.com/{os.getenv('IG_GRAPH_API_VERSION', 'v23.0')}/{user}/media"
    params = {"fields": "id,caption", "limit": 100}
    for _ in range(3):
        response = requests.get(endpoint, headers={"Authorization": f"Bearer {token}"}, params=params, timeout=(5, 25))
        if response.status_code != 200:
            raise RuntimeError(f"Cannot reconcile Instagram publication: HTTP {response.status_code}")
        data = response.json()
        for item in data.get("data", []):
            caption = str(item.get("caption", ""))
            if marker in caption and (caption_digest is None or sha256(caption.strip().encode()).hexdigest() == caption_digest):
                return str(item["id"])
        after = data.get("paging", {}).get("cursors", {}).get("after")
        if not data.get("paging", {}).get("next") or not after:
            break
        params["after"] = after
    return None
