"""Tracked, never-publish Origins archive proofs (not an archive downloader API)."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

VERSION = "origins_archive_preview_v1"
FIXTURE = Path(__file__).resolve().parents[1] / "editorial/origins_archive_tiros_1.json"
LANDSAT_FIXTURE = FIXTURE.with_name("origins_archive_landsat_1.json")
LANDSAT_ASSET = ("https://assets.science.nasa.gov/content/dam/science/cds/svs/a010000/a011000/a011051/"
                 "Landsat_ERTS_1973_ipod_lg.m4v")
LANDSAT_PHOTO = ("https://d9-wret.s3.us-west-2.amazonaws.com/assets/palladium/production/s3fs-public/"
                 "media/images/L1_028037_19720725_B654_firstlight.jpg")
LANDSAT_PAGE = "https://science.nasa.gov/svs/landsatfrom-the-archives/"
LANDSAT_PHOTO_PAGE = "https://www.usgs.gov/media/images/landsat-1-first-light-image-texas"
PILOT_DAY = "2026-12-20"  # A label in private exports, not a publication date.
ASSET_URL = ("https://assets.science.nasa.gov/content/dam/science/cds/svs/a010000/a010500/"
             "a010552/G2010-059_TIROS_50th_Anniversary_MASTER_goddard_shorts.m4v")
PHOTO_URL = "https://www.nasa.gov/wp-content/uploads/2023/03/324271main_tiros_full.jpg"
BROWN = "#805438"
COVER_LAYOUT = "origins_brown_archive_preview_v1"
COVER_BADGE, COVER_PLATE = "#2246DA", "#101D30"
PREVIEW_TAGLINE = "stories behind the tech"
MAX_BYTES = 50_000_000
HEX64 = re.compile(r"[a-f0-9]{64}")


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(262144), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _require_asset_url(url):
    parsed = urlsplit(url)
    if url != ASSET_URL or parsed.scheme != "https" or parsed.hostname != "assets.science.nasa.gov":
        raise ValueError("Archive media URL must be the exact tracked NASA master")


def _validate(data):
    asset, episode, beats = data["asset"], data["episode"], data["beats"]
    if (data["version"] != VERSION or data["id"] != "tiros-1" or data.get("preview_only") is not True
            or episode.get("id") != "archive-preview-tiros-1" or episode.get("title") != "TIROS-1"
            or episode.get("series") != "Tech Origins" or len(episode.get("scenes", [])) != 3
            or len(beats) != 3 or [b["id"] for b in beats] != ["spacecraft", "recording", "cloud-imagery"]):
        raise ValueError("Invalid tracked Origins pilot or episode")
    _require_asset_url(asset["url"])
    basis = asset.get("rights", {})
    if (asset["page"] != "https://svs.gsfc.nasa.gov/10552/" or not asset.get("credit")
            or not HEX64.fullmatch(asset.get("sha256", "")) or not 0 < asset["bytes"] <= MAX_BYTES
            or not isinstance(basis.get("basis"), str) or not basis["basis"].strip()
            or not basis.get("noaa_policy") or not basis.get("nasa_policy") or basis.get("publication_cleared") is not False):
        raise ValueError("Archive pilot is missing its byte pin, attribution or private-use rights basis")
    photo = data.get("cover_photo", {})
    if (photo.get("url") != PHOTO_URL or photo.get("page") != episode["source"]["url"]
            or not 0 < photo.get("bytes", 0) <= 1_000_000 or not HEX64.fullmatch(photo.get("sha256", ""))
            or photo.get("credit") != "NASA / TIROS-1" or photo.get("crop") != [148, 69, 655, 588]):
        raise ValueError("Missing tracked first weather satellite photo, attribution or crop")
    previous_end = 0
    for beat, scene in zip(beats, episode["scenes"]):
        start, end = beat["in"], beat["out"]
        x, y, w, h = beat["crop"]
        if (beat["subject"] != "TIROS-1" or not beat["seen"] or not beat["basis"].startswith("https://")
                or any(beat["subject"] not in terms for _, terms in scene["visual_queries"])
                or not all(type(n) in (float, int) and math.isfinite(n) for n in (start, end))
                or start < previous_end or not 3 <= end - start <= 30
                or not all(type(n) is int and n % 2 == 0 for n in (x, y, w, h))
                or not (0 <= x < x+w <= 640 and 0 <= y < y+h <= 360 and w >= 200 and h >= 180)):
            raise ValueError("Invalid archive subject, crop or overlapping source range")
        previous_end = end
    return data


def _validate_landsat(data):
    asset, episode, beats, photo = (data[k] for k in ("asset", "episode", "beats", "cover_photo"))
    if (data.get("version") != VERSION or data.get("id") != "landsat-1" or data.get("preview_only") is not True
            or episode.get("id") != "archive-preview-landsat-1" or episode.get("title") != "Landsat 1"
            or episode.get("series") != "Tech Origins" or len(episode.get("scenes", [])) != 3
            or [b.get("id") for b in beats] != ["launch", "scanner-image", "land-use"]):
        raise ValueError("Invalid tracked Landsat preview episode")
    rights = asset.get("rights", {})
    if (asset.get("url") != LANDSAT_ASSET or asset.get("page") != LANDSAT_PAGE
            or asset.get("credit") != "NASA / Goddard Space Flight Center"
            or rights.get("publication_cleared") is not True or not rights.get("basis") or not rights.get("nasa_policy")
            or asset.get("bytes") != 42683170
            or asset.get("sha256") != "288ab125645bde0b5d24c4a55e5ba8fa2eaf2bf19070e46568fb2e7aa0cde230"):
        raise ValueError("Missing independent Landsat archive byte or editorial rights pin")
    if (photo.get("url") != LANDSAT_PHOTO or photo.get("page") != LANDSAT_PHOTO_PAGE
            or photo.get("credit") != "USGS / LANDSAT 1" or photo.get("bytes") != 5829063
            or photo.get("sha256") != "9ef0388ae294a7f4b6da10aa3bd5633b5fadafaf9c11ddbc4cdc0af6cebb764b"
            or photo.get("crop") != [170, 230, 2230, 2170]):
        raise ValueError("Missing independent USGS cover pin")
    previous_end = 0
    for beat, scene in zip(beats, episode["scenes"]):
        start, end = beat["in"], beat["out"]
        x, y, w, h = beat["crop"]
        if (beat["subject"] != "Landsat 1" or not beat["seen"] or beat["basis"] != LANDSAT_PAGE
                or any(beat["subject"] not in terms for _, terms in scene["visual_queries"])
                or not all(type(n) in (float, int) and math.isfinite(n) for n in (start, end))
                or start < previous_end or not 3 <= end - start <= 30
                or not all(type(n) is int and n % 2 == 0 for n in (x, y, w, h))
                or not (0 <= x < x+w <= 640 and 0 <= y < y+h <= 360 and w >= 200 and h >= 180)):
            raise ValueError("Invalid Landsat subject, crop or source range")
        previous_end = end
    return data


def load_plan(pilot):
    if pilot == "tiros-1":
        source, validator = FIXTURE, _validate
    elif pilot == "landsat-1":
        source, validator = LANDSAT_FIXTURE, _validate_landsat
    else:
        raise ValueError("Unknown archive preview ID")
    data = validator(json.loads(source.read_text(encoding="utf-8")))
    data["episode"]["visual_queries"] = data["episode"]["scenes"][0]["visual_queries"]
    # This immutable editorial field also binds writer/critic cache entries.
    data["episode"]["archive_preview"] = {"method": VERSION, "id": pilot,
                                           "plan_sha256": _hash(data), "published": False}
    return data


def _download(asset, directory, *, allow_network, cover=False, pilot="tiros-1"):
    target = directory / ("first-photo.jpg" if cover else "master.m4v")
    if cover:
        if asset["url"] != (LANDSAT_PHOTO if pilot == "landsat-1" else PHOTO_URL):
            raise ValueError("Cover URL must be the exact tracked NASA photo")
        types = {"image/jpeg", "application/octet-stream"}
    else:
        if pilot == "landsat-1":
            if asset["url"] != LANDSAT_ASSET:
                raise ValueError("Archive URL is not the exact tracked Landsat master")
        else:
            _require_asset_url(asset["url"])
        types = {"video/mp4", "video/x-m4v", "application/octet-stream"}
    if not target.exists():
        if not allow_network:
            raise ValueError("Archive fetch requires explicit network permission")
        import requests

        fd, path = tempfile.mkstemp(dir=directory, prefix="master-", suffix=".part")
        temporary = Path(path)
        try:
            with os.fdopen(fd, "wb") as handle, requests.Session() as session:
                session.trust_env = False  # Do not use .netrc, environment credentials or auth proxies.
                deadline = time.monotonic() + 60
                with session.get(asset["url"], stream=True, allow_redirects=False, timeout=(5, 10)) as response:
                    if response.status_code != 200 or response.url != asset["url"]:
                        raise ValueError(f"Archive returned HTTP {response.status_code}; redirects are not accepted")
                    media_type = response.headers.get("Content-Type", "").split(";")[0].lower()
                    if media_type not in types:
                        raise ValueError("Archive response is not the expected media type")
                    count = 0
                    for chunk in response.iter_content(262144):
                        count += len(chunk)
                        if count > asset["bytes"] or time.monotonic() > deadline:
                            raise ValueError("Archive response exceeded its download bound")
                        handle.write(chunk)
            _require_master(temporary, asset)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    _require_master(target, asset)
    return target


def _require_master(path, asset):
    if (path.is_symlink() or not path.is_file() or path.stat().st_size != asset["bytes"]
            or _file_hash(path) != asset["sha256"]):
        raise ValueError("Archive master bytes differ from the tracked asset")


def _probe(path):
    binary = shutil.which("ffprobe")
    if not binary:
        raise ValueError("ffprobe is required for archive footage")
    result = subprocess.run([binary, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                             "-of", "json", str(path)], check=True, capture_output=True, timeout=15)
    info = json.loads(result.stdout)
    streams = info["streams"]
    video = [s for s in streams if s["codec_type"] == "video"]
    duration = float(info["format"]["duration"])
    if len(video) != 1 or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Archive footage has no usable video timeline")
    return duration, video[0], streams


@dataclass(frozen=True)
class BoundArchive:
    """Local proof rooted in a tracked pilot, never a production publish receipt."""
    folder: Path
    master: Path
    data: dict
    receipt_run_id: str = ""

    @property
    def episode(self):
        return self.data["episode"]

    @property
    def marker(self):
        return self.episode["archive_preview"]

    @property
    def credit(self):
        asset = self.data["asset"]
        subject = "Landsat 1" if self.marker["id"] == "landsat-1" else "TIROS"
        return f"Historical {subject} footage: {asset['credit']}\n{asset['page']}"

    @property
    def photo(self):
        return self.folder / "archive" / "first-photo.jpg"

    @property
    def photo_credit(self):
        photo = self.data["cover_photo"]
        label = "Landsat 1 first-light image" if self.marker["id"] == "landsat-1" else "First weather satellite photo"
        return f"{label}: {photo['credit']}\n{photo['page']}"

    @property
    def follow_photo(self):
        return self.folder / "archive" / "follow-photo.png"

    def _cropped_photo(self):
        from PIL import Image
        photo = self.data["cover_photo"]
        _require_master(self.photo, photo)
        with Image.open(self.photo) as source:
            expected_size = (2400, 2400) if self.marker["id"] == "landsat-1" else (800, 600)
            if source.format != "JPEG" or source.size != expected_size:
                raise ValueError("Invalid archived NASA cover photo")
            # The original print includes an overbroad label. Neither card presents that text.
            return source.convert("RGB").crop(photo["crop"])

    def _cover(self, title, destination):
        from PIL import Image, ImageOps
        from tools.tech_history_branding import validate_cover_title
        from tools.white_story import card, CREAM
        photo = self.data["cover_photo"]
        title = validate_cover_title(title)
        image = Image.new("RGB", (1080, 1920), BROWN)
        subject = ImageOps.contain(self._cropped_photo(), (725, 732), method=Image.Resampling.LANCZOS)
        photo_top = 435
        rect = [(1080 - subject.width)//2, photo_top, (1080 + subject.width)//2, photo_top + subject.height]
        image.paste(subject, tuple(rect[:2]))
        card(image, "TECH ORIGINS", (73, 335, 450, 413), background=COVER_BADGE, size=40)
        card(image, title, (73, 1168, 1007, 1485), background=COVER_PLATE, ink=CREAM, size=76, cover=True)
        card(image, "PHOTO: " + photo["credit"], (73, 1510, 682, 1584), background="#E8EBFA", ink=COVER_PLATE, size=32)
        image.save(destination, quality=96, subsampling=0)
        # The title, badge, photo and credit remain inside a centered 3:4 crop (y=240..1680).
        return {"kind": "cover", "layout": COVER_LAYOUT, "size": [1080, 1920], "background": BROWN,
                "plan_sha256": self.marker["plan_sha256"], "sha256": _file_hash(destination), "placement": "bottom",
                "text": [{"text": title, "highlight": True}], "crop_safe": [0, 240, 1080, 1680],
                "photo": {"sha256": photo["sha256"], "subject_box": None, "source": photo["page"], "box": rect}}

    def render_cover(self, title, destination):
        report = self._cover(title, destination)
        self._cropped_photo().save(self.follow_photo)
        report["follow_photo_sha256"] = _file_hash(self.follow_photo)
        _write(destination.with_suffix(".brand.json"), report)
        return {"method": COVER_LAYOUT, "photo_sha256": report["photo"]["sha256"],
                "source": report["photo"]["source"], "credit": self.photo_credit}

    def require_cover(self, path, title, report, relevance):
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            expected = self._cover(title, Path(temp) / "cover.jpg")
            follow = Path(temp) / "follow-photo.png"
            self._cropped_photo().save(follow)
            expected["follow_photo_sha256"] = _file_hash(follow)
        if (expected != report or _file_hash(path) != report["sha256"]
                or _file_hash(self.follow_photo) != expected["follow_photo_sha256"]
                or relevance != {"method": COVER_LAYOUT, "photo_sha256": expected["photo"]["sha256"],
                                 "source": expected["photo"]["source"], "credit": self.photo_credit}):
            raise ValueError("Brown grid cover no longer binds the cropped NASA photo and exact source-backed title")

    def editorial_beats(self):
        return [{"visible": b["seen"], "subject": b["subject"], "source": b["basis"],
                 "max_seconds": round(b["out"] - b["in"], 2)} for b in self.data["beats"]]

    def _beat(self, index, seconds):
        beat = self.data["beats"][index]
        capacity = beat["out"] - beat["in"]
        if not math.isfinite(seconds) or not 1.2 <= seconds <= capacity + 1e-6:
            raise ValueError(f"Archive beat {beat['id']} has {capacity:.2f}s; narration needs {seconds:.2f}s")
        return beat

    def check_duration(self, index, seconds):
        self._beat(index, seconds)

    def _trim(self, destination, beat, seconds):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("ffmpeg is required for archive footage")
        x, y, w, h = beat["crop"]
        # Decode the actual range. No looping, frame holds, speed changes or source audio.
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", str(beat["in"]),
                        "-i", str(self.master), "-map", "0:v:0", "-an", "-sn", "-dn",
                        "-map_metadata", "-1", "-write_tmcd", "0",
                        "-t", f"{seconds:.6f}", "-vf", f"crop={w}:{h}:{x}:{y},setsar=1",
                        "-c:v", "libx264", "-threads", "1", "-preset", "fast", "-crf", "16", str(destination)],
                       check=True, capture_output=True, timeout=45)
        measured, _, streams = _probe(destination)
        if not (seconds - .045 <= measured <= seconds + .045) or len(streams) != 1:
            raise ValueError("Archive trim lost coverage or retained source audio")

    def _policy(self):
        from tools.tech_video_editor import policy_digest
        return policy_digest()

    def _proof(self, scene, index, seconds):
        from tools.tech_video_editor import digest
        beat = self._beat(index, seconds)
        asset = self.data["asset"]
        expected = self.episode["scenes"][index]
        if any(scene.get(key) != expected[key] for key in ("visual_queries", "visual_note", "visual_contract")):
            raise ValueError("Archive scene no longer represents its fixed historical subject")
        return {"method": VERSION, "plan_sha256": self.marker["plan_sha256"], "policy_sha256": self._policy(),
                "asset_id": asset["id"], "source_sha256": asset["sha256"], "source_url": asset["page"],
                "rights": asset["rights"], "credit": asset["credit"], "beat": beat["id"], "visible": beat["seen"],
                "source_in": beat["in"], "source_out": round(beat["in"] + seconds, 6), "crop": beat["crop"],
                "scene_sha256": digest(scene)}

    @staticmethod
    def _times(seconds):
        return [round(seconds * p, 3) for p in (.15, .50, .85)]

    def select(self, scene, index, seconds):
        from tools.tech_video_editor import digest
        from tools.tech_video_review import sample_sheet
        beat = self._beat(index, seconds)
        proof = self._proof(scene, index, seconds)
        _require_master(self.master, self.data["asset"])
        destination = self.folder / "archive" / f"timed_{index}.mp4"
        self._trim(destination, beat, seconds)
        _, frames = sample_sheet(destination, self._times(seconds), destination.with_suffix(".jpg"))
        media_sha = _file_hash(destination)
        metadata = {"scene": index, "kind": "video",
                    "archive_provenance": {**proof, "trim_sha256": media_sha, "frames_sha256": digest(frames)},
                    "visual_review": {"media_sha256": media_sha, "scene_sha256": proof["scene_sha256"], "frames": frames}}
        return "video", destination, metadata

    def require_source(self, scene, source, index, *, verify_pixels=False):
        from tools.tech_video_editor import digest
        proof = self._proof(scene, index, scene["end"] - scene["start"])
        provenance, review = source.get("archive_provenance", {}), source.get("visual_review", {})
        media = self.folder / "archive" / f"timed_{index}.mp4"
        frames, media_sha = review.get("frames", []), review.get("media_sha256", "")
        if (source.get("kind") != "video" or source.get("scene") != index or not HEX64.fullmatch(media_sha)
                or provenance != {**proof, "trim_sha256": media_sha, "frames_sha256": digest(frames)}
                or review.get("scene_sha256") != proof["scene_sha256"]
                or [row.get("at_seconds") for row in frames] != self._times(scene["end"] - scene["start"])
                or len({row.get("frame_sha256") for row in frames}) != 3
                or any(not HEX64.fullmatch(row.get("frame_sha256", "")) for row in frames)
                or media.is_symlink() or not media.is_file() or _file_hash(media) != media_sha):
            raise ValueError("Archive clip no longer matches its master, plan, scene timing and sampled frames")
        if verify_pixels:
            from tools.tech_video_review import sample_sheet
            _, measured = sample_sheet(media, self._times(scene["end"] - scene["start"]),
                                       self.folder / "archive" / f"verified_{index}.jpg")
            if frames != measured:
                raise ValueError("Archive source pixel evidence changed")
        return provenance

    def require_bound(self, episode, folder):
        if (self.folder != folder.resolve() or self.data != load_plan(self.marker["id"])
                or episode != self.episode):
            raise ValueError("Archive preview is not bound to this local folder and tracked episode")
        _require_master(self.master, self.data["asset"])


def prepare_archive(data, folder, *, allow_network=False, local_inputs=None):
    """Prove the actual permitted excerpts move before any editor or speech call."""
    if data != load_plan(data["id"]):
        raise ValueError("The archive plan must be a tracked private fixture")
    from tools.tech_video_review import sample_sheet
    directory = folder / "archive"
    directory.mkdir(mode=0o700)
    asset = data["asset"]
    if local_inputs is not None:
        # Offline proof is possible with the exact already-downloaded files. Neither
        # path nor filename supplied here becomes an outbound or publisher input.
        for original, tracked, name in zip(local_inputs, (asset, data["cover_photo"]), ("master.m4v", "first-photo.jpg"), strict=True):
            _require_master(Path(original), tracked)
            shutil.copyfile(original, directory / name)
    master = _download(asset, directory, allow_network=allow_network, pilot=data["id"])
    _download(data["cover_photo"], directory, allow_network=allow_network, cover=True, pilot=data["id"])
    duration, video, _ = _probe(master)
    if (video["width"], video["height"]) != (640, 360) or duration < data["beats"][-1]["out"]:
        raise ValueError("Master frame size or duration differs from the reviewed archive")
    bound = BoundArchive(folder.resolve(), master, data)
    receipts, frame_hashes = [], set()
    for index, beat in enumerate(data["beats"]):
        seconds = beat["out"] - beat["in"]
        cut = directory / f"available_{index}.mp4"
        bound._trim(cut, beat, seconds)
        _, frames = sample_sheet(cut, bound._times(seconds), cut.with_suffix(".jpg"))
        hashes = {frame["frame_sha256"] for frame in frames}
        if len(hashes) != len(frames) or hashes & frame_hashes:
            raise ValueError("Archive plan contains frozen or reused frames")
        frame_hashes |= hashes
        receipts.append({**beat, "credit": asset["credit"], "trim_sha256": _file_hash(cut), "frames": frames})
    _write(directory / "preflight.json", {"preview_only": bound.marker, "asset": asset,
                                          "cover_photo": data["cover_photo"], "beats": receipts})
    return bound


def run(pilot, output, *, allow_network, receipt_run_id=""):
    if receipt_run_id and (pilot != "landsat-1" or not re.fullmatch(r"[1-9]\d{5,16}", receipt_run_id)):
        raise ValueError("Invalid isolated Landsat receipt run identity")
    if not allow_network:
        raise ValueError("Pass --allow-network to fetch NASA and call the existing free review and voice services")
    data = load_plan(pilot)
    output = Path(output).resolve()
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    # The only CLI enters here, before importing the editor. Neither .env nor an
    # inherited publishing token can activate a GitHub or Render state backend.
    for key in tuple(os.environ):
        if key.startswith(("GITHUB_", "PUBLISH_", "REUSE_", "RECOVER_", "INSTAGRAM_", "CRONISPHERE_")) or key in {
                "DELIVERY_QUEUE_ID", "RESTORE_REEL_RUN", "SCHEDULED_POST_SECRET", "SCHEDULED_WHITE_STORY"}:
            os.environ.pop(key)
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["OPENROUTER_RATE_LIMIT_CACHE"] = str(output / "openrouter_rate_limits.json")
    from tools.tech_history import render_episode
    from tools.openrouter_client import ReviewUnavailable
    stage = "archive_preflight"
    try:
        bound = prepare_archive(data, output, allow_network=True)
        if receipt_run_id:
            bound = replace(bound, receipt_run_id=receipt_run_id)
        stage = "origins_render"
        result = render_episode(bound.episode, PILOT_DAY, output, archive_plan=bound)
    except ReviewUnavailable as exc:
        last = output / "archive_stage.json"
        stage = json.loads(last.read_text()).get("stage", stage) if last.exists() else stage
        _write(output / "archive_result.json", {"status": "review_unavailable", "stage": stage,
                                               "reason": str(exc), "published": False})
        raise
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        last = output / "archive_stage.json"
        stage = json.loads(last.read_text()).get("stage", stage) if last.exists() else stage
        _write(output / "archive_result.json", {"status": "preview_failed", "stage": stage,
                                               "reason": str(exc), "published": False})
        raise
    _write(output / "archive_result.json", {"status": "private_preview_ready", "published": False,
                                           "plan_sha256": bound.marker["plan_sha256"], "video": result["video"]})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", required=True, choices=("tiros-1", "landsat-1"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--allow-network", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.pilot, args.output, allow_network=args.allow_network)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Archive preview stopped; published=false: {exc}\n")
    print(f"Private preview only; published=false: {result['video']}")


if __name__ == "__main__":
    main()
