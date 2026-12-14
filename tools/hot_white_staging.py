"""Explicit local staging through private draft GitHub release assets."""
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

import requests

from tools import hot_white_canary as hot
from tools.publishing_window import TZ

WORKFLOW = ".github/workflows/daily-hot-news.yml"
INPUTS = ("script.json", "sources.json", "narration.wav", "narration_cache.json", "hot-history.json")
PROVENANCE = "hot-preview.json"
ASSET = "hot-white-candidate.zip"


class StaleCandidate(ValueError):
    pass
MAX_PACK = 155_000_000


def save_preview(folder, script, run_id):
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("Hot preview requires a workflow run identity")
    files = {name: hot.digest(folder / name) for name in INPUTS}
    record = {"run_id": run_id, "day": script["date"], "slot": "hot", "script_sha256": files["script.json"],
              "saved_input_sha256": sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
              "files": files}
    hot.dump(folder / PROVENANCE, record)
    hot.dump(folder / "hot-input.json", hot.input_fingerprint(folder))
    return record


def preview_record(folder, day):
    record = json.loads((folder / PROVENANCE).read_text())
    if record.get("day") != day or record.get("slot") != "hot":
        raise ValueError("Hot preview provenance has a different date or slot")
    expected = {name: hot.digest(folder / name) for name in INPUTS}
    if (record.get("files") != expected or record.get("script_sha256") != expected["script.json"]
            or record.get("saved_input_sha256") != sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
            or not re.fullmatch(r"[1-9][0-9]*", record.get("run_id", ""))):
        raise ValueError("Hot preview provenance digest mismatch")
    return record


def unpack(payload, folder, limits, required):
    if len(payload) > MAX_PACK:
        raise ValueError("Hot staging archive exceeds size cap")
    with ZipFile(BytesIO(payload)) as archive:
        records = archive.infolist()
        names = {item.filename for item in records}
        if (len(names) != len(records) or not required <= names <= limits.keys()
                or sum(item.file_size for item in records) > MAX_PACK):
            raise ValueError("Unexpected Hot archive members")
        for item in records:
            if item.is_dir() or item.external_attr >> 16 & 0o170000 == 0o120000 or item.file_size > limits[item.filename]:
                raise ValueError("Invalid Hot archive entry")
            (folder / item.filename).write_bytes(archive.read(item))


class GitHubStaging:
    def __init__(self, repo, token):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not token:
            raise ValueError("Hot staging needs existing repository authorization")
        self.repo = repo
        self.base = "https://api.github.com/repos/" + repo
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

    def request(self, method, url, **options):
        try:
            result = requests.request(method, url, timeout=(5, 50),
                                      headers={**self.headers, **options.pop("headers", {})}, **options)
            result.raise_for_status()
            return result
        except requests.RequestException as exc:
            raise RuntimeError("GitHub Hot staging transport unavailable") from exc

    def read(self, path, **options):
        return self.request("GET", self.base + path, **options).json()

    def download(self, path, limit=MAX_PACK):
        with self.request("GET", self.base + path, headers={"Accept": "application/octet-stream"},
                          stream=True) as result:
            payload = bytearray()
            for chunk in result.iter_content(262144):
                payload.extend(chunk)
                if len(payload) > limit:
                    raise ValueError("Hot staging download exceeds size cap")
        return bytes(payload)

    def verify_preview(self, record, day, script):
        run_id = record["run_id"]
        run = self.read(f"/actions/runs/{run_id}")
        if (str(run.get("id")) != run_id or run.get("path", "").split("@")[0] != WORKFLOW
                or run.get("event") != "workflow_dispatch" or run.get("display_title") != "[preview] Hot News"
                or run.get("head_branch") != "main" or run.get("conclusion") != "success"
                or datetime.fromisoformat(run["created_at"]).astimezone(TZ).date().isoformat() != day):
            raise ValueError("Hot provenance is not a successful same-day preview from main")
        artifacts = self.read(f"/actions/runs/{run_id}/artifacts", params={"name": f"hot-review-input-{run_id}"})["artifacts"]
        matches = [a for a in artifacts if a["name"] == f"hot-review-input-{run_id}" and not a["expired"]]
        if len(matches) != 1:
            raise ValueError("Hot preview artifact missing or ambiguous")
        payload = self.download(f"/actions/artifacts/{int(matches[0]['id'])}/zip")
        with ZipFile(BytesIO(payload)) as original:
            for name in (*INPUTS, PROVENANCE):
                member = original.getinfo(name)
                if member.file_size > MAX_PACK:
                    raise ValueError("Original Hot input exceeds size cap")
                value = original.read(member)
                if name == PROVENANCE:
                    if json.loads(value) != record:
                        raise ValueError("Hot provenance differs from the original workflow artifact")
                elif sha256(value).hexdigest() != record["files"][name]:
                    raise ValueError("Hot preview input differs from the original workflow artifact")
                if name == "script.json":
                    require_reviewed_copy(json.loads(value), script)

    def draft(self, day):
        tag = f"hot-white-stage-{day}"
        releases = self.read("/releases", params={"per_page": 100})
        matches = [release for release in releases if release.get("tag_name") == tag]
        if len(matches) > 1 or matches and matches[0].get("draft") is not True:
            raise ValueError("Conflicting dated Hot staging release")
        return matches[0] if matches else None

    def discard(self, day):
        release = self.draft(day)
        if release:
            self.request("DELETE", self.base + f"/releases/{int(release['id'])}")

    def stage(self, folder, day, now):
        from tools.white_spoken import VERSION as SPOKEN

        artifact = hot.validate(folder, day, now=now)
        if artifact["script"].get("white_spoken") != SPOKEN:
            raise ValueError("A new Hot trial needs the burned-in caption format")
        record = required_provenance(artifact)
        self.verify_preview(record, day, artifact["script"])
        repo = self.request("GET", self.base).json()
        if repo.get("private") is not True:
            raise ValueError("Hot staging requires the existing private repository")
        if self.draft(day):
            raise ValueError("A dated Hot staging draft already exists")
        limits, required = pack_limits()
        names = required | set(artifact["manifest"]["sha256"])
        with tempfile.TemporaryFile() as pack:
            with ZipFile(pack, "w") as archive:
                for name in sorted(names):
                    if not 0 < (folder / name).stat().st_size <= limits[name]:
                        raise ValueError("Hot staging file exceeds size cap")
                    archive.write(folder / name, name)
            if pack.tell() > MAX_PACK:
                raise ValueError("Hot staging pack exceeds size cap")
            pack.seek(0)
            tag = f"hot-white-stage-{day}"
            release = self.request("POST", self.base + "/releases",
                json={"tag_name": tag, "name": tag, "draft": True, "target_commitish": "main"}).json()
            if release.get("draft") is not True or release.get("tag_name") != tag:
                raise ValueError("GitHub did not create the requested dated draft")
            url = f"https://uploads.github.com/repos/{self.repo}/releases/{int(release['id'])}/assets"
            self.request("POST", url, params={"name": ASSET}, data=pack,
                         headers={"Content-Type": "application/zip"})
        return hot.approval_for(folder, artifact, day)

    def consume(self, folder, day, now):
        release = self.draft(day)
        if release is None:
            return None
        assets = self.read(f"/releases/{int(release['id'])}/assets")
        if not assets:
            raise ValueError("Dated Hot staging draft has no completed asset")
        if len(assets) != 1 or assets[0]["name"] != ASSET or assets[0]["state"] != "uploaded":
            raise ValueError("Unexpected Hot staging asset")
        value = self.download(f"/releases/assets/{int(assets[0]['id'])}")
        limits, required = pack_limits()
        folder.mkdir()
        unpack(value, folder, limits, required)
        manifest = json.loads((folder / "hot-candidate.json").read_text())
        if manifest.get("day") != day:
            raise StaleCandidate("Staged Hot candidate belongs to another Toronto date")
        if manifest.get("synthetic") is not False:
            raise ValueError("Cannot consume a synthetic Hot candidate")
        artifact = hot.validate(folder, day, now=now)
        record = required_provenance(artifact)
        self.verify_preview(record, day, artifact["script"])
        return artifact



