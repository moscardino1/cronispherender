"""Read-only Instagram growth snapshot. Never publishes or changes the account."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


def snapshot() -> dict:
    load_dotenv()
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    account_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not account_id:
        raise RuntimeError("Instagram credentials are missing")

    def get(path: str, fields: str) -> dict:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{path}",
            headers={"Authorization": f"Bearer {token}"},
            params={"fields": fields, "limit": 30}, timeout=(5, 30),
        )
        data = response.json()
        if response.status_code >= 400 or "error" in data:
            error = data.get("error") or {}
            # Do not include URLs, tokens, or the raw provider response.
            raise RuntimeError(f"Instagram read failed: HTTP {response.status_code}, code {error.get('code')}")
        return data

    account = get(account_id, "username,followers_count,media_count,biography")
    media = get(f"{account_id}/media", "id,timestamp,permalink,media_type,like_count,comments_count")
    return {"captured_at": datetime.now(timezone.utc).isoformat(),
            "account": account, "media": media.get("data", []),
            "limitations": "Comments may include bots. Reach, saves, shares, profile visits and watch time require Insights; absent values are not zero."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = snapshot()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"username": result["account"].get("username"),
                      "followers": result["account"].get("followers_count"),
                      "posts": result["account"].get("media_count"),
                      "snapshot": str(args.output)}))


if __name__ == "__main__":
    main()
