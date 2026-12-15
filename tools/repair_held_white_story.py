"""Rebuild a held White Story checkpoint without enqueueing or publishing."""
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import time

import requests

from tools import story_claims
from tools.delivery_queue import DeliveryQueue
from tools.evening_publish import FILES, ledger_for, validate_artifact
from tools.evening_render import dump, footage_scene_plan, render
from tools.publishing_window import TZ
from tools.reel_checkpoint import restore_run
from tools.tech_video_review import known_subject_mismatch
from tools.white_story import FORMAT


def main():
    day = os.environ["EDITORIAL_DATE"]
    if (os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.getenv("PUBLISH_EVENING") != "true"
            or os.getenv("DELIVERY_QUEUE_ID") or os.getenv("REPLAY_SOURCE_RUN")
            or os.getenv("REPLAY_EVENING") == "true" or day != datetime.now(TZ).date().isoformat()):
        raise ValueError("Repair requires a same-day, explicit Tech Files maintenance run")
    token = os.environ["GITHUB_TOKEN"]
    key = f"{day}-tech_files"
    queue = DeliveryQueue(token)
    held, _ = queue.read(key)
    if (not held or held["state"] != "queued" or held.get("reason") != "held_flawed_white_story_export"
            or held.get("instagram_reel_media_id") or held["script"].get("presentation") != FORMAT
            or held["source_run_id"] != held.get("hold", {}).get("source_run_id")
            or datetime.fromisoformat(held["not_before"]) <= datetime.now(TZ)
            or ledger_for("tech_files", token).read(day)[0]):
        raise ValueError("Repair requires an unpublished, explicitly held original checkpoint")
    folder = Path("output/tech_files")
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
                   for key in ("date", "edition", "presentation", "narration", "sources", "title"))):
        raise ValueError("Corrected export must replace the bytes while keeping the held story")
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    if not base.startswith("https://"):
        raise ValueError("Expected the HTTPS Render publisher")
    started = time.monotonic()
    headers = {"X-Scheduled-Post-Secret": os.environ["SCHEDULED_POST_SECRET"]}
    with ExitStack() as stack:
        media = {field: (name, stack.enter_context((folder / name).open("rb"))) for field, (name, _) in FILES.items()}
        response = requests.post(base + "/api/evening-briefing-artifact", headers=headers,
                                 params={"date": day, "edition": "tech_files", "publish": "false"},
                                 files=media, timeout=(10, 180))
    elapsed = time.monotonic() - started
    if not response.ok:
        raise RuntimeError(f"Render validation HTTP {response.status_code}: {response.text[:800]}")
    result = response.json()
    verification = result.get("quality", {}).get("white_caption_verification")
    if (result.get("published") is not False or not verification
            or result["quality"].get("sha256") != artifact["quality"]["sha256"]
            or verification["frames_checked"] != round(artifact["quality"]["narration_duration"] * 30)
            or elapsed >= 180):
        raise ValueError("Render did not verify the full caption rail for the corrected bytes")
    binding = story_claims.artifact_binding(folder)
    report = {"queue_id": key, "original_run_id": held["source_run_id"], "render_run_id": os.environ["GITHUB_RUN_ID"],
              "publish": False, "binding": binding, "render_caption_verification": verification,
              "render_request_seconds": round(elapsed, 3), "render_request_budget_seconds": 180}
    dump(folder / "held_repair.json", report)
    print("HELD_WHITE_REPAIR " + json.dumps(report), flush=True)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as stream:
            stream.write(f"Held repair for {key}. Render checked {verification['frames_checked']} caption frames "
                         f"in {verification['elapsed_seconds']:.2f}s; full request took {elapsed:.2f}s. "
                         "The queue hold was not released.\n")


if __name__ == "__main__":
    main()
