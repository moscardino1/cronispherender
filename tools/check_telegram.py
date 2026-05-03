from __future__ import annotations

import os
import sys

import requests
from dotenv import load_dotenv


def main() -> int:
    load_dotenv(".env")

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    print(f"TOKEN loaded: {'YES' if token else 'NO'}")
    print(f"CHAT_ID loaded: {'YES' if chat_id else 'NO'}")
    if not token or not chat_id:
        print("Create a local .env from .env.template and fill TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
        return 1

    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=(5, 10))
    except requests.RequestException as exc:
        print(f"getMe connection error: {exc}")
        return 1

    print(f"getMe status: {resp.status_code}")
    if resp.status_code != 200:
        print(resp.text)
        return 1

    bot = resp.json().get("result", {})
    print(f"Bot username: @{bot.get('username')}")

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": "Cronisphere local Telegram test OK"},
            timeout=(5, 10),
        )
    except requests.RequestException as exc:
        print(f"sendMessage connection error: {exc}")
        return 1

    print(f"sendMessage status: {resp.status_code}")
    if resp.status_code != 200:
        print(resp.text)
        return 1

    print("Telegram local check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
