"""Validate a finished CI-rendered Reel before Render hosts/publishes it.

Only fixed filenames are accepted, never archive extraction or client paths.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

ARTIFACT_VERSION = 9  # Publisher validates motion openings.
FILES = {"video": ("tech-history.mp4", 80_000_000), "cover": ("reel_cover.jpg", 5_000_000),
         "follow_card": ("series_end_card.png", 5_000_000), "credits_card": ("source_end_card.png", 5_000_000),
         "script": ("script.json", 100_000), "quality": ("video_quality.json", 100_000),
         "caption": ("caption.txt", 20_000)}
MAX_UPLOAD = sum(limit for _, limit in FILES.values()) + 1_000_000


def require_queued_export(folder, queued, quality):
    from tools.white_story import FORMAT

    script = json.loads((folder / "script.json").read_text())
    original = queued.get("script", {})
    if FORMAT not in (script.get("presentation"), original.get("presentation")):
        return
    if ({key: value for key, value in script.items() if key != "delivery_queue_id"}
            != {key: value for key, value in original.items() if key != "delivery_queue_id"}
            or not queued.get("video_sha256") or quality.get("sha256") != queued["video_sha256"]
            or not queued.get("cover_sha256") or quality["brand"]["cover"].get("sha256") != queued["cover_sha256"]):
        raise ValueError("Queued White Origins must use its exact approved export")


def save_upload(files, folder: Path):
    if set(files) != set(FILES):
        raise ValueError("Upload requires video, cover, follow card, credits card, script, quality and caption")
    for field, (filename, limit) in FILES.items():
        total = 0
        with (folder / filename).open("wb") as target:
            while chunk := files[field].stream.read(262144):
                total += len(chunk)
                if total > limit:
                    raise ValueError(f"{field} exceeds its upload size limit")
                target.write(chunk)
        if not total:
            raise ValueError(f"{field} is empty")


def validate_artifact(folder: Path, day: str, token=None) -> dict:
    from PIL import Image
    from tools.tech_history import load_catalog, select_episode, marker_for, build_caption
    from tools.video_briefing import verify_media
    for filename, limit in FILES.values():
        path = folder / filename
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Missing or oversized history artifact: " + filename)
    script = json.loads((folder / "script.json").read_text())
    if not isinstance(script, dict):
        raise ValueError("Script must be a JSON object")
    video, cover = folder / "tech-history.mp4", folder / "reel_cover.jpg"
    quality = json.loads((folder / "video_quality.json").read_text())
    if not isinstance(quality, dict):
        raise ValueError("Quality report must be a JSON object")
    if ("archive_preview" in script or "archive_preview" in quality
            or str(script.get("id", "")).startswith("archive-preview-")):
        raise ValueError("Archive-only previews cannot be promoted or published")
    episode, _ = select_episode(date.fromisoformat(day), load_catalog(), token=token)
    if script.get("date") != day or script.get("id") != episode["id"]:
        raise ValueError("Artifact does not match the reviewed episode and publication date")
    from tools.tech_history_branding import BODY_LAYOUT
    from tools.white_story import FORMAT, historical
    white = script.get("presentation") == FORMAT and historical(script)
    if (script.get("presentation") is not None and not white
            or quality.get("body_layout") != (FORMAT if white else BODY_LAYOUT)):
        raise ValueError("Artifact must use the shared captions-only Reel layout")
    from tools.tech_video_review import require_automated_review
    episode = require_automated_review(episode, script, quality)
    if episode.get("source_basis") == "wikipedia_snapshot_v1":
        snapshot = episode["source_snapshot"]
        refs = script.get("headline_claim", {}).get("evidence", [])
        if not refs or any(ref.get("url") != snapshot["url"] or ref.get("source_text") != snapshot["text"]
                           for ref in refs):
            raise ValueError("Headline evidence must come from the assigned Wikipedia snapshot")
    narration = " ".join(scene["narration"] for scene in episode["scenes"])
    if script.get("narration") != narration:
        raise ValueError("Artifact narration does not match its reviewed scenes")
    if quality.get("script_sha256") != hashlib.sha256(narration.encode()).hexdigest():
        raise ValueError("Artifact script digest mismatch")
    if quality.get("sha256") != hashlib.sha256(video.read_bytes()).hexdigest():
        raise ValueError("Artifact video digest mismatch")
    if quality.get("cover_sha256") != hashlib.sha256(cover.read_bytes()).hexdigest():
        raise ValueError("Artifact cover digest mismatch")
    from tools.tech_history_branding import cover_contract, require_series_outro, require_video_sequence, require_cover_sequence, narration_offset
    cover_spec = cover_contract(episode)
    if quality.get("cover_contract") != cover_spec or cover_contract(script) != cover_spec:
        raise ValueError("Artifact cover uses stale packaging; regenerate with a subject-first title")
    caption = (folder / "caption.txt").read_text(encoding="utf-8")
    if quality.get("caption_sha256") != hashlib.sha256(caption.encode()).hexdigest():
        raise ValueError("Artifact caption digest mismatch")
    if not 1 <= len(caption) <= 2200 or marker_for(day, episode) not in caption:
        raise ValueError("Caption is incomplete or exceeds Instagram's limit")
    if caption != build_caption(episode, day, credits=script.get("visual_credits", []), layout=script.get("brand_v4")):
        raise ValueError("Caption must contain the complete reviewed story")
    from tools.reel_credits import require_end_card
    end_card = quality.get("source_end_card")
    require_end_card(video, end_card, **({"allow_white": True} if white else {}))
    if not any(episode["source"]["url"] in source for source in end_card["sources"]):
        raise ValueError("End card is missing the reviewed historical source")
    if end_card.get("placement") != "after_narration" or not isinstance(end_card.get("start_seconds"), (int, float)):
        raise ValueError("End card must follow complete narration and the series follow card")
    if not white:
        require_series_outro(end_card.get("series_card"), series=cover_spec["series"],
                             start=end_card["narration_duration"] + narration_offset(end_card.get("opening_cover")))
        require_cover_sequence(end_card, cover)
    require_video_sequence(end_card, episode["scenes"])
    follow_digest = end_card["card_sha256"] if white else end_card["series_card"]["card_sha256"]
    for filename, digest in [("series_end_card.png", follow_digest),
                             ("source_end_card.png", end_card["card_sha256"])]:
        card = folder / filename
        if hashlib.sha256(card.read_bytes()).hexdigest() != digest:
            raise ValueError("Artifact card digest mismatch")
        with Image.open(card) as image:
            if image.format != "PNG" or image.size != (1080, 1920):
                raise ValueError("Cards must be 1080x1920 PNGs")
            image.verify()
    with Image.open(cover) as photo:
        expected_size = (1080, 1350) if script.get("brand_v4") else (1080, 1920)
        if photo.format != "JPEG" or photo.size != expected_size:
            raise ValueError("Cover dimensions do not match the brand contract")
        photo.verify()
    from tools.prepublish_qa import check_reel
    check_reel(folder, quality=quality, script=script)
    measured = verify_media(video, shutil.which("ffmpeg"), shutil.which("ffprobe"),
                            end_card=end_card, **({"allow_white": True} if white else {}))
    return {"video": str(video), "cover": str(cover), "caption": caption,
            "quality": {**quality, **measured, "version": "tech_history_v2"}}
