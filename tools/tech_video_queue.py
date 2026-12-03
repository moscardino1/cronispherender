"""Prepare ahead and restore exact reviewed videos from private Actions artifacts."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

import requests

from tools.tech_video_editor import ROOT, digest, policy_digest


def artifact_name(day, token=None):
    from tools.tech_history import load_catalog, select_episode
    episode, _ = select_episode(day, load_catalog(), token=token)
    # An unrelated catalog append does not invalidate an already prepared day.
    # Any relevant editor/renderer/protocol change does invalidate its video.
    files = ("tech_history.py", "tech_video_editor.py", "tech_video_review.py", "reel_visuals.py", "reel_opening.py",
             "video_briefing.py", "reel_credits.py", "tech_history_branding.py", "tech_history_artifact.py",
             "youtube_daily.py", "openrouter_client.py", "compositor.py", "narration_pacing.py", "wikipedia_origins.py")
    fingerprint = digest([episode, policy_digest(), *[(ROOT / "tools" / p).read_text() for p in files]])
    return f"tech-ready-{day.isoformat()}-{fingerprint[:16]}"


def extract_ready(payload, folder):
    from tools.tech_history_artifact import FILES
    limits = dict(FILES.values())
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        entries = archive.infolist()
        if len(entries) != len(limits) or {e.filename for e in entries} != set(limits):
            raise ValueError("Ready artifact must contain only the fixed files, without paths")
        for entry in entries:
            if (entry.is_dir() or (entry.external_attr >> 16) & 0o170000 == 0o120000
                    or not 0 < entry.file_size <= limits[entry.filename]):
                raise ValueError("Invalid/oversized ready artifact entry")
            # Never extract paths supplied by an archive; write fixed names only.
            with archive.open(entry) as source, (folder / entry.filename).open("wb") as target:
                remaining = limits[entry.filename]
                while chunk := source.read(min(262144, remaining + 1)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError("Expanded artifact exceeds size limit")
                    target.write(chunk)


def restore_ready(day, folder, token=None):
    from tools.tech_history_artifact import FILES, MAX_UPLOAD, validate_artifact
    token = token or os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return False
    name = artifact_name(day, token=token)
    base = f"https://api.github.com/repos/{repo}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    try:
        response = requests.get(base + "/actions/artifacts", headers=headers,
                                params={"name": name, "per_page": 30}, timeout=(5, 25))
        response.raise_for_status()
        artifacts = sorted(response.json().get("artifacts", []), key=lambda a: a.get("id", 0), reverse=True)
    except (requests.RequestException, ValueError, TypeError):
        print("Ready queue lookup unavailable; production may prepare a fresh reviewed video.", flush=True)
        return False
    for artifact in artifacts[:3]:
        if artifact.get("name") != name or artifact.get("expired") or type(artifact.get("id")) is not int:
            continue
        try:
            with requests.get(base + f"/actions/artifacts/{artifact['id']}/zip", headers=headers,
                              timeout=(5, 60), stream=True) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_content(262144):
                    data.extend(chunk)
                    if len(data) > MAX_UPLOAD:
                        raise ValueError("Ready download exceeds size limit")
            with tempfile.TemporaryDirectory(prefix="tech-ready-") as temporary:
                staged = Path(temporary)
                extract_ready(data, staged)
                validate_artifact(staged, day.isoformat(), token=token)
                folder.mkdir(parents=True, exist_ok=True)
                for filename, _ in FILES.values():
                    shutil.copyfile(staged / filename, folder / filename)
            print(f"Restored reviewed ready video {name} (artifact {artifact['id']}).", flush=True)
            return True
        except (requests.RequestException, ValueError, RuntimeError, OSError, KeyError, zipfile.BadZipFile):
            print(f"Ready artifact {artifact['id']} rejected; trying another prepared copy.", flush=True)
    return False


def main():
    from tools.tech_history import TZ, load_catalog, select_episode, render_episode
    from tools.tech_history_artifact import validate_artifact
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--offset", type=int, choices=range(3), default=0)
    parser.add_argument("--output", type=Path, default=Path("output/tech_history"))
    args = parser.parse_args()
    day = args.date or datetime.now(TZ).date() + timedelta(days=args.offset)
    folder = args.output / day.isoformat()
    token = os.getenv("GITHUB_TOKEN")
    name = artifact_name(day, token=token)
    output = os.getenv("GITHUB_OUTPUT")
    if output:
        with open(output, "a") as stream:
            stream.write(f"date={day.isoformat()}\nartifact_name={name}\n")
    created = not restore_ready(day, folder, token=token)
    if created:
        episode, _ = select_episode(day, load_catalog(), token=token)
        render_episode(episode, day.isoformat(), folder, token=token)
        validate_artifact(folder, day.isoformat(), token=token)
    if output:
        with open(output, "a") as stream:
            stream.write(f"created={str(created).lower()}\n")
    print(json.dumps({"date": day.isoformat(), "ready": True, "artifact_name": name,
                      "created": created, "published": False}), flush=True)


if __name__ == "__main__":
    main()
