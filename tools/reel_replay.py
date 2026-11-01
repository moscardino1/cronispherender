"""Read original reporting from a selected failed run for an explicit catch-up."""
from datetime import date, datetime, time
import hashlib
from io import BytesIO
import json
import re
import zipfile

import requests

from tools.evening_sources import TZ, validate_source


def validate_replay_source(source, day):
    raw = source.get("retrieved_at")
    if raw:
        reference = datetime.fromisoformat(raw)
        if reference.tzinfo is None or reference.astimezone(TZ).date() != date.fromisoformat(day):
            raise ValueError("Archived report was not collected on the original editorial day")
    elif source.get("edition", "after_close") == "after_close":
        reference = datetime.combine(date.fromisoformat(day), time.max, tzinfo=TZ)
    else:
        raise ValueError("Archived reporting needs its original retrieval timestamp")
    return validate_source(source, day, now=reference)


def archived_sources(run_id, kind, day, token, repo, *, restore_folder=None):
    """Read archived reports; optionally restore validated media stages, never code."""
    if not str(run_id).isdigit() or kind not in {"news", "tech_files", "tech_backup"} or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("A source workflow run and supported replay slot are required")
    date.fromisoformat(day)
    base = f"https://api.github.com/repos/{repo}"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
    response = requests.get(base + f"/actions/runs/{run_id}/artifacts", headers=headers, timeout=(5, 25))
    response.raise_for_status()
    pattern = re.compile(rf"reel-work-{re.escape(kind)}-{re.escape(day)}-[a-f0-9]{{16}}")
    candidates = [a for a in response.json().get("artifacts", [])
                  if not a.get("expired") and pattern.fullmatch(a.get("name", ""))]
    if not candidates:
        raise RuntimeError("Original reporting checkpoint is missing or expired; no replay produced")
    artifact = max(candidates, key=lambda a: a["id"])
    payload = bytearray()
    with requests.get(base + f"/actions/artifacts/{artifact['id']}/zip", headers=headers,
                      stream=True, timeout=(5, 45)) as download:
        download.raise_for_status()
        for chunk in download.iter_content(262144):
            payload.extend(chunk)
            if len(payload) > 41_000_000:
                raise ValueError("Archived source checkpoint exceeds its limit")
    with zipfile.ZipFile(BytesIO(payload)) as outer:
        if outer.namelist() != ["checkpoint.zip"] or outer.infolist()[0].file_size > 40_000_000:
            raise ValueError("Unexpected archived checkpoint wrapper")
        checkpoint = outer.read("checkpoint.zip")
        with zipfile.ZipFile(BytesIO(checkpoint)) as inner:
            for name in ("checkpoint.json", "sources.json"):
                if inner.getinfo(name).file_size > 1_000_000:
                    raise ValueError("Archived reporting JSON is oversized")
            manifest = json.loads(inner.read("checkpoint.json"))
            raw = inner.read("sources.json")
            expected = manifest["files"]["sources.json"]
            if (manifest["key"] != artifact["name"] or len(raw) != expected["bytes"]
                    or hashlib.sha256(raw).hexdigest() != expected["sha256"]):
                raise ValueError("Archived reporting checksum/date mismatch")
            sources = json.loads(raw)
    if not isinstance(sources, list) or len(sources) < 2:
        raise ValueError("Replay requires the original independent reports")
    editions = {"news": {"after_close", "daily_news"}, "tech_files": {"tech_files"}, "tech_backup": {"tech_backup"}}
    for source in sources:
        if source.get("edition", "after_close") not in editions[kind]:
            raise ValueError("Archived reporting belongs to a different editorial slot")
        validate_replay_source(source, day)
    if restore_folder is not None:
        from tools.reel_checkpoint import unpack
        unpack(checkpoint, restore_folder, artifact["name"])
    print(f"Verified archived reporting from run {run_id}, editorial date {day}.", flush=True)
    return sources