def require_reviewed_copy(original, script):
    """Permit only removing optional treatments from the exact reviewed story."""
    from tools.white_spoken import VERSION as SPOKEN

    fields = ("date", "slot", "edition", "sources", "title", "narration", "scenes", "fact_review",
              "caption", "question")
    if any(original.get(field) != script.get(field) for field in fields):
        raise ValueError("Candidate story differs from the original reviewed Hot preview")
    changed_headline = original.get("cover_headline_version") != script.get("cover_headline_version")
    changed_meme = original.get("card_meme_review") != script.get("card_meme_review")
    if not changed_headline and not changed_meme:
        return
    if script.get("white_spoken") != SPOKEN:
        raise ValueError("Candidate story differs from the original reviewed Hot preview")
    if changed_headline:
        from tools.post_contract import news_headline, require_headline
        spoken = require_headline(news_headline({**original, "cover_headline_version": None}))
        if (original.get("cover_headline_version") != "reviewed_short_v1"
                or script.get("cover_headline_version") is not None or script.get("headline_claim") != spoken):
            raise ValueError("Candidate headline differs from its original review")
    if changed_meme and (script.get("card_meme_review") is not None
                         or script.get("white_meme", {}).get("shown") is not False
                         or not script.get("white_meme", {}).get("reason")):
        raise ValueError("Candidate parody differs from its original review")

def pack_limits():
    required = {name: size for name, size in hot.files().values()}
    return {**required, **dict(hot.MEDIA.values())}, required.keys()


def required_provenance(artifact):
    record = artifact["manifest"].get("provenance")
    if artifact["manifest"]["synthetic"] or not record or record.get("day") != artifact["script"]["date"]:
        raise ValueError("Production candidate requires same-day automatic Hot preview provenance")
    if not re.fullmatch(r"[1-9][0-9]*", record.get("run_id", "")) or record.get("slot") != "hot":
        raise ValueError("Invalid Hot preview provenance")
    return record


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, nargs="?")
    parser.add_argument("--discard-date", type=lambda value: datetime.fromisoformat(value).date().isoformat())
    args = parser.parse_args()
    if os.getenv("GITHUB_ACTIONS"):
        parser.error("Stage only from a local review workstation")
    if bool(args.candidate) == bool(args.discard_date):
        parser.error("Pass a candidate folder or --discard-date")
    token = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
    now = datetime.now(TZ)
    stage = GitHubStaging("moscardino1/cronispherender", token)
    if args.discard_date:
        stage.discard(args.discard_date)
    else:
        print(json.dumps(stage.stage(args.candidate, now.date().isoformat(), now)))


if __name__ == "__main__":
    main()
