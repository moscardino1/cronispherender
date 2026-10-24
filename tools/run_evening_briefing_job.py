"""CI orchestration: collect, review, render, validate on Render, publish once."""
import json
import os
import re
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import requests

from tools.evening_sources import TZ, collect_reports
from tools.evening_script import VERSION, build_script
from tools.evening_render import dump, render
from tools.evening_publish import ARTIFACT_VERSION, FILES, EveningLedger, publication_guard, validate_artifact


def resume_script(folder, day, edition, *, replay=False, original_sources=None):
    from tools.evening_script import validate_draft
    from tools.evening_sources import validate_source
    try:
        script = json.loads((folder / "script.json").read_text())
        if original_sources is not None and script.get("sources") != original_sources:
            return None
        if replay and original_sources is not None and script.get("replay", False) is False:
            # An explicitly selected, checksummed archive can retain its
            # approved speech. Only date-neutral copy is reusable as a catch-up;
            # the dated cover, caption and export are rendered/validated again.
            wording = " ".join(str(script.get(k, "")) for k in ("title", "narration", "caption", "question"))
            if re.search(r"\b(?:today|tonight|breaking|just announced)\b", wording, re.I):
                return None
            script = {**script, "replay": True}
        saved = script.get("edition", "after_close")
        if (script.get("date") != day or script.get("version") != VERSION or script.get("replay", False) is not replay
                or (saved != edition and {saved, edition} != {"after_close", "daily_news"})):
            return None
        review = script.get("fact_review", {})
        if not all(review.get(k) is True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")) or review.get("issues") or review.get("narration_issues"):
            return None
        for source in script["sources"]:
            if replay:
                from tools.reel_replay import validate_replay_source
                validate_replay_source(source, day)
            else:
                validate_source(source, day)
        validated = validate_draft(script, script["sources"], day)
        if validated["narration"] != script["narration"]:
            return None
        return script
    except (OSError, ValueError, KeyError, TypeError):
        return None


def wait_for_publication(base, headers, job_id, ledger, day, folder):
    for _ in range(36):
        time.sleep(15)
        try:
            response = requests.get(base + "/api/evening-briefing-status", headers=headers, timeout=(10, 30))
            response.raise_for_status()
            status = response.json()
        except (requests.RequestException, ValueError):
            continue
        if status.get("job_id") != job_id:
            # Another edition may already occupy the shared status endpoint.
            # Its status cannot invalidate our durable publication receipt.
            confirmed, _ = ledger.read(day)
            if confirmed and confirmed.get("state") == "published" and confirmed.get("instagram_reel_media_id"):
                dump(folder / "publication.json", confirmed)
                return confirmed
            raise RuntimeError("Publisher restarted; reconcile the durable intent, never republish blindly")
        print("Evening publication: " + str(status.get("state")), flush=True)
        if status.get("state") == "failed":
            raise RuntimeError(status.get("error"))
        if status.get("state") == "completed":
            result = status.get("result") or {}
            if not result.get("published") or not result.get("instagram_reel_media_id"):
                raise RuntimeError("Publisher completed without an Instagram media ID")
            dump(folder / "publication.json", result)
            return result
    raise RuntimeError("Publisher timed out; durable intent prevents blind retry")


def main():
    now = datetime.now(TZ)
    edition = os.getenv("REEL_EDITION", "after_close")
    if edition == "after_close" and now.weekday() >= 5:
        edition = "daily_news"
    earliest = (11, 30) if edition == "tech_files" else (15, 30) if edition == "tech_backup" else (16, 0)
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and (now.hour, now.minute) < earliest:
        print("Scheduled trigger arrived outside a completed weekday session; skipping stale news.", flush=True)
        return
    base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
    secret, token = os.environ["SCHEDULED_POST_SECRET"], os.environ["GITHUB_TOKEN"]
    if not base.startswith("https://") or not secret or not token:
        raise RuntimeError("Missing Render URL, scheduled secret or GitHub state token")
    day = os.getenv("EDITORIAL_DATE") or now.date().isoformat()
    publish = os.getenv("PUBLISH_EVENING", "false").lower() == "true"
    pilot = os.getenv("EVENING_PILOT", "false").lower() == "true"
    replay = os.getenv("REPLAY_EVENING", "false").lower() == "true"
    youtube = os.getenv("UPLOAD_YOUTUBE", "false").lower() == "true"
    if publish:
        publication_guard(day, pilot, edition=edition, replay=replay)
    headers = {"X-Scheduled-Post-Secret": secret, "X-Content-History-Token": token}
    from tools.evening_publish import ledger_for
    ledger = ledger_for(edition, token)
    previous, _ = ledger.read(day)
    if previous and previous["state"] == "published":
        print("Already published; skipping before source/model/media requests.", flush=True)
        return
    for _ in range(20):
        try:
            response = requests.get(base + "/api/evening-briefing-capabilities", headers=headers, timeout=(10, 30))
            if (response.status_code == 200 and response.json().get("artifact_upload") == ARTIFACT_VERSION
                    and response.json().get("script_version") == VERSION
                    and (not replay or response.json().get("archived_replay") == 1)):
                break
        except (requests.RequestException, ValueError):
            pass
        print("Waiting for the evening publisher deployment...", flush=True)
        time.sleep(20)
    else:
        raise RuntimeError("Evening publisher is not deployed; nothing published")
    if previous:
        response = requests.post(base + "/api/evening-briefing-reconcile", headers=headers,
                                 params={"date": day, "edition": edition}, timeout=(10, 90))
        if response.status_code != 200 or not response.json().get("published"):
            raise RuntimeError("Previous intent is uncertain; inspect Instagram, no blind retry")
        print(json.dumps(response.json()), flush=True)
        return
    folder = Path("output/" + edition if edition in {"tech_files", "tech_backup"} else "output/evening_briefing")
    folder.mkdir(parents=True, exist_ok=True)
    original_sources = None
    reuse = os.getenv("REUSE_EVENING_ARTIFACT", "false").lower() == "true"
    from tools.reel_checkpoint import restore, restore_run
    checkpoint_kind = edition if edition in {"tech_files", "tech_backup"} else "news"
    if reuse:
        pass  # Validate/publish the exact selected export, without overwriting it.
    elif replay and os.getenv("REPLAY_SOURCE_RUN"):
        from tools.reel_replay import archived_sources
        original_sources = archived_sources(os.environ["REPLAY_SOURCE_RUN"], "tech_files" if edition == "tech_files" else "news",
                                            day, token, os.environ.get("GITHUB_REPOSITORY", ""), restore_folder=folder)
    elif os.getenv("REPLAY_SOURCE_RUN"):
        restore_run(checkpoint_kind, day, folder, os.environ["REPLAY_SOURCE_RUN"])
    else:
        restore(checkpoint_kind, day, folder)
    script = resume_script(folder, day, edition, replay=replay, original_sources=original_sources)
    if script:
        edition = script.get("edition", "after_close")
        if replay:
            script["replay_source_run"] = os.getenv("REPLAY_SOURCE_RUN", "")
            dump(folder / "script.json", script)
    if not reuse and script and (folder / "video_quality.json").exists():
        try:
            validate_artifact(folder, day, pilot=pilot, edition=edition, replay=replay)
            reuse = True
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            pass
    if not reuse:
        if script:
            print("Resuming the approved script; source/model work is already complete.", flush=True)
        else:
            previous_reel, excluded_urls = "", []
            if edition in {"tech_backup", "daily_news", "after_close"}:
                from tools.evening_publish import TechFilesLedger, TechBackupLedger
                earlier = [TechFilesLedger(token).read(day)[0]]
                if edition in {"daily_news", "after_close"}:
                    earlier.append(TechBackupLedger(token).read(day)[0])
                published = [record for record in earlier if record and record.get("state") == "published"]
                previous_reel = " ".join(record.get("narration", "") for record in published)
                excluded_urls = [url for record in published for url in record.get("editorial_sources", [])]
            if replay:
                from tools.reel_replay import archived_sources
                from tools.reel_formats import edition_for
                sources = original_sources or archived_sources(os.getenv("REPLAY_SOURCE_RUN", ""),
                    "tech_files" if edition == "tech_files" else "news", day, token,
                    os.environ.get("GITHUB_REPOSITORY", ""))
                edition = edition_for(sources)
            elif edition == "after_close":
                try:
                    sources = collect_reports(day)
                except RuntimeError as exc:
                    print(f"Closing sources unavailable ({type(exc).__name__}); collecting current daily news.", flush=True)
                    edition = "daily_news"
                    from tools.daily_news_sources import collect_fresh_reports
                    sources = collect_fresh_reports(day, edition, previous_reel=previous_reel, excluded_urls=excluded_urls)
            else:
                from tools.daily_news_sources import collect_fresh_reports
                sources = collect_fresh_reports(day, edition, previous_reel=previous_reel, excluded_urls=excluded_urls)
            dump(folder / "sources.json", sources)
            for source in sources:
                print(f"Verified {source['newsroom']}: {source['title']} ({source['published_at']})", flush=True)
            script = build_script(sources, day, folder / "writing", previous_reel=previous_reel, replay=replay)
            if replay:
                script["replay_source_run"] = os.getenv("REPLAY_SOURCE_RUN", "")
            dump(folder / "script.json", script)
        render(script, folder, pilot=pilot, recent_assets=ledger.recent_assets(day))
    validate_artifact(folder, day, pilot=pilot, replay=replay)
    if publish:
        publication_guard(day, pilot, edition=edition, replay=replay)
    for _ in range(6):
        with ExitStack() as stack:
            files = {key: (name, stack.enter_context((folder / name).open("rb"))) for key, (name, _) in FILES.items()}
            response = requests.post(base + "/api/evening-briefing-artifact", headers=headers,
                params={"date": day, "edition": edition, "publish": str(publish).lower(), "pilot": str(pilot).lower(),
                        "replay": str(replay).lower(), "youtube": str(youtube).lower()},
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
    result = wait_for_publication(base, headers, response.json()["job_id"], ledger, day, folder)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
