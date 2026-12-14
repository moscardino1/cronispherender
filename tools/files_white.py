"""Independent White Tech Files export and exact-queue binding."""
import argparse
from copy import deepcopy
from datetime import date, datetime
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from tools.evening_render import build_caption, digest, dump, render_white_card_body, source_credits
from tools.publishing_window import TZ
from tools.reel_delivery_policy import stale_news

FORMAT = "tech-files-white-card-v1"
MANIFEST = "files-white.json"
SIDECARS = {"card_plan": ("card_plan.json", 150_000),
            "card_assets": ("card_assets.json", 100_000),
            "speech_timing": ("speech_timing.json", 350_000),
            "files_white": (MANIFEST, 100_000)}
MEDIA = {f"asset_{i}": (f"files-asset-{i}", 12_000_000) for i in range(5)}


def receiver_enabled():
    return os.getenv("TECH_FILES_WHITE_RECEIVER") == "1"


def selected(slot, edition, publish, queued):
    if slot != "tech_files" or edition != "tech_files" or not publish:
        return False
    if queued is not None:
        if queued.get("format") is None:
            return False
        if queued["format"] != FORMAT or os.getenv("TECH_FILES_WHITE") != "1":
            raise ValueError("Queued White Files requires the enabled matching runner")
        return True
    return os.getenv("TECH_FILES_WHITE") == "1"


def require_capability(payload):
    if payload.get("tech_files_white_format") != FORMAT:
        raise ValueError("Render does not support White Tech Files delivery")


def required_fields():
    from tools.evening_publish import FILES
    return {**FILES, **SIDECARS}


def transport_fields(available):
    return {**required_fields(), **{key: value for key, value in MEDIA.items() if key in available}}


def export_fields(folder):
    return transport_fields({k for k, (name, _) in MEDIA.items() if (folder / name).exists()})


def verify_binding(folder):
    from tools.reel_checkpoint import LIMIT

    fields = export_fields(folder)
    size = 0
    for name, limit in fields.values():
        path = folder / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError(f"Missing or oversized White Files export: {name}")
        size += path.stat().st_size
    if size > LIMIT:
        raise ValueError("White Files export exceeds the existing 40 MB recovery limit")
    record = read(folder, MANIFEST)
    if (record.get("format") != FORMAT or type(record.get("synthetic")) is not bool
            or record.get("files") != hashes(folder)):
        raise ValueError("White Files export digest mismatch")
    return {"manifest_sha256": digest(folder / MANIFEST), "script_sha256": record["files"]["script.json"],
            "video_sha256": record["files"]["evening-briefing.mp4"]}


def hashes(folder):
    return {name: digest(folder / name) for name, _ in export_fields(folder).values() if name != MANIFEST}


def read(folder, name):
    return json.loads((folder / name).read_text())


