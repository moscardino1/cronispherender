"""Render on the GitHub runner, then hand a validated artifact to Render."""
import json
import os
import time
from contextlib import ExitStack
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


def run_tech_backup(stamp, publish, *, replay=False):
    """Choose another reviewed story before any Instagram intent exists."""
    from tools.run_evening_briefing_job import main as run_explainer
    values = {"REEL_EDITION": "tech_backup", "PUBLISH_EVENING": str(publish).lower(), "EDITORIAL_DATE": stamp,
              "REPLAY_SOURCE_RUN": os.getenv("RESTORE_REEL_RUN", ""),
              "REPLAY_EVENING": str(replay).lower()}
    previous = {key: os.environ.get(key) for key in values}
    try:
        os.environ.update(values)
        print("Origins unavailable; preparing a separately reviewed Tech Files for the afternoon slot.", flush=True)
        return run_explainer()
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def wait_for_deployment(base, headers, recovery=False):
    from tools.tech_history import catalog_sha256
    from tools.tech_history_artifact import ARTIFACT_VERSION
    from tools.tech_video_editor import policy_digest
    expected_catalog = catalog_sha256()
    for _ in range(20):
        try:
            response = requests.get(base + "/api/tech-history-capabilities", headers=headers, timeout=(10, 30))
            if (response.status_code == 200 and response.json().get("artifact_upload") == ARTIFACT_VERSION
                    and response.json().get("catalog_sha256") == expected_catalog
                    and response.json().get("video_policy_sha256") == policy_digest()
                    and (not recovery or response.json().get("past_episode_recovery") == 1)):
                return
        except (requests.RequestException, ValueError):
            pass
        print("Waiting for the artifact-upload endpoint and matching reviewed catalog to deploy...", flush=True)
        time.sleep(20)
    raise RuntimeError("Render artifact endpoint is not ready; no publication attempted")


def wait_for_publication(base, headers, job_id):
    for _ in range(30):
        time.sleep(15)
        try:
            response = requests.get(base + "/api/tech-history-status", headers=headers, timeout=(10, 30))
        except requests.RequestException:
            continue
        if response.status_code != 200:
            continue
        status = response.json()
        if status.get("job_id") != job_id:
            raise RuntimeError("Publisher restarted; the next catch-up checks the durable intent before trying again")
        print("History publication: " + status.get("state", "unknown"), flush=True)
        if status.get("state") == "failed":
            raise RuntimeError(status.get("error") or "Publication failed")
        if status.get("state") == "completed":
            result = status.get("result") or {}
            if not result.get("ok"):
                raise RuntimeError("Publisher completed without a successful result")
            print(json.dumps(result), flush=True)
            if result.get("warning"):
                print("::warning::" + result["warning"])
            return result
    raise RuntimeError("Publisher timed out; durable state prevents a blind repeat")


