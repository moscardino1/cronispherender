from __future__ import annotations

import json
import os
from pathlib import Path

SESSION_DIR = Path("session")
SESSION_SECRET_FILES = {
    "IG_COOKIES_JSON": SESSION_DIR / "ig_cookies.json",
    "IG_STORAGE_JSON": SESSION_DIR / "ig_storage.json",
}


def materialize_session_secrets() -> None:
    """Write browser session files from env secrets when present."""
    SESSION_DIR.mkdir(parents=True, exist_ok=True)

    for env_name, destination in SESSION_SECRET_FILES.items():
        raw_value = os.getenv(env_name)
        if not raw_value:
            continue

        try:
            parsed = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{env_name} must be valid JSON") from exc

        destination.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