def checked_script(script, day, reviewed_at):
    from tools.evening_script import VERSION, validate_draft
    from tools.evening_sources import validate_source
    from tools.news_card_plan import default_cards, validate_cards
    from tools.post_contract import news_headline, require_headline

    if (date.fromisoformat(day).isoformat() != day or reviewed_at.astimezone(TZ).date().isoformat() != day
            or script.get("date") != day or script.get("edition") != "tech_files"
            or script.get("slot", "news") != "news" or script.get("version") != VERSION
            or script.get("pilot") is not False or script.get("replay") or script.get("hot_format")
            or script.get("card_preview_only") or script.get("delivery_queue_id")):
        raise ValueError("White Files script must be a reviewed same-day Tech Files story")
    sources = script["sources"]
    for source in sources:
        if source.get("forced") or source.get("single_source"):
            raise ValueError("White Files requires ordinary reviewed reporting")
        validate_source(deepcopy(source), day, now=reviewed_at)
    validated = validate_draft(deepcopy(script), sources, day)
    if validated["narration"] != script.get("narration"):
        raise ValueError("White Files approved narration differs from its scenes")
    review = script.get("fact_review", {})
    if (not all(review.get(key) is True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant"))
            or review.get("issues") or review.get("narration_issues")):
        raise ValueError("White Files requires successful editorial review")
    claim = require_headline(news_headline({**script, "cover_headline_version": None}))
    opening = validate_cards(script)[0]
    if ({key: opening[key] for key in ("kind", "text", "sentence_indexes")} != default_cards(script["scenes"])[0]
            or opening["text"] != claim["text"]):
        raise ValueError("White Files opening must match its reviewed spoken headline")


def prepare(saved, out, now, *, synthetic):
    from tools.brand import reel_voice
    from tools.narration_pacing import trim_opening
    from tools.news_card_plan import default_cards, validate_cards
    from tools.reel_checkpoint import restored_preview
    from tools.reel_credits import apply_end_card, decoded_frame
    from tools.reel_speech import load
    from tools.video_briefing import verify_media
    from tools.white_spoken import VERSION as SPOKEN, clean_cover_frame
    from tools.white_motion import VERSION as MOTION
    from tools.white_story_edit import load_policy, plan_meme

    if not synthetic and restored_preview(saved):
        raise ValueError("White Files cannot promote a preview checkpoint")
    script = read(saved, "script.json")
    if script.get("files_white_format") or (saved / MANIFEST).exists():
        raise ValueError("Existing White Files export must resume as exact bytes")
    script["cards"] = script.get("cards") or default_cards(script["scenes"])
    checked_script(script, script["date"], now)
    script["cards"] = validate_cards(script)
    voice = reel_voice()
    cached = load(saved, script["narration"], f"edge/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2")
    if cached is None:
        raise ValueError("White Files requires an exact reviewed narration and word-timing cache")
    audio, words = cached
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg and FFprobe required")
    out.mkdir(parents=True, exist_ok=False)
    if words[0]["start"] > .101:
        staged = out / "files-speech.wav"
        shutil.copyfile(audio, staged)
        audio, words = trim_opening(staged, words, ffmpeg)
    script.update(files_white_format=FORMAT, files_white_synthetic=synthetic,
                  speech_start_seconds=words[0]["start"])
    script.update(white_spoken=SPOKEN, white_motion=MOTION)
    load_policy(script, saved)
    plan_meme(script)
    video, cover, timings, visuals, timestamp = render_white_card_body(
        script, audio, words, out, ffmpeg, ffprobe, assets_folder=saved, transport_assets=True,
        asset_prefix="files", require_story_opening=True)
    assets = [visual["asset"] for visual in visuals if "asset" in visual]
    script["visual_credits"] = list(dict.fromkeys(asset["credit"] for asset in assets))
    end = apply_end_card(video, out, source_credits(script["sources"]), ffmpeg, ffprobe,
                         white_follow="Tech Files")
    clean_cover_frame(decoded_frame(video, ffmpeg, timestamp)).save(cover, "JPEG", quality=96)
    dump(out / "script.json", script)
    dump(out / "speech_timing.json", words)
    dump(out / "card_assets.json", assets)
    (out / "caption.txt").write_text(build_caption(script))
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end, allow_white=True)
    quality.update(files_white_format=FORMAT, source_end_card=end, card_cover_time=timestamp, card_timing=timings,
                   cover_sha256=digest(cover), script_sha256=digest(out / "script.json"),
                   plan_sha256=digest(out / "card_plan.json"), assets_sha256=digest(out / "card_assets.json"),
                   caption_sha256=digest(out / "caption.txt"))
    dump(out / "video_quality.json", quality)
    dump(out / MANIFEST, {"format": FORMAT, "slot": "tech_files", "edition": "tech_files", "date": script["date"],
                         "reviewed_at": now.isoformat(), "synthetic": synthetic, "files": hashes(out)})
    return validate(out, script["date"], now=now, preview=synthetic)


def prepare_checkpoint(folder, now):
    # Stage the White export separately. A failed render must leave the
    # saved reviewed input and narration available for diagnosis.
    with TemporaryDirectory(dir=folder.parent, prefix="files-white-") as temp:
        out = Path(temp) / "export"
        artifact = prepare(folder, out, now, synthetic=False)
        for name, _ in export_fields(out).values():
            if name != MANIFEST:
                shutil.copyfile(out / name, folder / name)
        shutil.copyfile(out / "prepublish_qa.json", folder / "prepublish_qa.json")
        shutil.copyfile(out / MANIFEST, folder / MANIFEST)
        return artifact["binding"]


