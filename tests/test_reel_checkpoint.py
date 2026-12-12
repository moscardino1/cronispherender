"""Offline checkpoint provenance and staged validation."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
import requests
import yaml

from tools import reel_checkpoint as cp
from tests.test_forced_news_sources import runner

DAY = "2026-12-12"


def archive(name, provenance, payload=b"saved script", *, corrupt=False):
    record = {"key": name, "files": {"script.json": {
        "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}}}
    if provenance is not None:
        record["provenance"] = provenance
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        output.writestr("checkpoint.json", json.dumps(record))
        output.writestr("script.json", payload + (b"!" if corrupt else b""))
    return buffer.getvalue()


@pytest.mark.parametrize("event,value,expected", [
    ("schedule", "", "publish"),
    ("workflow_dispatch", "true", "publish"),
    ("workflow_dispatch", "false", "preview"),
    ("workflow_dispatch", "", "preview"),
    ("workflow_run", "true", "preview"),
    ("", "true", "preview"),
])
def test_pack_uses_workflow_intent(monkeypatch, tmp_path, event, value, expected):
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("CHECKPOINT_PUBLISH_INPUT", value)
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "script.json").write_text("{}")
    path = tmp_path / "saved.zip"
    assert cp.pack(folder, path, "fixture")
    with ZipFile(path) as saved:
        assert json.loads(saved.read("checkpoint.json"))["provenance"] == expected


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("scenario,publish,accepted", [
    ("newer_preview_marker", True, 1),
    ("preview_run", True, None),
    ("run_lookup_failure", True, None),
    ("unmarked", True, None),
    ("no_producer", True, None),
    ("scheduled", True, 1),
    ("preview_marker", False, 1),
    ("publish_marker", False, 1),
    ("unmarked", False, 1),
    ("invalid_digest", True, None),
    ("expired", True, None),
    ("wrong_name", True, None),
    ("too_old", True, None),
])
def test_restore_provenance_and_guards(explicit, scenario, publish, accepted, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    name = cp.key("hot", DAY)
    items = [{"id": 1, "name": name, "created_at": DAY + "T16:00:00Z", "workflow_run": {"id": 42}}]
    payloads = {1: archive(name, None if scenario == "unmarked" else
                           "preview" if scenario == "preview_marker" else "publish",
                           corrupt=scenario == "invalid_digest")}
    if scenario == "newer_preview_marker":
        items.append({**items[0], "id": 2})
        payloads[2] = archive(name, "preview", payload=b"private script")
    if scenario == "expired":
        items[0]["expired"] = True
    if scenario == "wrong_name":
        items[0]["name"] = name + "-wrong"
    if scenario == "too_old":
        items[0]["created_at"] = DAY + "T06:00:00Z"
    if scenario == "no_producer":
        # Explicit restore must also reject an inconsistent producer association.
        if explicit:
            items[0]["workflow_run"] = {"id": 43}
        else:
            items[0].pop("workflow_run")
    def get(url, **options):
        if url.endswith("/artifacts"):
            return Mock(json=lambda: {"artifacts": items})
        assert url.endswith("/actions/runs/42")
        if scenario == "run_lookup_failure":
            raise requests.Timeout()
        return Mock(json=lambda: {"id": 42, "event": "schedule" if scenario == "scheduled" else "workflow_dispatch",
                                  "display_title": "[preview] Hot News" if scenario == "preview_run" else "[publish] Hot News"})
    def download(url, headers):
        artifact_id = int(url.split("/")[-2])
        outer = BytesIO()
        with ZipFile(outer, "w") as wrapped:
            wrapped.writestr("checkpoint.zip", payloads[artifact_id])
        return outer.getvalue()
    monkeypatch.setattr(cp.requests, "get", get)
    monkeypatch.setattr(cp, "download_artifact", download)
    work = tmp_path / "working"
    work.mkdir()
    (work / "script.json").write_bytes(b"original")
    kwargs = {"publish_intent": publish, "not_before": DAY + "T15:00:00Z"}
    result = cp.restore_run("hot", DAY, work, 42, **kwargs) if explicit else cp.restore("hot", DAY, work, **kwargs)
    assert result is (accepted is not None)
    if accepted:
        assert (work / "script.json").read_bytes() == b"saved script"
        assert json.loads((work / cp.RESTORED_MARKER).read_text())["provenance"] == ("publish" if publish else "preview")
    else:
        assert sorted(path.name for path in work.iterdir()) == ["script.json"]
        assert (work / "script.json").read_bytes() == b"original"


def test_preview_restore_cannot_be_laundered_by_a_publish_repack(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    work = tmp_path / "restored"
    cp.unpack(archive("source", "preview"), work, "source")
    for target, expected in [(work, "preview"), (tmp_path / "clean", "publish")]:
        target.mkdir(exist_ok=True)
        (target / "sources.json").write_text("[]")
        output = tmp_path / f"{target.name}.zip"
        assert cp.pack(target, output, "fixture")
        with ZipFile(output) as saved:
            assert json.loads(saved.read("checkpoint.json"))["provenance"] == expected
            assert cp.RESTORED_MARKER not in saved.namelist()


@pytest.mark.parametrize("workflow", [
    "daily-hot-news", "daily-youtube-summary", "daily-tech-files", "daily-tech-backup",
    "daily-tech-history", "tech-drawn",
])
def test_checkpoint_producers_receive_the_real_dispatch_input(workflow):
    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / (workflow + ".yml")
    spec = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert "[preview]" in spec["run-name"] and "[publish]" in spec["run-name"]
    for job in spec["jobs"].values():
        for step in job.get("steps", []):
            if "tools.reel_checkpoint" in step.get("run", ""):
                assert step["env"]["CHECKPOINT_PUBLISH_INPUT"] == "${{ inputs.publish }}"


def test_staged_check_rejects_all_writes_when_destination_conflicts(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "stock").write_bytes(b"regular file")
    buffer = BytesIO()
    files = {"script.json": b"replace", "stock/clip_00.mp4": b"clip"}
    with ZipFile(buffer, "w") as staged:
        for filename, payload in files.items():
            staged.writestr(filename, payload)
        staged.writestr("checkpoint.json", json.dumps({"key": "fixture", "provenance": "publish", "files": {
            filename: {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
            for filename, payload in files.items()}}))
    with pytest.raises(ValueError, match="Unsafe checkpoint destination"):
        cp.unpack(buffer.getvalue(), folder, "fixture", publish_intent=True, producer=42)
    assert [path.name for path in folder.iterdir()] == ["stock"]
    assert (folder / "stock").read_bytes() == b"regular file"


@pytest.mark.parametrize("event,publish,source_run", [
    ("schedule", True, ""),
    ("workflow_dispatch", True, "123"),
    ("workflow_dispatch", False, ""),
])
def test_evening_entry_point_passes_its_publish_intent(runner, monkeypatch, event, publish, source_run):
    from tools import run_evening_briefing_job as job

    monkeypatch.setenv("REEL_EDITION", "tech_files")
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("PUBLISH_EVENING", str(publish).lower())
    monkeypatch.setenv("REPLAY_SOURCE_RUN", source_run)
    class AtRestore(Exception):
        pass
    restore = runner["restore_run" if source_run else "restore"]
    restore.side_effect = AtRestore
    with pytest.raises(AtRestore):
        job.main()
    assert restore.call_args.kwargs == {"publish_intent": publish}
