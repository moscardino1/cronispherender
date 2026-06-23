from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow


SCOPE = "https://www.googleapis.com/auth/youtube.upload"
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def main() -> None:
    load_dotenv(ENV_PATH)
    client_id = os.getenv("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise SystemExit("Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET first.")

    config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(config, scopes=[SCOPE])
    credentials = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
        open_browser=True,
    )
    if not credentials.refresh_token:
        raise SystemExit("Google returned no refresh token. Revoke the app grant and retry.")

    _set_env_value("YOUTUBE_REFRESH_TOKEN", credentials.refresh_token)
    print("YouTube authorization complete. YOUTUBE_REFRESH_TOKEN was saved to .env.")


def _set_env_value(key: str, value: str) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    replacement = f"{key}={value}"
    updated: list[str] = []
    found = False

    for line in lines:
        if line.strip().startswith(f"{key}="):
            updated.append(replacement)
            found = True
        else:
            updated.append(line)

    if not found:
        if updated and updated[-1]:
            updated.append("")
        updated.append(replacement)

    ENV_PATH.write_text("\n".join(updated) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
