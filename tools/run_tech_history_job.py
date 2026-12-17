"""Render on the GitHub runner, then hand a validated artifact to Render."""
import json
import os
import shutil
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
                    and (not headers.get("X-White-Story")
                         or response.json().get("white_story") == headers["X-White-Story"])
                    and (not recovery or response.json().get("past_episode_recovery") == 1)):
                return
        except (requests.RequestException, ValueError):
            pass
        print("Waiting for the artifact-upload endpoint and matching reviewed catalog to deploy...", flush=True)
        time.sleep(20)
    raise RuntimeError("Render artifact endpoint is not ready; no publication attempted")


def wait_for_publication(base, headers, job_id, ledger=None, day=None):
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
            confirmed = ledger.read(day)[0] if ledger and day else None
            if confirmed and confirmed.get("state") == "published" and confirmed.get("instagram_reel_media_id"):
                return confirmed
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
    from tools.publishing_window import slot_time
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and now.time() < slot_time("origins"):
        print("Delayed scheduled trigger arrived before today's Origins slot; skipping before rendering.", flush=True)
        return {"skipped": True, "reason": "before_slot"}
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
        return {"date": stamp, "skipped": True, "reason": "already_published"}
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
        return wait_for_publication(base, headers, response.json()["job_id"], ledger, stamp)
    folder = Path("output/tech_history") / stamp
    reuse = os.getenv("REUSE_HISTORY_ARTIFACT", "false").lower() == "true"
    from tools import origins_substitution
    from tools.reel_checkpoint import restore, restore_run
    substitution = origins_substitution.read(stamp, token)
    checkpoint_filter = {"publish_intent": publish}
    if substitution:
        checkpoint_filter["not_before"] = substitution["created_at"]
    if substitution:
        reuse = False  # Ready artifact names already bind the replacement identity.
    if queued:
        folder.mkdir(parents=True, exist_ok=True)
        evidence = queued["script"].get("headline_claim", {}).get("evidence", [])
        if evidence:
            proof = evidence[0]
            (folder / "source_evidence.json").write_text(json.dumps({"publisher": proof["publisher"], "url": proof["url"], "text": proof["source_text"]}))
    if queued and queued.get("source_run_id"):
        restore_run("origins", stamp, folder, queued["source_run_id"], **checkpoint_filter)
    elif reuse:
        pass  # Keep the exact ready artifact downloaded by the workflow.
    elif os.getenv("RESTORE_REEL_RUN"):
        restore_run("origins", stamp, folder, os.environ["RESTORE_REEL_RUN"], **checkpoint_filter)
    else:
        restore("origins", stamp, folder, **checkpoint_filter)
    # Older checkpoints used this marker to redirect the slot to news. Keep
    # the historical assignment and retry it instead of silently replacing it.
    failure_marker = folder / "production_failure.json"
    if failure_marker.exists():
        failure_marker.unlink()
        print("Prior Origins production failure restored; retrying the historical episode.", flush=True)
    try:
        episode, _ = select_episode(day, load_catalog(), token=token)
    except CatalogExhausted:
        print("::error::No historical episode is assigned to this date; Origins was not published.", flush=True)
        raise
    # Actions retains the publication-date directory inside the artifact.
    from tools.brand_current import preview_requested
    if not reuse and not preview_requested("PUBLISH_HISTORY"):
        from tools.tech_video_queue import restore_ready
        reuse = restore_ready(day, folder, token=token)
    if queued:
        reuse = False
    from tools.white_story import FORMAT
    queued_white = queued is not None and queued["script"].get("presentation") == FORMAT
    new_white = (queued is None and publish and day == today and not reuse
                 and os.getenv("SCHEDULED_WHITE_STORY") == "1" and not preview_requested("PUBLISH_HISTORY"))
    if queued_white or new_white:
        headers["X-White-Story"] = FORMAT
        wait_for_deployment(base, headers, recovery=recovery)
    if queued_white:
        reuse = True
    from tools.tech_history_artifact import require_queued_export, validate_artifact
    if reuse:
        artifact = validate_artifact(folder, stamp, token=token)
        print(f"Reusing the validated, reviewed {episode['id']} artifact; publish={publish}", flush=True)
    else:
        if not os.getenv("PEXELS_API_KEY", "").strip():
            raise RuntimeError("Missing Actions secret PEXELS_API_KEY")
        print(f"Rendering {episode['id']} on the GitHub runner; publish={publish}", flush=True)
        from tools.openrouter_client import ReviewUnavailable
        from tools.video_briefing import SpeechUnavailable
        from tools.tech_video_review import VisualPlanRejected
        try:
            render_episode(episode, stamp, folder, **({"white": True} if new_white else {}))
        except (ReviewUnavailable, SpeechUnavailable):
            # An outage says nothing about the story. Retain editorial approval,
            # audio and accepted clips; the completion watchdog resumes them.
            raise
        except VisualPlanRejected as exc:
            if (publish and queued is None and episode.get("source_basis") == "wikipedia_snapshot_v1"
                    and str(exc).startswith(origins_substitution.FAILURE_PREFIX)
                    and origins_substitution.repeated_failure(stamp, token)):
                dropped = origins_substitution.record(stamp, episode["id"], token)
                if dropped and dropped["skipped_id"] == episode["id"]:
                    print(f"ORIGINS_STORY_DROPPED {stamp} {episode['id']} -> {dropped['replacement_id']}", flush=True)
                    if folder.exists():
                        shutil.rmtree(folder)
                    exc.story_dropped = True
                    exc.story_dropped_day = stamp
                    raise
            print("::error::Origins production failed; the historical slot remains unpublished for bounded recovery.", flush=True)
            raise
        except (RuntimeError, ValueError):
            print("::error::Origins production failed; the historical slot remains unpublished for bounded recovery.", flush=True)
            raise
        artifact = validate_artifact(folder, stamp, token=token)
    if queued:
        require_queued_export(folder, queued, artifact["quality"])
        saved_path = folder / "script.json"
        saved = json.loads(saved_path.read_text())
        saved["delivery_queue_id"] = queued["id"]
        saved_path.write_text(json.dumps(saved, indent=2))
    if publish:
        from tools.delivery_queue import defer
        deferred = defer(folder, "origins", stamp, token, enqueue=queued is None)
        if deferred:
            return deferred
    if artifact["quality"].get("body_layout") == FORMAT:
        headers["X-White-Story"] = FORMAT
    wait_for_deployment(base, headers, recovery=recovery)
    # A Render restart cannot erase the expensive render. The workflow retains
    # the finished files as a private, short-lived Actions artifact as well.
    for _ in range(6):
        with ExitStack() as stack:
            files = {field: (filename, stack.enter_context((folder / filename).open("rb")))
                     for field, (filename, _) in FILES.items()}
            response = requests.post(base + "/api/tech-history-artifact",
                headers={**headers, "X-Content-History-Token": token},
                params={"date": stamp, "publish": str(publish).lower(), "recovery": str(recovery).lower(), "queue_id": queued["id"] if queued else ""}, files=files, timeout=(10, 180 if headers.get("X-White-Story") else 120))
        if response.status_code != 409:
            break
        print("Publisher busy; keeping the rendered file and waiting.", flush=True)
        time.sleep(30)
    if response.status_code == 200 and not publish and response.json().get("ok"):
        print("Render accepted and validated the finished preview. Nothing was published.", flush=True)
        return
    if response.status_code != 202:
        raise RuntimeError(f"Artifact upload HTTP {response.status_code}: {response.text[:600]}")
    result = wait_for_publication(base, headers, response.json()["job_id"], ledger, stamp)
    (folder / "publication.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    from tools.reel_run_result import report
    report(main, "origins")
