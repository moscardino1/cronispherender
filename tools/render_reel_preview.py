"""Short-lived, private Render storage for previews from the main GitHub workflow."""
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryFile, NamedTemporaryFile, gettempdir
from zipfile import BadZipFile, ZipFile

import requests

from tools.manual_reel import SERIES, WORKFLOW
from tools.manual_reel_stage import ASSET, LIMITS, MANIFEST, REQUIRED, require_run_id, write_archive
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


class RenderReels:
    def __init__(self, base):
        self.base = base.rstrip("/")
        if self.base != "https://cronisphere-news-bot.onrender.com":
            raise ValueError("Preview storage must use the approved Render service")

    def music_kit(self):
        return None  # This Render trial uses voice only.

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


def authorized_upload(token, run_id, commit):
    import jwt

    if not token or not commit or len(token) > 16_384:
        return False
    try:
        key = github_keys().get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key, algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE,
                            options={"require": ["exp", "iat", "nbf", "iss", "aud"]})
    except jwt.PyJWTError:
        return False
    expected = {"repository_id": REPOSITORY_ID, "workflow_ref": WORKFLOW_REF,
                "ref": "refs/heads/main", "event_name": "workflow_dispatch", "run_attempt": "1",
                "environment": "cronisphere-reel-preview", "run_id": run_id, "sha": commit}
    return all(claims.get(field) == value for field, value in expected.items())


def archive_manifest(path, run_id):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if {entry.filename for entry in entries} != REQUIRED or len(entries) != len(REQUIRED):
            raise ValueError("Unexpected preview archive members")
        if any(not 0 < entry.file_size <= FILES[entry.filename] or entry.is_dir()
               or (entry.external_attr >> 16 & 0o170000) == 0o120000 for entry in entries):
            raise ValueError("Invalid preview archive member")
        manifest = json.loads(archive.read(MANIFEST))
        if (not isinstance(manifest, dict) or set(manifest) != {"run_id", "date", "slot", "files"}
                or manifest["run_id"] != run_id or not isinstance(manifest["files"], dict)
                or set(manifest["files"]) != set(LIMITS)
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
