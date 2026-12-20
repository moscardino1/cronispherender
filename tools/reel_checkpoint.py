"""Small private Actions checkpoints; failed jobs resume verified local stages."""
from datetime import date, datetime
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
import time
import zipfile

import requests

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 40_000_000
RESTORED_MARKER = ".reel-restored-from.json"
KINDS = {"origins", "news", "hot", "tech_files", "tech_backup", "tech_drawn"}
FILES = {"tech-history.mp4", "evening-briefing.mp4", "tech-drawn.mp4", "episode.json", "words.json", "aligned_scenes.json", "captions.ass", "audio_manifest.json", "reel_cover.jpg", "script.json", "sources.json",
         "video_quality.json", "caption.txt", "editorial_plan.json", "speech_timing.json", "narration.mp3",
         "narration.wav", "narration_cache.json", "source_end_card.png", "source_end_card.json", "series_end_card.png", "production_failure.json",
         "visual_revision.json", "headline_evidence.json", "source_evidence.json", "prepublish_qa.json", "delivery_queue.json",
         "cover_footage_frame.jpg"}


def allowed(name, checkpoint=""):
    if checkpoint.startswith("reel-work-tech_files-"):
        if name in {"files-white.json", "card_plan.json", "card_assets.json", "cleared_visuals.json", "white-meme-policy.json"} or re.fullmatch(r"files-asset-[0-4]", name):
            return True
    return (name in FILES or bool(re.fullmatch(r"stock/clip_\d{2}(?:\.review)?\.(?:mp4|json)", name))
            or bool(re.fullmatch(r"visual_review/scene_\d+/finished_[0-9a-f]{16}/finished_\d+(?:_frame_\d+)?\.jpg", name))
            or bool(re.fullmatch(r"(?:writing/)?(?:[a-z0-9_-]+/)*[a-z0-9_-]+\.json", name))
            and name.split("/")[0] in {"writing", "visual_review", "final_review", "visual_diagnostics"})


def key(kind, day):
    if kind not in KINDS:
        raise ValueError("Unsupported checkpoint kind")
    date.fromisoformat(day)
    paths = [ROOT / "tools" / name for name in (
        "reel_checkpoint.py", "tech_history.py", "tech_video_editor.py", "tech_video_review.py", "reel_visuals.py", "reel_opening.py",
        "evening_script.py", "evening_render.py", "evening_sources.py", "daily_news_sources.py", "reel_formats.py",
        "video_briefing.py", "reel_credits.py", "tech_history_branding.py", "narration_pacing.py", "reel_speech.py",
        "openrouter_client.py", "groq_client.py", "brand.py", "prepublish_qa.py", "post_contract.py",
        "reel_editorial_retry.py", "reel_creative.py", "visual_subject_plan.py", "tech_video_query_plan.py", "tech_video_attempts.py")]
    paths += list((ROOT / "editorial/prompts").glob("*reel*.md"))
    paths += list((ROOT / "editorial/prompts").glob("tech_video*.md"))
    paths += list((ROOT / "editorial/prompts").glob("evening*.md"))
    paths += [ROOT / "editorial" / name for name in ("tech_history.json", "tech_video_policy.json", "daily_news.json", "reel_creative_experiment.json")]
    if kind in {"tech_files", "hot", "news", "origins", "tech_drawn"}:
        paths += [ROOT / "tools" / name for name in
                  ("white_story.py", "white_spoken.py", "white_footage.py", "white_opening_preflight.py", "white_story_meme.py")]
        for directory in ("white-story", "art", "memes"):
            paths += list((ROOT / "assets" / directory).iterdir())
    if kind == "origins":
        paths += [ROOT / "editorial/research/wikipedia_technology_stories.json", ROOT / "tools/wikipedia_origins.py"]
    if kind == "tech_drawn":
        paths += [ROOT / 'editorial/tech_drawn_topics.json', ROOT / 'tools/tech_drawn_authoring.py', ROOT / 'tools/tech_drawn_render.py']
    fingerprint = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(set(paths)))).hexdigest()[:16]
    return f"reel-work-{kind}-{day}-{fingerprint}"


