"""Short-lived, private Render storage for previews from the main GitHub workflow."""
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryFile, NamedTemporaryFile, gettempdir
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

import requests

from tools.manual_reel import SERIES, WORKFLOW
from tools.manual_reel_stage import ASSET, LIMITS, MANIFEST, require_run_id, write_archive
from tools.publishing_window import TZ

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "cronisphere-render-private-reel-preview"
WORKFLOW_REF = f"moscardino1/cronispherender/{WORKFLOW}@refs/heads/main"
REPOSITORY_ID = "1228342850"
ROUTE = "/api/private-reel-previews"
FILES = {**LIMITS, MANIFEST: 4096}
MAX_UPLOAD = sum(FILES.values()) + 100_000
STORAGE = Path(gettempdir()) / "cronisphere-private-reel-previews"
MAX_STORAGE = 4 * MAX_UPLOAD
MUSIC_URL = ("https://github.com/moscardino1/cronispherender/releases/download/"
             "nautico-excerpts-v2/nautico-excerpts-v2.zip")
MUSIC_BYTES = 33_376_948
MUSIC_SHA256 = "721be5a8398aba15025e93f6e5f591af62682ae883c55232bb4733ee237f7804"
MUSIC_DOWNLOAD_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}


class RenderReels:
    def __init__(self, base):
        self.base = base.rstrip("/")
        if self.base != "https://cronisphere-news-bot.onrender.com":
            raise ValueError("Preview storage must use the approved Render service")

    def music_kit(self):
        # The approved public release contains excerpts only, with no credentials.
        try:
            with requests.get(MUSIC_URL, stream=True, timeout=(5, 30), allow_redirects=False) as reply:
                target = urlsplit(reply.headers.get("Location", ""))
                if (reply.status_code not in {301, 302, 303, 307, 308} or target.scheme != "https"
                        or target.netloc not in MUSIC_DOWNLOAD_HOSTS):
                    raise ValueError("Unexpected music asset download route")
            with requests.get(target.geturl(), stream=True, timeout=(5, 45), allow_redirects=False) as reply:
                if reply.status_code != 200:
                    raise ValueError("Nautico release download unavailable")
                payload = bytearray()
                for chunk in reply.iter_content(256 * 1024):
                    if len(payload) + len(chunk) > MUSIC_BYTES:
                        raise ValueError("Nautico release size exceeded")
                    payload.extend(chunk)
        except requests.RequestException:
            # Do not log the short-lived release redirect URL.
            raise RuntimeError("Nautico release download failed") from None
        if len(payload) != MUSIC_BYTES or sha256(payload).hexdigest() != MUSIC_SHA256:
            raise ValueError("Nautico release does not match the approved bytes")
        return bytes(payload)

    @staticmethod
    def verify_music(folder, artifact):
        from tools.manual_reel import Held
        from tools.nautico_music import valid_pick

        quality = artifact["quality"]
        music = artifact["script"]["nautico_music"]
        if not valid_pick(music):
            raise Held("MUSIC_NOT_APPLIED")
        video = folder / "evening-briefing.mp4"
        if (quality.get("audio") != "audible" or quality.get("nautico_music") != music
                or quality.get("sha256") != sha256(video.read_bytes()).hexdigest()):
            raise ValueError("Encoded preview is not bound to its verified music metadata")
        result = subprocess.run(["ffmpeg", "-hide_banner", "-xerror", "-i", video, "-map", "0:a:0", "-vn",
                                 "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                                check=True, capture_output=True, text=True, timeout=90)
        stats, _ = json.JSONDecoder().raw_decode(result.stderr[result.stderr.rfind("{"):])
        peak = float(stats["input_tp"])
        if not math.isfinite(peak) or not -45 < peak <= -1:
            raise ValueError("Decoded preview audio does not have safe true-peak headroom")
        return peak

    def save(self, folder, day, slot, run_id):
        require_run_id(run_id)
        url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
        key = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        with TemporaryFile() as pack:
            write_archive(pack, folder, day, slot, run_id)
            expected_bytes = pack.tell()
            pack.seek(0)
            try:
                token_response = requests.get(url, params={"audience": AUDIENCE},
                    headers={"Authorization": f"Bearer {key}"}, allow_redirects=False, timeout=(5, 15))
                token_response.raise_for_status()
                token = token_response.json()["value"]
                response = requests.post(self.base + f"{ROUTE}/{run_id}", data=pack, headers={
                    "Authorization": f"Bearer {token}", "Content-Type": "application/zip",
                }, allow_redirects=False, timeout=(10, 120))
                receipt = response.json()
            except (requests.RequestException, KeyError, ValueError):
                raise RuntimeError("Render did not confirm the private preview upload") from None
        if (response.status_code != 201 or receipt != {
                "stored": True, "run_id": run_id, "bytes": expected_bytes, "slot": slot, "date": day}):
            raise RuntimeError(f"Render private preview storage did not confirm the export (HTTP {response.status_code})")


@lru_cache(maxsize=1)
def github_keys():
    from jwt import PyJWKClient

    return PyJWKClient(ISSUER + "/.well-known/jwks", timeout=5)


def authorized_action(token, run_id, commit, *, audience, workflow, environment, actor_id=None):
    import jwt

    if not token or not commit or len(token) > 16_384:
        return False
    try:
        key = github_keys().get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=ISSUER, audience=audience,
                            options={"require": ["exp", "iat", "nbf", "iss", "aud"]})
    except jwt.PyJWTError:
        return False
    expected = {"repository_id": REPOSITORY_ID, "workflow_ref": workflow,
                "ref": "refs/heads/main", "event_name": "workflow_dispatch", "run_attempt": "1",
                "environment": environment, "run_id": run_id, "sha": commit}
    if actor_id is not None:
        expected["actor_id"] = actor_id
    return all(claims.get(field) == value for field, value in expected.items())


def authorized_upload(token, run_id, commit):
    return authorized_action(token, run_id, commit, audience=AUDIENCE, workflow=WORKFLOW_REF,
                             environment="cronisphere-reel-preview")


def archive_manifest(path, run_id, *, optional=None, required_optional=(), max_total_bytes=None):
    optional = optional or {}
    file_limits = FILES | optional
    with ZipFile(path) as archive:
        entries = archive.infolist()
        present = {entry.filename for entry in entries}
        required_optional = set(required_optional)
        if not required_optional <= optional.keys():
            raise ValueError("Required preview sidecar lacks an explicit byte limit")
        limits = {**LIMITS, **{name: cap for name, cap in optional.items()
                               if name in present or name in required_optional}}
        wanted = set(limits) | {MANIFEST}
        if (present != wanted or len(entries) != len(wanted)
                or not required_optional <= present):
            raise ValueError("Unexpected preview archive members")
        total_limit = max_total_bytes if max_total_bytes is not None else sum(file_limits.values())
        if sum(entry.file_size for entry in entries) > total_limit:
            raise ValueError("Preview archive exceeds its uncompressed byte limit")
        if any(not 0 < entry.file_size <= file_limits[entry.filename] or entry.is_dir()
               or (entry.external_attr >> 16 & 0o170000) == 0o120000 for entry in entries):
            raise ValueError("Invalid preview archive member")
        manifest = json.loads(archive.read(MANIFEST))
        if (not isinstance(manifest, dict) or set(manifest) != {"run_id", "date", "slot", "files"}
                or manifest["run_id"] != run_id or not isinstance(manifest["files"], dict)
                or set(manifest["files"]) != set(limits)
                or manifest["slot"] not in {route[0] for route in SERIES.values()}
                or manifest["date"] != datetime.now(TZ).date().isoformat()):
            raise ValueError("Preview manifest does not match this run")
        for name, expected in manifest["files"].items():
            fingerprint = sha256()
            with archive.open(name) as item:
                for block in iter(lambda: item.read(256 * 1024), b""):
                    fingerprint.update(block)
            if fingerprint.hexdigest() != expected:
                raise ValueError("Preview member differs from its digest")
        return manifest


def register(app):
    from flask import jsonify, request, send_file

    @app.post(ROUTE + "/<run_id>")
    def store_render_preview(run_id):
        try:
            require_run_id(run_id)
        except ValueError:
            return jsonify({"stored": False}), 404
        prefix, _, token = request.headers.get("Authorization", "").partition(" ")
        if prefix.lower() != "bearer" or not authorized_upload(token, run_id, os.getenv("RENDER_GIT_COMMIT")):
            return jsonify({"stored": False}), 403
        length = request.content_length
        if request.mimetype != "application/zip" or length is None or not 0 < length <= MAX_UPLOAD:
            return jsonify({"stored": False}), 413
        STORAGE.mkdir(mode=0o700, exist_ok=True)
        archive_path = STORAGE / f"{run_id}.zip"
        if archive_path.exists():
            return jsonify({"stored": False}), 409
        if sum(path.stat().st_size for path in STORAGE.glob("*.zip")) + length > MAX_STORAGE:
            return jsonify({"stored": False}), 507
        with NamedTemporaryFile(dir=STORAGE) as upload:
            try:
                shutil.copyfileobj(request.stream, upload, length=256 * 1024)
                upload.flush()
                if upload.tell() != length:
                    raise ValueError("Preview upload was truncated")
                manifest = archive_manifest(upload.name, run_id)
                os.link(upload.name, archive_path)
            except FileExistsError:
                return jsonify({"stored": False}), 409
            except (BadZipFile, KeyError, TypeError, ValueError):
                return jsonify({"stored": False}), 400
        return jsonify({"stored": True, "run_id": run_id, "bytes": length,
                        "slot": manifest["slot"], "date": manifest["date"]}), 201

    @app.get(ROUTE + "/<run_id>")
    def download_render_preview(run_id):
        from tools.dashboard import dashboard_authorized

        try:
            require_run_id(run_id)
        except ValueError:
            return jsonify({"ok": False}), 404
        if not dashboard_authorized(request.headers.get("X-Dashboard-Secret")):
            return jsonify({"ok": False}), 404
        path = STORAGE / f"{run_id}.zip"
        if not path.is_file():
            return jsonify({"ok": False}), 404
        response = send_file(path, mimetype="application/zip", as_attachment=True, download_name=f"{run_id}-{ASSET}")
        response.headers["Cache-Control"] = "private, no-store"
        return response



def stage_verification_fixture(root):
    from tools.nautico_music import MISSING
    from tools.reel_run_result import emit

    folders = [path for path in root.iterdir() if not path.is_symlink() and
               path.is_dir() and (path / "prepublish_qa.json").is_file()]
    if len(folders) != 1:
        raise ValueError("Expected one rendered verification fixture")
    folder = folders[0]
    quality = json.loads((folder / "video_quality.json").read_text())
    script = json.loads((folder / "script.json").read_text())
    if (not quality.get("passed") or quality.get("nautico_music") != MISSING
            or script.get("version") != "fixture" or script.get("edition") != "tech_files"):
        raise ValueError("Expected a validated synthetic voice-only Tech Files fixture")
    run_id = os.environ["GITHUB_RUN_ID"]
    day = datetime.now(TZ).date().isoformat()
    RenderReels(os.environ["REEL_PREVIEW_RENDER_URL"]).save(folder, day, "tech_files", run_id)
    emit(f"PREVIEW {day}-tech_files reviewed_run_id={run_id} music={MISSING} fixture=true")


if __name__ == "__main__":
    from sys import argv

    stage_verification_fixture(Path(argv[1]))