def validate(folder, day, *, now, preview=False, queued=None):
    from tools.news_card_plan import card_boundaries
    from tools.prepublish_qa import check_white_card_body
    from tools.reel_credits import verify_card_frame
    from tools.video_briefing import align_scenes, verify_media
    from tools.white_story_opening import require_opening

    binding = verify_binding(folder)
    record, script = read(folder, MANIFEST), read(folder, "script.json")
    reviewed_at = datetime.fromisoformat(record["reviewed_at"])
    if (record.get("date") != day or record.get("slot") != "tech_files" or record.get("edition") != "tech_files"
            or reviewed_at.utcoffset() is None or reviewed_at > now
            or stale_news(record, now) or record["synthetic"] is not preview
            or script.get("files_white_format") != FORMAT or script.get("files_white_synthetic") is not preview):
        raise ValueError("White Files scope, eligibility or preview marker mismatch")
    if queued is not None:
        verify_queue(queued, day, now, binding, script)
    checked_script(script, day, reviewed_at)
    quality, assets = read(folder, "video_quality.json"), read(folder, "card_assets.json")
    if (quality.get("files_white_format") != FORMAT or quality.get("card_preview_only")
            or quality.get("visual_reference") or
            {name for name, _ in export_fields(folder).values() if name.startswith("files-asset-")}
            != {asset["file"] for asset in assets}):
        raise ValueError("White Files plan or transport assets differ from the export")
    caption = (folder / "caption.txt").read_text()
    if (script["visual_credits"] != list(dict.fromkeys(asset["credit"] for asset in assets))
            or caption != build_caption(script) or len(caption) > 2200):
        raise ValueError("White Files caption differs from its reviewed copy or credits")
    video, cover = folder / "evening-briefing.mp4", folder / "reel_cover.jpg"
    end = quality["source_end_card"]
    if (end.get("opening_cover") or end.get("series_card") or end["sources"] != source_credits(script["sources"])
            or (end.get("white_follow") or end.get("outro", {})).get("series") != "Tech Files"):
        raise ValueError("White Files requires source and follow cards")
    ffmpeg = shutil.which("ffmpeg")
    measured = verify_media(video, ffmpeg, shutil.which("ffprobe"), end_card=end, allow_white=True)
    if any(quality.get(key) != measured[key] for key in ("sha256", "narration_duration", "duration", "width", "height")):
        raise ValueError("White Files encoded measurements differ")
    words = read(folder, "speech_timing.json")
    align_scenes(script, words, measured["narration_duration"])
    bounds = card_boundaries(script, words, quality["card_timing"][-1]["end"])
    if (script["speech_start_seconds"] != words[0]["start"]
            or quality["card_timing"] != [{"start": a, "end": b} for a, b in zip(bounds, bounds[1:])]):
        raise ValueError("White Files export differs from its approved speech timing")
    if end.get("white_follow"):
        from tools.reel_credits import require_white_follow
        require_white_follow(video, end, "Tech Files", ffmpeg)
    else:
        for name, receipt in (("source_end_card.png", end), ("series_end_card.png", end["outro"])):
            path = folder / name
            if receipt["card_sha256"] != digest(path):
                raise ValueError("White Files receipt card changed")
            verify_card_frame(video, path, ffmpeg, at_seconds=receipt["start_seconds"] + receipt["duration_seconds"] / 2,
                              filename=f"verified-{name}")
    qa = check_white_card_body(folder, script, quality)
    require_opening(folder, video, cover, script["cards"][0], read(folder, "card_plan.json")[0], quality, ffmpeg,
                    lane="TECH FILES", illustrated=True, white=bool(script.get("white_spoken")))
    qa["kind"] = FORMAT
    dump(folder / "prepublish_qa.json", qa)
    return {"script": script, "quality": quality, "binding": binding, "qa": qa,
            "video": str(video), "cover": str(cover), "caption": caption}


def verify_queue(record, day, now, binding=None, script=None, *, require_due=True):
    key = f"{day}-tech_files"
    if (not record or record.get("id") != key or record.get("date") != day or record.get("slot") != "tech_files"
            or record.get("state") != "queued" or record.get("format") != FORMAT or not record.get("binding")
            or not str(record.get("source_run_id", "")).isdecimal() or stale_news(record, now)
            or binding is not None and record["binding"] != binding
            or script is not None and record.get("script") != script):
        raise ValueError("White Files queue does not match the retained reviewed export")
    if require_due and (not record.get("dispatches") or not record.get("lease_until")
                        or datetime.fromisoformat(record["lease_until"]) <= now
                        or datetime.fromisoformat(record["not_before"]) > now):
        raise ValueError("White Files queue requires a due, active delivery lease")


def main():
    parser = argparse.ArgumentParser(description="Encode a local-only White Tech Files fixture")
    parser.add_argument("--saved", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--now", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    if os.getenv("GITHUB_ACTIONS") or os.getenv("GITHUB_EVENT_NAME"):
        parser.error("White Files fixture preparation is local only")
    prepare(args.saved, args.out, args.now, synthetic=True)


if __name__ == "__main__":
    main()
