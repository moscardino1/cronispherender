"""Repair, validate and bind a held White Story without sending to Instagram."""
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import sys
import time

import requests

from tools import story_claims
from tools.delivery_queue import DeliveryQueue
from tools.evening_publish import FILES, ledger_for, validate_artifact
from tools.evening_render import dump, footage_scene_plan, render
from tools.publishing_window import TZ
from tools.reel_checkpoint import restore_run
from tools.openrouter_client import ReviewUnavailable
from tools.reel_delivery_policy import (FOOTAGE_METADATA_HOLD, FOOTAGE_REVIEW_HOLD, MAX_WHITE_REPAIR_ATTEMPTS, WHITE_REPAIR_FAILED,
    WHITE_REPAIR_ORIGINAL, WHITE_REPAIR_RUNNING, footage_retry_at, stale_news)
from tools.reel_run_result import emit
from tools.tech_video_review import known_subject_mismatch
from tools.white_footage import FootageMetadataNoMatch
from tools.white_story import FORMAT


FOLDER = Path("output/tech_files")
STORY_FIELDS = ("date", "edition", "presentation", "narration", "sources", "title")


def context():
    day = os.environ["EDITORIAL_DATE"]
    now = datetime.now(TZ)
    if (os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.getenv("PUBLISH_EVENING") != "true"
            or os.getenv("DELIVERY_QUEUE_ID") or os.getenv("REPLAY_SOURCE_RUN")
            or os.getenv("REPLAY_EVENING") == "true" or not os.environ["GITHUB_RUN_ID"].isdigit()
            or not now.date() - timedelta(days=1) <= datetime.fromisoformat(day).date() <= now.date()):
        raise ValueError("Repair requires an explicit Tech Files maintenance run")
    token = os.environ["GITHUB_TOKEN"]
    key = f"{day}-tech_files"
    queue = DeliveryQueue(token)
    held, sha = queue.read(key)
    if (not held or held["state"] != "queued" or held.get("slot") != "tech_files"
            or held.get("date") != day or stale_news(held, now) or held.get("instagram_reel_media_id")
            or held["script"].get("presentation") != FORMAT
            or held["source_run_id"] != held.get("hold", {}).get("source_run_id")
            or ledger_for("tech_files", token).read(day)[0]):
        raise ValueError("Repair requires an unpublished, explicitly held original checkpoint")
    return day, key, now, queue, held, sha


def main():
    day, key, now, queue, held, sha = context()
    if (held.get("reason") not in {WHITE_REPAIR_ORIGINAL, FOOTAGE_METADATA_HOLD, FOOTAGE_REVIEW_HOLD, WHITE_REPAIR_RUNNING}
            or held.get("repair_attempts", 0) >= MAX_WHITE_REPAIR_ATTEMPTS
            or held.get("lease_until") and datetime.fromisoformat(held["lease_until"]) > now
            or held["reason"] != WHITE_REPAIR_ORIGINAL and datetime.fromisoformat(held["not_before"]) > now):
        raise ValueError("Held repair is not due")
    run_id = os.environ["GITHUB_RUN_ID"]
    held.update(reason=WHITE_REPAIR_RUNNING, repair_run_id=run_id,
                repair_attempts=held.get("repair_attempts", 0) + 1, not_before=(now + timedelta(minutes=30)).isoformat())
    sha = queue.write(held, sha)
    try:
        rebuild(day, key, held, sha, FOLDER, run_id)
    except ReviewUnavailable as exc:
        now = datetime.now(TZ)
        due = footage_retry_at(held, now, exc.reset_at) if held["repair_attempts"] < MAX_WHITE_REPAIR_ATTEMPTS else None
        reason = FOOTAGE_METADATA_HOLD if isinstance(exc, FootageMetadataNoMatch) else FOOTAGE_REVIEW_HOLD
        held.update(reason=reason, repair_retry_exhausted=due is None,
                    not_before=(due or now + timedelta(days=2)).isoformat())
        queue.write(held, sha)
        emit(f"HELD {key} reason={reason} next_retry={due.isoformat() if due else 'none_before_expiry'}")
    except Exception as exc:
        held.update(reason=WHITE_REPAIR_FAILED, repair_error=type(exc).__name__)
        queue.write(held, sha)
        emit(f"FAILED {key} stage=held_repair error={type(exc).__name__} state=held")
        raise


