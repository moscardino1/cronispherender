"""
tools/ig_playwright.py
Standalone Playwright helpers for Instagram session management.
Used by both setup_instagram.py (save cookies) and the post_instagram node.
"""

from __future__ import annotations
import json
from pathlib import Path

COOKIES_PATH = Path("session/ig_cookies.json")
STORAGE_STATE_PATH = Path("session/ig_storage.json")


def load_cookies() -> list[dict]:
    """Load saved Instagram cookies from disk."""
    if not COOKIES_PATH.exists():
        raise FileNotFoundError(
            f"Cookie file not found: {COOKIES_PATH}\n"
            "Run: python setup_instagram.py"
        )
    with open(COOKIES_PATH, "r") as f:
        return json.load(f)


def save_cookies(cookies: list[dict]) -> None:
    """Save Instagram cookies to disk."""
    COOKIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIES_PATH, "w") as f:
        json.dump(cookies, f, indent=2)


def save_storage_state(storage: dict) -> None:
    """Save full browser storage state (cookies + localStorage) to disk."""
    STORAGE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(STORAGE_STATE_PATH, "w") as f:
        json.dump(storage, f, indent=2)
