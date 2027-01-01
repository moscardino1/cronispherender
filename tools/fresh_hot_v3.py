"""Opt-in Fresh Hot HTML export with an independently checked v3 artifact contract."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image

ENGINE = "v3"
ENDING = "fresh_hot_v3_animated_close"
TAIL_SECONDS = 3.5
FPS = 30
ARCHIVE_LIMITS = {"fresh_hot_v3.html": 16_000_000, "audio_mix.wav": 24_000_000,
                  "cover.png": 5_000_000, "soft_warnings.json": 64_000}
GRAPHIC_KIND = "v3_sourced_graphic"


def _safe_capture_tail(value, limit=3000):
    """Keep useful capture errors without exposing URLs or credential-shaped text."""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    tail = str(value or "")[-limit:]
    tail = re.sub(r"(?i)(?:https?://|file://|data:)[^\s'\"]+", "[URL]", tail)
    tail = re.sub(r"(?im)\bauthorization\s*:\s*[^\r\n]+", "[REDACTED]", tail)
    tail = re.sub(r'(?i)"(?:token|secret|api[_-]?key|password)"\s*:\s*"[^"]+"',
                  "[REDACTED]", tail)
    tail = re.sub(r"(?i)\b(?:authorization|bearer|token|secret|api[_-]?key|password)\b\s*[:=]?\s*\S+",
                  "[REDACTED]", tail)
    return re.sub(r"\b[A-Za-z0-9_+./=-]{24,}\b", "[REDACTED]", tail)


def _capture_video(command, video, ffprobe, expected_frames):
    capture = None
    try:
        capture = subprocess.run(command, check=True, capture_output=True, text=True, timeout=1200)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print("FRESH_HOT_V3_CAPTURE " + json.dumps({"event": "capture_failed",
              "expected_frames": expected_frames, "actual_frames": None,
              "stdout_tail": _safe_capture_tail(getattr(exc, "stdout", None) or getattr(exc, "output", None)),
              "stderr_tail": _safe_capture_tail(getattr(exc, "stderr", None))}), flush=True)
        raise RuntimeError("Fresh Hot v3 Chrome capture failed; see redacted capture diagnostic") from None
    try:
        actual_frames = _frames(video, ffprobe)
    except (subprocess.CalledProcessError, ValueError, OSError, KeyError) as exc:
        print("FRESH_HOT_V3_CAPTURE " + json.dumps({"event": "frame_probe_failed",
              "expected_frames": expected_frames, "actual_frames": None,
              "stdout_tail": _safe_capture_tail(capture.stdout),
              "stderr_tail": _safe_capture_tail(capture.stderr),
              "probe_error": type(exc).__name__}), flush=True)
        raise
    if actual_frames != expected_frames:
        print("FRESH_HOT_V3_CAPTURE " + json.dumps({"event": "frames_missing",
              "expected_frames": expected_frames, "actual_frames": actual_frames,
              "stdout_tail": _safe_capture_tail(capture.stdout),
              "stderr_tail": _safe_capture_tail(capture.stderr)}), flush=True)
        raise ValueError("Fresh Hot v3 export is missing captured frames")


def scene_visuals(script, *, photo_path=None):
    """Bind each graphic to reviewed sources, or one actual licensed still."""
    from tools.manual_reel_still import KIND as STILL_KIND, validate as validate_still

    sources = {str(row["id"]): row for row in script.get("sources", [])}
    fallback = script.get("v3_credited_still_scene")
    visuals = []
    for i, scene in enumerate(script.get("scenes", [])):
        ids = list(dict.fromkeys(str(ref["source_id"]) for ref in scene.get("evidence", [])
                                 if ref.get("source_id")))
        if any(sid not in sources for sid in ids):
            raise ValueError(f"Fresh Hot v3 scene {i} cites an unknown source")
        if ids:
            trace = "TRACE · " + " / ".join(dict.fromkeys(sources[sid]["newsroom"] for sid in ids))
            visuals.append({"scene": i, "kind": GRAPHIC_KIND, "source_ids": ids,
                            "trace_attribution": trace})
            continue
        if fallback != i or photo_path is None:
            raise ValueError(f"Fresh Hot v3 scene {i} has no source or licensed still")
        record = {**script["hot_cover_photo"], "scene": i, "kind": STILL_KIND}
        validate_still(scene, record, i, path=photo_path)
        trace = "TRACE · PHOTO: " + record["stock_author"]
        visuals.append({**record, "source_ids": [], "trace_attribution": trace})
    return visuals


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _frames(path, ffprobe):
    result = subprocess.run([ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0",
                             "-show_entries", "stream=nb_read_frames,r_frame_rate,width,height", "-of", "json", str(path)],
                            check=True, capture_output=True, text=True, timeout=30)
    streams = json.loads(result.stdout)["streams"]
    if (len(streams) != 1 or streams[0].get("r_frame_rate") != "30/1"
            or (streams[0].get("width"), streams[0].get("height")) != (1080, 1920)):
        raise ValueError("Fresh Hot v3 export must be 1080x1920 at 30 fps")
    return int(streams[0]["nb_read_frames"])


def render(script, folder, *, music_kit, last_track, opening_still=None):
    from tools import evening_render, nautico_music, white_spoken, white_story, white_story_meme
    from tools.fresh_hot_adapter import build_fresh_hot_html
    from tools.narration_pacing import trim_opening
    from tools.post_contract import news_headline, require_headline
    from tools.reel_credits import VERSION as END_VERSION, decoded_final_frame
    from tools.reel_formats import series_for
    from tools.tech_video_editor import digest
    from tools.video_briefing import align_scenes, verify_media
    from tools.youtube_daily import _media_duration

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ffmpeg, ffprobe, node = shutil.which("ffmpeg"), shutil.which("ffprobe"), shutil.which("node")
    if not all((ffmpeg, ffprobe, node)):
        raise RuntimeError("Fresh Hot v3 requires ffmpeg, ffprobe and Node")
    audio, words = evening_render.cache_narration(script, folder, ffmpeg)
    audio, words = trim_opening(audio, words, ffmpeg)
    duration = _media_duration(audio, ffprobe)
    if not math.isfinite(duration) or duration <= 0 or not words or words[0]["start"] > .5:
        raise ValueError("Fresh Hot v3 narration has invalid timing")
    script["pilot"] = False
    script["speech_start_seconds"] = words[0]["start"]
    script["headline_claim"] = require_headline(news_headline(script))
    scenes = align_scenes(script, words, duration)
    script["scene_timing"] = [{"start": scene["start"], "end": scene["end"]} for scene in scenes]
    script["white_spoken"] = white_spoken.VERSION
    script["white_story_meme"] = white_story.plan_meme(script, duration, words=words)
    _, meme_path, meme_sha = white_story_meme.asset_for(script["white_story_meme"]["art"], white_story.ROOT)
    if meme_sha != script["white_story_meme"]["art_sha256"]:
        raise ValueError("Approved meme art changed before v3 render")
    photo_path = opening_still[1] if opening_still is not None else None
    if opening_still is not None:
        script["hot_cover_photo"] = opening_still[2]
    missing = [i for i, scene in enumerate(script["scenes"])
               if not any(ref.get("source_id") for ref in scene.get("evidence", []))]
    if missing:
        if len(missing) != 1 or photo_path is None:
            raise ValueError("Fresh Hot v3 needs one distinct licensed still for an uncited scene")
        script["v3_credited_still_scene"] = missing[0]
    visuals = scene_visuals(script, photo_path=photo_path)
    evening_render.dump(folder / "speech_timing.json", words)

    # Use the existing Nautico mixer on the same narration, then extract its
    # exact mixed PCM for the HTML capture. No new track is started at the tail.
    total = duration + TAIL_SECONDS
    bed = folder / "v3-audio-bed.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=black:s=16x16:r=1:d={total:.6f}", "-i", str(audio),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-af", f"apad=whole_dur={total:.6f}", "-t", f"{total:.6f}", str(bed)],
                   check=True, capture_output=True, timeout=90)
    pick = nautico_music.apply(bed, duration, ffmpeg, ffprobe, kit=music_kit,
                               last_track=last_track, tail_seconds=TAIL_SECONDS,
                               voice_end_seconds=duration,
                               single_file=script.get("fresh_hot_music") == nautico_music.SINGLE_VERSION)
    script["nautico_music"] = pick
    wav = folder / "audio_mix.wav"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(bed), "-vn", "-ar", "48000",
                    "-ac", "2", "-c:a", "pcm_s16le", str(wav)], check=True, capture_output=True, timeout=90)

    html, report = build_fresh_hot_html(script=script, words=words, duration=duration,
                                        photo_path=photo_path, meme_path=meme_path,
                                        tail_seconds=TAIL_SECONDS)
    if not report["used_meme"]:
        raise ValueError("Fresh Hot v3 must embed the approved painting")
    if script.get("fresh_hot_v3_opening_fallback"):
        report["soft_warnings"].append("opening_visual_unfilmable_used_vector_or_photo_hero")
    if not photo_path:
        report["soft_warnings"].append("vector_breaking_hero_used_without_photo")
    html_path = folder / "fresh_hot_v3.html"
    html_path.write_text(html, encoding="utf-8")
    (folder / "soft_warnings.json").write_text(json.dumps(report, indent=2))
    video, cover_png = folder / "evening-briefing.mp4", folder / "cover.png"
    capture = Path(__file__).resolve().parents[1] / "WISDOMPILLS/pipeline/capture.mjs"
    _capture_video([node, str(capture), str(html_path), str(wav), str(video), str(cover_png),
                    str(FPS), "1080", "1920", str(folder / "fresh_hot_v3_capture.json"), "0"],
                   video, ffprobe, math.ceil(total * FPS))

    cover_photo = folder / "cover_footage_frame.jpg"
    cover = folder / "reel_cover.jpg"
    if photo_path:
        from tools.scheduled_photo_card import render as render_photo_card
        shutil.copyfile(photo_path, cover_photo)
        render_photo_card(cover_photo, script, opening_still[2]).save(cover, quality=95)
    else:
        with Image.open(cover_png) as image:
            image.convert("RGB").save(cover, quality=95)
            image.convert("RGB").save(cover_photo, quality=95)
    final_card = decoded_final_frame(video, ffmpeg)
    final_card.save(folder / "source_end_card.png")
    shutil.copyfile(folder / "source_end_card.png", folder / "series_end_card.png")
    art, _, _ = white_story_meme.asset_for(script["white_story_meme"]["art"], white_story.ROOT)
    credits = white_story.visual_credits(art, [opening_still[2]] if opening_still else [])
    script["visual_credits"] = credits
    script["caption_style"] = "story_first_v1"
    evening_render.dump(folder / "script.json", script)
    (folder / "caption.txt").write_text(evening_render.build_caption(script), encoding="utf-8")
    _, sources = white_story.story_sources(script)
    end_card = {"version": END_VERSION, "white_follow": {"version": white_story.FORMAT,
                "series": series_for(script)}, "ending": ENDING, "placement": "after_narration",
                "narration_duration": duration, "start_seconds": duration, "duration_seconds": TAIL_SECONDS,
                "video_sha256": _sha(video), "card_sha256": _sha(folder / "source_end_card.png"),
                "font_size": 25, "sources": sources, "entries": sources, "caption_credits": credits}
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end_card, allow_white=True)
    quality.update(version=script["version"], script_sha256=_sha(folder / "script.json"),
                   cover_sha256=_sha(cover), caption_sha256=_sha(folder / "caption.txt"),
                   source_end_card=end_card, fact_review=script["fact_review"],
                   body_layout=white_story.FORMAT, white_words=words, nautico_music=pick,
                   render_run_id=os.getenv("GITHUB_RUN_ID", ""),
                   fresh_hot_engine=ENGINE, v3_html_sha256=_sha(html_path),
                   v3_cover_png_sha256=_sha(cover_png), v3_audio_sha256=_sha(wav),
                   scene_visuals=visuals,
                   brand={"cover": {"sha256": _sha(cover)},
                          "cover_relevance": {"photo_sha256": _sha(cover_photo)} if photo_path else
                                             {"vector_hero": True}})
    evening_render.dump(folder / "video_quality.json", quality)
    validate_export(folder, script=script, quality=quality)
    return quality


def validate_export(folder, *, script=None, quality=None):
    """Recheck the exact v3 bytes, evidence binding, timing and media on both sides."""
    from tools import evening_render, white_story, white_story_meme
    from tools.reel_credits import require_end_card
    from tools.video_briefing import verify_media

    folder = Path(folder)
    script = script or json.loads((folder / "script.json").read_text())
    quality = quality or json.loads((folder / "video_quality.json").read_text())
    if (script.get("fresh_hot_engine") != ENGINE or quality.get("fresh_hot_engine") != ENGINE
            or script.get("one_button_hot") != white_story.HOT_MEME or script.get("slot") != "hot"):
        raise ValueError("Fresh Hot v3 artifact owner mismatch")
    if (quality.get("passed") is not True or quality.get("version") != script.get("version")
            or quality.get("fact_review") != script.get("fact_review")):
        raise ValueError("Fresh Hot v3 editorial quality record changed")
    for field, name in (("sha256", "evening-briefing.mp4"), ("script_sha256", "script.json"),
                        ("cover_sha256", "reel_cover.jpg"), ("caption_sha256", "caption.txt"),
                        ("v3_html_sha256", "fresh_hot_v3.html"),
                        ("v3_cover_png_sha256", "cover.png"), ("v3_audio_sha256", "audio_mix.wav")):
        if quality.get(field) != _sha(folder / name):
            raise ValueError("Fresh Hot v3 artifact digest mismatch: " + name)
    caption = (folder / "caption.txt").read_text()
    if caption != evening_render.build_caption(script) or len(caption) > 2200:
        raise ValueError("Fresh Hot v3 caption differs from the checked script")
    if quality.get("nautico_music") != script.get("nautico_music"):
        raise ValueError("Fresh Hot v3 music provenance mismatch")
    plan = script.get("white_story_meme") or {}
    _, meme_path, art_sha = white_story_meme.asset_for(plan.get("art", ""), white_story.ROOT)
    if art_sha != plan.get("art_sha256"):
        raise ValueError("Fresh Hot v3 painting differs from the approved plan")
    if white_story.plan_meme(script, quality["source_end_card"]["narration_duration"],
                             words=quality["white_words"]) != plan:
        raise ValueError("Fresh Hot v3 painting or joke changed from the reviewed plan")
    from tools.fresh_hot_adapter import build_fresh_hot_html
    photo = folder / "hot_opener_photo.jpg"
    html, report = build_fresh_hot_html(script=script, words=quality["white_words"],
                                        duration=quality["source_end_card"]["narration_duration"],
                                        photo_path=photo if photo.is_file() else None,
                                        meme_path=meme_path, tail_seconds=TAIL_SECONDS)
    if script.get("fresh_hot_v3_opening_fallback"):
        report["soft_warnings"].append("opening_visual_unfilmable_used_vector_or_photo_hero")
    if not photo.is_file():
        report["soft_warnings"].append("vector_breaking_hero_used_without_photo")
    if json.loads((folder / "soft_warnings.json").read_text()) != report:
        raise ValueError("Fresh Hot v3 soft warning report changed")
    if html.encode() != (folder / "fresh_hot_v3.html").read_bytes() or not report["used_meme"]:
        raise ValueError("Fresh Hot v3 storyboard differs from the reviewed script and painting")
    if photo.is_file():
        proof = script.get("hot_cover_photo") or {}
        if (proof.get("photo", {}).get("sha256") != _sha(photo)
                or not all(proof.get(key) for key in ("stock_url", "stock_author", "stock_license_url"))):
            raise ValueError("Fresh Hot v3 opener photo lacks bound licensed provenance")
        if (_sha(folder / "cover_footage_frame.jpg") != _sha(photo)
                or quality.get("brand", {}).get("cover_relevance", {}).get("photo_sha256") != _sha(photo)):
            raise ValueError("Fresh Hot v3 photo cover differs from approved opener")
    elif script.get("hot_cover_photo"):
        raise ValueError("Fresh Hot v3 photo proof is missing its file")
    elif _sha(folder / "cover_footage_frame.jpg") != _sha(folder / "reel_cover.jpg"):
        raise ValueError("Fresh Hot v3 vector cover sidecar changed")
    if (quality["source_end_card"].get("ending") != ENDING
            or quality["source_end_card"].get("duration_seconds") != TAIL_SECONDS):
        raise ValueError("Fresh Hot v3 ending timing changed")
    if any(not any(source["url"] in line for line in quality["source_end_card"]["sources"])
           for source in script["sources"]):
        raise ValueError("Fresh Hot v3 end-card credits omit a reviewed source")
    if len(quality.get("scene_visuals", [])) != len(script["scenes"]):
        raise ValueError("Fresh Hot v3 scene count changed")
    if quality["scene_visuals"] != scene_visuals(script, photo_path=photo if photo.is_file() else None):
        raise ValueError("Fresh Hot v3 visual is not bound to its cited scene or licensed still")
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    video = folder / "evening-briefing.mp4"
    if _frames(video, ffprobe) != math.ceil((quality["source_end_card"]["narration_duration"] + TAIL_SECONDS) * FPS):
        raise ValueError("Fresh Hot v3 frame count changed")
    require_end_card(video, quality["source_end_card"], allow_white=True)
    measured = verify_media(video, ffmpeg, ffprobe, end_card=quality["source_end_card"], allow_white=True)
    if (measured["sha256"] != quality["sha256"] or measured["width"] != 1080
            or measured["height"] != 1920 or measured["audio"] != "audible"):
        raise ValueError("Fresh Hot v3 media quality changed")
    from tools.prepublish_qa import require_moving_scenes

    motion = require_moving_scenes(video, script["scene_timing"], folder,
                                   opening_seconds=0, narration_starts_at=0)
    (folder / "prepublish_qa.json").write_text(json.dumps({"passed": True, "kind": "fresh_hot_v3",
                                                             "moving_scenes": motion}, indent=2))
    with Image.open(folder / "cover.png") as image:
        if image.format != "PNG" or image.size != (1080, 1920):
            raise ValueError("Fresh Hot v3 cover PNG is invalid")
    with Image.open(folder / "reel_cover.jpg") as image:
        if image.format != "JPEG" or image.size != (1080, 1920):
            raise ValueError("Fresh Hot v3 outgoing cover is invalid")
    return {"video": str(video), "cover": str(folder / "reel_cover.jpg"),
            "caption": (folder / "caption.txt").read_text(), "script": script, "quality": quality}