def producer_provenance():
    event = os.getenv("GITHUB_EVENT_NAME")
    publish_input = os.getenv("CHECKPOINT_PUBLISH_INPUT", "").lower()
    if event == "schedule" or event == "workflow_dispatch" and publish_input == "true":
        return "publish"
    return "preview"


def restored_preview(folder):
    path = folder / RESTORED_MARKER
    if path.is_symlink():
        return True
    if not path.exists():
        return False
    try:
        return json.loads(path.read_text()).get("provenance") != "publish"
    except (OSError, ValueError, AttributeError):
        return True


def pack(folder, destination, name):
    if not folder.exists():
        return False
    publication = folder / "publication.json"
    if publication.exists() and json.loads(publication.read_text()).get("published"):
        return False
    provenance = "preview" if restored_preview(folder) else producer_provenance()
    # Prefer script/audio metadata, then a finished approved export before raw
    # clips. Otherwise a ready reel can silently lose its MP4 at the size cap
    # and need another encode/review merely to publish later.
    paths = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink() and allowed(p.relative_to(folder).as_posix(), name)]
    try:
        rotating_cover = json.loads((folder / "script.json").read_text()).get("rotating_photo_card") is not None
    except (OSError, ValueError, AttributeError):
        rotating_cover = False
    if not rotating_cover:
        paths = [p for p in paths if p != folder / "cover_footage_frame.jpg"]
    if name.startswith("reel-work-tech_files-") and (folder / "files-white.json").exists():
        from tools.files_white import export_fields, verify_binding

        verify_binding(folder)
        paths = [folder / filename for filename, _ in export_fields(folder).values()]
    elif (folder / "production_failure.json").exists():
        # Retry the alternative story, not an already exhausted footage plan.
        paths = [folder / "production_failure.json"]
    try:
        finished = json.loads((folder / "video_quality.json").read_text()).get("passed") is True
    except (OSError, ValueError, AttributeError):
        finished = False
    def priority(path):
        if path.suffix != ".mp4":
            return (0, path.name not in {"script.json", "editorial_plan.json"}, str(path))
        is_export = path.parent == folder and path.name in {"tech-history.mp4", "evening-briefing.mp4"}
        return (1 if finished and is_export else 3 if is_export else 2, False, str(path))
    paths.sort(key=priority)
    manifest, size = {}, 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            count = path.stat().st_size
            if not 0 < count or size + count > LIMIT:
                continue
            relative = path.relative_to(folder).as_posix()
            payload = path.read_bytes()
            archive.writestr(relative, payload)
            manifest[relative] = {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
            size += count
        archive.writestr("checkpoint.json", json.dumps({"key": name, "provenance": provenance, "files": manifest}))
    return bool(manifest)


def unpack(payload, folder, name, *, publish_intent=False, producer=None):
    if len(payload) > LIMIT + 1_000_000:
        raise ValueError("Checkpoint exceeds download allowance")
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        entries = archive.infolist()
        if (len(entries) > 150 or len({e.filename for e in entries}) != len(entries)
                or sum(e.file_size for e in entries) > LIMIT + 100_000):
            raise ValueError("Invalid checkpoint size or duplicate entries")
        manifest = json.loads(archive.read("checkpoint.json"))
        if manifest.get("key") != name or set(manifest["files"]) != {e.filename for e in entries} - {"checkpoint.json"}:
            raise ValueError("Checkpoint fingerprint/files mismatch")
        provenance = manifest.get("provenance", "preview")
        if provenance not in ("publish", "preview"):
            raise ValueError("Unknown checkpoint provenance")
        carried_preview = restored_preview(folder)
        if publish_intent and (provenance != "publish" or producer is None or carried_preview):
            raise ValueError("Publish restore requires corroborated publish provenance")
        with tempfile.TemporaryDirectory(prefix="reel-restore-") as temporary:
            stage = Path(temporary)
            for entry in entries:
                if entry.filename == "checkpoint.json":
                    continue
                if (not allowed(entry.filename, name) or ".." in Path(entry.filename).parts
                        or Path(entry.filename).is_absolute() or entry.is_dir()
                        or (entry.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ValueError("Unsafe checkpoint path")
                data = archive.read(entry)
                expected = manifest["files"][entry.filename]
                if len(data) != expected["bytes"] or hashlib.sha256(data).hexdigest() != expected["sha256"]:
                    raise ValueError("Checkpoint digest mismatch")
                path = stage / entry.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            # Inspect every destination before the first write.
            staged = [(path, folder / path.relative_to(stage)) for path in stage.rglob("*") if path.is_file()]
            marker = folder / RESTORED_MARKER
            for target in [marker, *(destination for _, destination in staged)]:
                if (target.is_symlink() or target.exists() and not target.is_file()
                        or any(parent.is_symlink() or parent.exists() and not parent.is_dir()
                               for parent in target.parents)):
                    raise ValueError("Unsafe checkpoint destination")
            # Unknown publishers from legacy preview restores remain preview.
            # Once a directory contains preview work it cannot be promoted.
            marker_provenance = "publish" if publish_intent and not carried_preview else "preview"
            folder.mkdir(parents=True, exist_ok=True)
            marker.write_text(json.dumps({"provenance": marker_provenance, "source_provenance": manifest.get("provenance"),
                                          "artifact": name, "run_id": producer}))
            for path, target in staged:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())


def download_artifact(url, headers):
    """Retry temporary storage failures; never retain partial bytes or log signed URLs."""
    for attempt in range(3):
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(5, 45)) as download:
                download.raise_for_status()
                payload = bytearray()
                for chunk in download.iter_content(262144):
                    payload.extend(chunk)
                    if len(payload) > LIMIT + 1_000_000:
                        raise ValueError("Checkpoint download too large")
                return bytes(payload)
        except requests.RequestException as exc:
            status = exc.response.status_code if exc.response is not None else None
            transient = status in {408, 429, 500, 502, 503, 504} or isinstance(
                exc, (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError))
            if not transient or attempt == 2:
                raise RuntimeError(f"Saved artifact download unavailable (HTTP {status or 'connection'}); "
                                   "original episode retained, no publication attempted") from None
            delay = (5, 15)[attempt]
            print(f"Temporary artifact storage failure ({status or 'connection'}); retrying in {delay}s.", flush=True)
            # Re-request the GitHub endpoint, obtaining a fresh signed storage URL.
            time.sleep(delay)


def corroborate_producer(item, base, headers, run_id=None):
    association = item.get("workflow_run")
    producer = association.get("id") if isinstance(association, dict) else None
    if run_id is not None:
        if producer is not None and str(producer) != str(run_id):
            raise ValueError("Checkpoint does not belong to the requested run")
        # The authenticated run-specific artifact listing also binds its run ID.
        producer = run_id
    if not re.fullmatch(r"[1-9][0-9]*", str(producer)):
        raise ValueError("Checkpoint has no verifiable producer")
    response = requests.get(base + f"/actions/runs/{producer}", headers=headers, timeout=(5, 20))
    response.raise_for_status()
    run = response.json()
    title = run.get("display_title") or ""
    event = run.get("event")
    if (str(run.get("id")) != str(producer) or title.startswith("[preview] ")
            or not (event == "schedule" or event == "workflow_dispatch" and title.startswith("[publish] "))):
        raise ValueError("Checkpoint producer was not a publish run")
    return int(producer)


def read_checkpoint(item, base, headers):
    payload = download_artifact(base + f"/actions/artifacts/{item['id']}/zip", headers)
    with zipfile.ZipFile(BytesIO(payload)) as outer:
        if outer.namelist() != ["checkpoint.zip"] or outer.infolist()[0].file_size > LIMIT + 1_000_000:
            raise ValueError("Unexpected checkpoint wrapper")
        return outer.read("checkpoint.zip")


def _restore_artifact(item, base, headers, folder, *, publish_intent, run_id=None):
    producer = corroborate_producer(item, base, headers, run_id) if publish_intent else None
    unpack(read_checkpoint(item, base, headers), folder, item["name"],
           publish_intent=publish_intent, producer=producer)


RESTORE_ERRORS = (requests.RequestException, ValueError, KeyError, TypeError, AttributeError, OSError,
                  RuntimeError, zipfile.BadZipFile)


def _restore_candidates(candidates, base, headers, folder, *, publish_intent, run_id=None):
    for item in sorted(candidates, key=lambda candidate: candidate["id"], reverse=True)[:2]:
        try:
            _restore_artifact(item, base, headers, folder, publish_intent=publish_intent, run_id=run_id)
        except RESTORE_ERRORS:
            continue
        print(f"Resumed verified reel stages from artifact {item['id']}; current validation still applies.", flush=True)
        return True
    return False


def _checkpoint_is_current(item, not_before):
    if not_before is None:
        return True
    try:
        created = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
        cutoff = datetime.fromisoformat(not_before.replace("Z", "+00:00"))
        return created >= cutoff
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def restore_run(kind, day, folder, run_id, not_before=None, *, publish_intent=True):
    """Resume a selected failed run; current callers validate every restored stage."""
    if kind not in KINDS or not str(run_id).isdigit():
        raise ValueError("A supported slot and numeric source run are required")
    date.fromisoformat(day)
    token, repo = os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY", "")
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return False
    base = f"https://api.github.com/repos/{repo}"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
    expected = re.compile(rf"reel-work-{re.escape(kind)}-{re.escape(day)}-[a-f0-9]{{16}}")
    try:
        response = requests.get(base + f"/actions/runs/{run_id}/artifacts", headers=headers, timeout=(5, 20))
        response.raise_for_status()
        candidates = [item for item in response.json().get("artifacts", [])
                      if not item.get("expired") and expected.fullmatch(item.get("name", ""))
                      and _checkpoint_is_current(item, not_before)]
        if _restore_candidates(candidates, base, headers, folder, publish_intent=publish_intent, run_id=run_id):
            return True
    except RESTORE_ERRORS:
        pass
    print("Selected checkpoint missing/expired/rejected; preparing a fresh reviewed reel.", flush=True)
    return False


def restore(kind, day, folder, not_before=None, *, publish_intent=True):
    token, repo = os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY", "")
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return False
    name = key(kind, day)
    base = f"https://api.github.com/repos/{repo}"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
    try:
        response = requests.get(base + "/actions/artifacts", headers=headers, params={"name": name, "per_page": 10}, timeout=(5, 20))
        response.raise_for_status()
        candidates = [item for item in response.json().get("artifacts", [])
                      if item.get("name") == name and not item.get("expired")
                      and _checkpoint_is_current(item, not_before)]
        if _restore_candidates(candidates, base, headers, folder, publish_intent=publish_intent):
            return True
    except RESTORE_ERRORS:
        pass
    print("Checkpoint missing/expired/rejected; preparing a fresh reviewed reel.", flush=True)
    return False


def checkpoint_target(kind, folder, requested_day):
    """A late job must archive its actual work day, not the clock after midnight."""
    if kind in {"origins", "tech_drawn"}:
        selected = folder / requested_day
        if not selected.exists() and folder.exists():
            candidates = []
            for path in folder.iterdir():
                try:
                    date.fromisoformat(path.name)
                except ValueError:
                    continue
                if path.is_dir() and not path.is_symlink():
                    candidates.append(path)
            if len(candidates) == 1:
                selected = candidates[0]
                return selected.name, selected
        return requested_day, selected
    try:
        actual = json.loads((folder / "script.json").read_text())["date"]
        return date.fromisoformat(actual).isoformat(), folder
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        sources = json.loads((folder / "sources.json").read_text())
        stamps = [datetime.fromisoformat(source.get("retrieved_at") or source["published_at"]) for source in sources]
        if stamps and all(stamp.tzinfo is not None for stamp in stamps):
            days = {stamp.astimezone(ZoneInfo("America/New_York")).date().isoformat() for stamp in stamps}
            if len(days) == 1:
                return days.pop(), folder
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return requested_day, folder


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=sorted(KINDS))
    parser.add_argument("--folder", type=Path, required=True)
    args = parser.parse_args()
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day = os.getenv("EDITORIAL_DATE") or datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    day, folder = checkpoint_target(args.kind, args.folder, day)
    name = key(args.kind, day)
    destination = Path("output/checkpoints") / args.kind / "checkpoint.zip"
    created = pack(folder, destination, name)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            stream.write(f"name={name}\ncreated={str(created).lower()}\npath={destination}\n")
    print(json.dumps({"checkpoint": name, "created": created}))


if __name__ == "__main__":
    main()
