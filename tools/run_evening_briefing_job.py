"""CI orchestration: collect, review, render, validate on Render, publish once."""
import json
import os
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import requests

from tools.evening_sources import TZ, collect_reports
from tools.evening_script import VERSION, build_script
from tools.evening_render import dump, render
from tools.evening_publish import FILES, EveningLedger, publication_guard, validate_artifact


def main():
    now = datetime.now(TZ)
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and (now.weekday() >= 5 or now.hour < 16):
        print("Scheduled trigger arrived outside a completed weekday session; skipping stale news.", flush=True)
        return
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    secret, token = os.environ["SCHEDULED_POST_SECRET"], os.environ["GITHUB_TOKEN"]
    if not base.startswith("https://") or not secret or not token:
        raise RuntimeError("Missing Render URL, scheduled secret or GitHub state token")
    day = os.getenv("EDITORIAL_DATE") or now.date().isoformat()
    publish = os.getenv("PUBLISH_EVENING", "false").lower() == "true"
    pilot = os.getenv("EVENING_PILOT", "false").lower() == "true"
    youtube = os.getenv("UPLOAD_YOUTUBE", "false").lower() == "true"
    if publish:
        publication_guard(day, pilot)
    headers = {"X-Scheduled-Post-Secret": secret, "X-Content-History-Token": token}
    ledger = EveningLedger(token)
    previous, _ = ledger.read(day)
    if previous and previous["state"] == "published":
        print("Already published; skipping before source/model/media requests.", flush=True)
        return
    for _ in range(20):
        try:
            response = requests.get(base + "/api/evening-briefing-capabilities", headers=headers, timeout=(10, 30))
            if (response.status_code == 200 and response.json().get("artifact_upload") == 1
                    and response.json().get("script_version") == VERSION):
                break
        except (requests.RequestException, ValueError):
            pass
        print("Waiting for the evening publisher deployment...", flush=True)
        time.sleep(20)
    else:
        raise RuntimeError("Evening publisher is not deployed; nothing published")
    if previous:
        response = requests.post(base + "/api/evening-briefing-reconcile", headers=headers,
                                 params={"date": day}, timeout=(10, 90))
        if response.status_code != 200 or not response.json().get("published"):
            raise RuntimeError("Previous intent is uncertain; inspect Instagram, no blind retry")
        print(json.dumps(response.json()), flush=True)
        return
    folder = Path("output/evening_briefing")
    folder.mkdir(parents=True, exist_ok=True)
    if os.getenv("REUSE_EVENING_ARTIFACT", "false").lower() != "true":
        sources = collect_reports(day)
        dump(folder / "sources.json", sources)
        for source in sources:
            print(f"Verified {source['newsroom']} close: {source['title']} ({source['published_at']})", flush=True)
        script = build_script(sources, day, folder / "writing")
        dump(folder / "sources.json", sources)
        render(script, folder, pilot=pilot, recent_assets=ledger.recent_assets(day))
    validate_artifact(folder, day, pilot=pilot)
    if publish:
        publication_guard(day, pilot)
    for _ in range(6):
        with ExitStack() as stack:
            files = {key: (name, stack.enter_context((folder / name).open("rb"))) for key, (name, _) in FILES.items()}
            response = requests.post(base + "/api/evening-briefing-artifact", headers=headers,
                params={"date": day, "publish": str(publish).lower(), "pilot": str(pilot).lower(), "youtube": str(youtube).lower()},
                files=files, timeout=(10, 180))
        if response.status_code != 409:
            break
        print("Publisher busy; retaining the rendered artifact.", flush=True)
        time.sleep(30)
    if response.status_code == 200 and not publish and response.json().get("ok"):
        print("Preview validated by Render. Nothing published.", flush=True)
        return
    if response.status_code != 202:
        raise RuntimeError(f"Artifact upload HTTP {response.status_code}: {response.text[:600]}")
    job_id = response.json()["job_id"]
    for _ in range(36):
        time.sleep(15)
        try:
            response = requests.get(base + "/api/evening-briefing-status", headers=headers, timeout=(10, 30))
            response.raise_for_status()
            status = response.json()
        except (requests.RequestException, ValueError):
            continue
        if status.get("job_id") != job_id:
            raise RuntimeError("Publisher restarted; reconcile the durable intent, never republish blindly")
        print("Evening publication: " + str(status.get("state")), flush=True)
        if status.get("state") == "failed":
            raise RuntimeError(status.get("error"))
        if status.get("state") == "completed":
            result = status.get("result") or {}
            if not result.get("published") or not result.get("instagram_reel_media_id"):
                raise RuntimeError("Publisher completed without an Instagram media ID")
            dump(folder / "publication.json", result)
            print(json.dumps(result), flush=True)
            return
    raise RuntimeError("Publisher timed out; durable intent prevents blind retry")


if __name__ == "__main__":
    main()
