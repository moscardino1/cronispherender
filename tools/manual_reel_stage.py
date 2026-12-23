"""Exact same-day exports, stored only in a configured private GitHub repository."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryFile
from zipfile import ZipFile

from tools.evening_publish import FILES
from tools.evening_render import digest
from tools.hot_white_staging import GitHubStaging, unpack
from tools.scheduled_photo_card import PHOTO_FIELD

RUN_ID = re.compile(r"[1-9][0-9]{0,19}\Z")
ASSET = "reviewed-reel.zip"
MANIFEST = "reviewed-reel.json"
FIELDS = {**FILES, **PHOTO_FIELD}
LIMITS = {name: limit for name, limit in FIELDS.values()}
REQUIRED = set(LIMITS) | {MANIFEST}


def require_run_id(run_id):
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("Enter the numeric run ID of an exact same-day export")


class PrivateReels(GitHubStaging):
    def __init__(self):
        super().__init__(os.getenv("REEL_PRIVATE_REPO", ""), os.getenv("REEL_PRIVATE_TOKEN", ""))
        info = self.read("")
        if info.get("private") is not True or self.repo.lower() == os.getenv("GITHUB_REPOSITORY", "").lower():
            raise ValueError("Reel review requires a separate private repository")
        self.branch = info["default_branch"]

    def release(self, tag):
        # Search draft releases across pages. A published release is never a review source.
        for page in range(1, 11):
            rows = self.read("/releases", params={"per_page": 100, "page": page})
            matches = [row for row in rows if row.get("tag_name") == tag]
            if matches:
                if len(matches) != 1 or matches[0].get("draft") is not True:
                    raise ValueError("Unexpected private Reel draft state")
                return matches[0]
            if len(rows) < 100:
                return None
        raise ValueError("Private Reel staging index exceeds the search limit")

    def save(self, folder, day, slot, run_id):
        require_run_id(run_id)
        tag = f"one-reel-{day}-{slot}-{run_id}"
        if self.release(tag):
            raise ValueError("Exact run already has a private draft. Resume its run ID.")
        with TemporaryFile() as pack:
            write_archive(pack, folder, day, slot, run_id)
            pack.seek(0)
            release = self.request("POST", self.base + "/releases", json={
                "tag_name": tag, "name": tag, "draft": True, "target_commitish": self.branch,
            }).json()
            if release.get("draft") is not True or release.get("tag_name") != tag:
                raise ValueError("GitHub did not create the requested private draft")
            url = f"https://uploads.github.com/repos/{self.repo}/releases/{int(release['id'])}/assets"
            self.request("POST", url, params={"name": ASSET}, data=pack, headers={"Content-Type": "application/zip"})

    def restore(self, folder, day, slot, run_id):
        require_run_id(run_id)
        release = self.release(f"one-reel-{day}-{slot}-{run_id}")
        if release is None:
            raise ValueError("No compatible same-day private Reel export. Start an explicit fresh build.")
        assets = self.read(f"/releases/{int(release['id'])}/assets")
        if len(assets) != 1 or assets[0]["name"] != ASSET or assets[0]["state"] != "uploaded":
            raise ValueError("Private Reel draft has no exact completed export")
        payload = self.download(f"/releases/assets/{int(assets[0]['id'])}")
        unpack(payload, folder, {**LIMITS, MANIFEST: 4096}, REQUIRED)
        actual = json.loads((folder / MANIFEST).read_text())
        if actual != binding(folder, day, slot, run_id):
            raise ValueError("Private Reel provenance or export bytes changed")

    def music_kit(self):
        asset = os.getenv("NAUTICO_PRIVATE_ASSET_ID", "")
        digest_value = os.getenv("NAUTICO_KIT_SHA256", "")
        if not asset or not digest_value:
            return None
        require_run_id(asset)
        payload = self.download(f"/releases/assets/{asset}", limit=50_000_000)
        if sha256(payload).hexdigest() != digest_value:
            raise ValueError("Nautico kit does not match the approved digest")
        return payload


def binding(folder, day, slot, run_id, *, limits=LIMITS):
    require_run_id(run_id or "")
    paths = {name: Path(folder) / name for name in limits}
    for name, path in paths.items():
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limits[name]:
            raise ValueError(f"Missing or invalid exact Reel export file {name}")
    return {"run_id": run_id, "date": day, "slot": slot, "files": {
        name: digest(path) for name, path in paths.items()
    }}



def write_archive(pack, folder, day, slot, run_id, *, limits=LIMITS):
    manifest = binding(folder, day, slot, run_id, limits=limits)
    with ZipFile(pack, "w") as archive:
        for name in sorted(limits):
            archive.write(folder / name, name)
        archive.writestr(MANIFEST, json.dumps(manifest))