def main():
    now = datetime.now(ZoneInfo("America/New_York"))
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and (now.hour, now.minute) < (15, 30):
        print("Delayed scheduled trigger arrived before today's 15:30 slot; skipping before rendering.", flush=True)
        return
    from tools.tech_history import CatalogExhausted, load_catalog, select_episode, render_episode
    from tools.tech_history_state import HistoryLedger
    from tools.tech_history_artifact import FILES
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    secret, token = os.environ["SCHEDULED_POST_SECRET"], os.environ["GITHUB_TOKEN"]
    if not base.startswith("https://") or not secret or not token:
        raise RuntimeError("Missing/invalid Render URL, scheduled secret or state token")
    headers = {"X-Scheduled-Post-Secret": secret}
    publish = os.getenv("PUBLISH_HISTORY", "false").lower() == "true"
    recovery = os.getenv("RECOVER_HISTORY", "false").lower() == "true"
    from tools.delivery_queue import request as queued_request
    queued = queued_request(token)
    today = now.date()
    if queued:
        os.environ["EDITORIAL_DATE"] = queued["date"]
        recovery = queued["date"] != today.isoformat()
        if queued["script"].get("edition") == "tech_backup":
            return run_tech_backup(queued["date"], publish)
    day = date.fromisoformat(os.environ["EDITORIAL_DATE"]) if os.getenv("EDITORIAL_DATE") else today
    if publish and day != today and not recovery:
        print(f"Ignoring preview date {day}: live publication selects today ({today}).", flush=True)
        day = today
    if publish:
        from tools.tech_history import publication_day_guard
        publication_day_guard(day, today, recovery, queued=queued is not None)
    stamp = day.isoformat()
    ledger = HistoryLedger(token) if publish else None
    previous, _ = ledger.read(stamp) if ledger else (None, None)
    if previous and previous["state"] == "deferred":
        previous = None
    if previous and previous["state"] == "published":
        print("Already published; catch-up skipped before rendering.", flush=True)
        return
    if previous and previous.get("edition") == "tech_backup":
        return run_tech_backup(stamp, publish, replay=recovery)
    if previous:
        # Resolve an existing Instagram intent before selecting ANY story,
        # including when the finite catalogue has since been exhausted.
        wait_for_deployment(base, headers, recovery=recovery)
        response = requests.post(base + "/api/tech-history", headers={**headers, "X-Content-History-Token": token},
                                 json={"date": stamp, "publish": True, "recovery": recovery}, timeout=(10, 45))
        if response.status_code != 202:
            raise RuntimeError(f"Reconciliation HTTP {response.status_code}")
        wait_for_publication(base, headers, response.json()["job_id"])
        return
    folder = Path("output/tech_history") / stamp
    reuse = os.getenv("REUSE_HISTORY_ARTIFACT", "false").lower() == "true"
    from tools.reel_checkpoint import restore, restore_run
    if queued:
        folder.mkdir(parents=True, exist_ok=True)
        evidence = queued["script"].get("headline_claim", {}).get("evidence", [])
        if evidence:
            proof = evidence[0]
            (folder / "source_evidence.json").write_text(json.dumps({"publisher": proof["publisher"], "url": proof["url"], "text": proof["source_text"]}))
    if queued and queued.get("source_run_id"):
        restore_run("origins", stamp, folder, queued["source_run_id"])
    elif reuse:
        pass  # Keep the exact ready artifact downloaded by the workflow.
    elif os.getenv("RESTORE_REEL_RUN"):
        restore_run("origins", stamp, folder, os.environ["RESTORE_REEL_RUN"])
    else:
        restore("origins", stamp, folder)
    if publish and not recovery and not previous and (folder / "production_failure.json").exists():
        return run_tech_backup(stamp, publish)
    try:
        episode, _ = select_episode(day, load_catalog())
    except CatalogExhausted:
        if not publish:
            raise
        if recovery:
            # Resume the original fallback's reporting, never fetch today's
            # news and pretend it belongs to the missing historical date.
            return run_tech_backup(stamp, publish, replay=True)
        return run_tech_backup(stamp, publish)
    wait_for_deployment(base, headers, recovery=recovery)
    # Actions retains the publication-date directory inside the artifact.
    if not reuse:
        from tools.tech_video_queue import restore_ready
        reuse = restore_ready(day, folder)
    if queued:
        reuse = False
    if reuse:
        from tools.tech_history_artifact import validate_artifact
        validate_artifact(folder, stamp)
        print(f"Reusing the validated, reviewed {episode['id']} artifact; publish={publish}", flush=True)
    else:
        if not os.getenv("PEXELS_API_KEY", "").strip():
            raise RuntimeError("Missing Actions secret PEXELS_API_KEY")
        print(f"Rendering {episode['id']} on the GitHub runner; publish={publish}", flush=True)
        from tools.openrouter_client import ReviewUnavailable
        from tools.video_briefing import SpeechUnavailable
        try:
            render_episode(episode, stamp, folder)
        except (ReviewUnavailable, SpeechUnavailable):
            # An outage says nothing about the story. Retain editorial approval,
            # audio and accepted clips; the completion watchdog resumes them.
            raise
        except (RuntimeError, ValueError) as exc:
            if recovery or not publish:
                raise
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "production_failure.json").write_text(json.dumps({
                "episode_id": episode["id"], "failure_type": type(exc).__name__, "fallback": "tech_backup"}))
            return run_tech_backup(stamp, publish)
        from tools.tech_history_artifact import validate_artifact
        validate_artifact(folder, stamp)
    if queued:
        saved_path = folder / "script.json"
        saved = json.loads(saved_path.read_text())
        saved["delivery_queue_id"] = queued["id"]
        saved_path.write_text(json.dumps(saved, indent=2))
    if publish:
        from tools.delivery_queue import defer
        deferred = defer(folder, "origins", stamp, token)
        if deferred:
            return deferred
    # A Render restart cannot erase the expensive render. The workflow retains
    # the finished files as a private, short-lived Actions artifact as well.
    for _ in range(6):
        with ExitStack() as stack:
            files = {field: (filename, stack.enter_context((folder / filename).open("rb")))
                     for field, (filename, _) in FILES.items()}
            response = requests.post(base + "/api/tech-history-artifact",
                headers={**headers, "X-Content-History-Token": token},
                params={"date": stamp, "publish": str(publish).lower(), "recovery": str(recovery).lower(), "queue_id": queued["id"] if queued else ""}, files=files, timeout=(10, 120))
        if response.status_code != 409:
            break
        print("Publisher busy; keeping the rendered file and waiting.", flush=True)
        time.sleep(30)
    if response.status_code == 200 and not publish and response.json().get("ok"):
        print("Render accepted and validated the finished preview. Nothing was published.", flush=True)
        return
    if response.status_code != 202:
        raise RuntimeError(f"Artifact upload HTTP {response.status_code}: {response.text[:600]}")
    result = wait_for_publication(base, headers, response.json()["job_id"])
    (folder / "publication.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