def rebuild(day, key, held, sha, folder, run_id):
    if not restore_run("tech_files", day, folder, held["source_run_id"], publish_intent=True):
        raise RuntimeError("Held export is missing its original checkpoint")
    original = json.loads((folder / "script.json").read_text())
    if original != held["script"] or original.get("delivery_queue_id") != key:
        raise ValueError("Original checkpoint does not match the held story")
    old = json.loads((folder / "video_quality.json").read_text())
    for index, (scene, stock) in enumerate(zip(original["scenes"], old["scene_visuals"])):
        story, scene_plan = footage_scene_plan(original, scene, index)
        if (known_subject_mismatch(scene_plan, stock)
                or stock.get("stock_query") not in {q for q, _ in story.visual_queries}):
            print(f"Repairing footage for scene {index}", flush=True)
            for path in (folder / "stock").glob(f"clip_{index:02d}.*"):
                path.unlink()
            shutil.rmtree(folder / "visual_review" / f"scene_{index}", ignore_errors=True)
    for name in ("video_quality.json", "prepublish_qa.json", "delivery_queue.json", "evening-briefing.mp4"):
        (folder / name).unlink(missing_ok=True)
    render(original, folder)
    artifact = validate_artifact(folder, day, edition="tech_files", queued=held)
    if (artifact["quality"]["sha256"] == old["sha256"]
            or any(artifact["script"][key] != held["script"][key]
                   for key in STORY_FIELDS)):
        raise ValueError("Corrected export must replace the bytes while keeping the held story")
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    if not base.startswith("https://"):
        raise ValueError("Expected the HTTPS Render publisher")
    started = time.monotonic()
    headers = {"X-Scheduled-Post-Secret": os.environ["SCHEDULED_POST_SECRET"]}
    fields = FILES
    if original.get("rotating_photo_card") is not None:
        from tools.reel_cover_colors import VERSION as COVER_VERSION
        from tools.scheduled_photo_card import PHOTO_FIELD
        fields = {**FILES, **PHOTO_FIELD}
        headers["X-Rotating-Photo-Card"] = COVER_VERSION
    with ExitStack() as stack:
        media = {field: (name, stack.enter_context((folder / name).open("rb"))) for field, (name, _) in fields.items()}
        response = requests.post(base + "/api/evening-briefing-artifact", headers=headers,
                                 params={"date": day, "edition": "tech_files", "publish": "false"},
                                 files=media, timeout=(10, 180))
    elapsed = time.monotonic() - started
    if not response.ok:
        raise RuntimeError(f"Render validation HTTP {response.status_code}: {response.text[:800]}")
    result = response.json()
    remote_quality = result.get("quality", {})
    verification = remote_quality.get("white_caption_verification")
    if (result.get("published") is not False or not verification
            or remote_quality.get("sha256") != artifact["quality"]["sha256"]
            or remote_quality.get("footage_metadata_reviews") != artifact["quality"]["footage_metadata_reviews"]
            or verification["frames_checked"] != round(artifact["quality"]["narration_duration"] * 30)
            or elapsed >= 180):
        raise ValueError("Render did not verify the full caption rail for the corrected bytes")
    binding = story_claims.artifact_binding(folder)
    report = {"queue_id": key, "original_run_id": held["source_run_id"], "render_run_id": run_id,
              "repair_queue_sha": sha, "publish": False, "binding": binding, "render_caption_verification": verification,
              "footage_metadata_reviews": remote_quality["footage_metadata_reviews"],
              "render_request_seconds": round(elapsed, 3), "render_request_budget_seconds": 180}
    dump(folder / "held_repair.json", report)
    print("HELD_WHITE_REPAIR " + json.dumps(report), flush=True)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as stream:
            stream.write(f"Held repair for {key}. Render checked {verification['frames_checked']} caption frames "
                         f"in {verification['elapsed_seconds']:.2f}s; full request took {elapsed:.2f}s. "
                         "The queue hold was not released.\n")


def bind(checkpoint_id):
    """Release the hold only after GitHub has a restorable validated export."""
    from tempfile import TemporaryDirectory

    day, key, now, queue, held, sha = context()
    run_id = os.environ["GITHUB_RUN_ID"]
    report = json.loads((FOLDER / "held_repair.json").read_text())
    if (not checkpoint_id.isdigit() or held.get("reason") != WHITE_REPAIR_RUNNING
            or held.get("repair_run_id") != run_id or report["queue_id"] != key
            or report["original_run_id"] != held["source_run_id"] or report["render_run_id"] != run_id
            or report["repair_queue_sha"] != sha or report["publish"] is not False):
        raise ValueError("Held queue changed before verified checkpoint binding")
    with TemporaryDirectory() as temp:
        checkpoint = Path(temp)
        if (not restore_run("tech_files", day, checkpoint, run_id, publish_intent=True)
                or story_claims.artifact_binding(checkpoint) != report["binding"]):
            raise ValueError("Uploaded checkpoint differs from the Render-verified export")
        script = json.loads((checkpoint / "script.json").read_text())
    if (script.get("delivery_queue_id") != key
            or any(script[field] != held["script"][field] for field in STORY_FIELDS)):
        raise ValueError("Restored checkpoint changed the held story")
    held["hold"]["released_at"] = now.isoformat()
    held.update(source_run_id=run_id, script=script, reason="corrected_export_verified",
                corrected_export={**report, "checkpoint_artifact_id": checkpoint_id},
                not_before=now.isoformat(), updated_at=now.isoformat())
    held.pop("lease_until", None)
    held.pop("repair_dispatch_until", None)
    queue.write(held, sha)
    emit(f"QUEUED {key} not_before={held['not_before']} video_sha256={report['binding']['video']}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "bind":
        try:
            bind(sys.argv[2])
        except Exception as exc:
            emit(f"FAILED {os.environ['EDITORIAL_DATE']}-tech_files stage=repair_binding error={type(exc).__name__} state=held")
            raise
    else:
        main()
