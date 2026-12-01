from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import requests

from tools.run_manifest import read_run_manifest, utc_now_iso


CANVAS = (1080, 1920)
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
OUTPUT_ROOT = Path("output")
SLOT_ORDER = {
    "market_open": 0,
    "ai_lunch": 1,
    "tech_signal": 2,
    "power_close": 3,
    "night_dossier": 4,
    "daily_editorial": 5,
}
YOUTUBE_PALETTES = {
    "market_open": {
        "accent": (127, 132, 246, 255),
        "accent_soft": (127, 132, 246, 54),
        "shadow": (3, 28, 25, 210),
        "wash": (4, 20, 18, 168),
    },
    "ai_lunch": {
        "accent": (88, 216, 246, 255),
        "accent_soft": (88, 216, 246, 50),
        "shadow": (8, 19, 32, 215),
        "wash": (5, 12, 24, 166),
    },
    "tech_signal": {
        "accent": (178, 140, 255, 255),
        "accent_soft": (178, 140, 255, 54),
        "shadow": (34, 24, 7, 215),
        "wash": (26, 17, 5, 164),
    },
    "power_close": {
        "accent": (246, 190, 114, 255),
        "accent_soft": (246, 190, 114, 52),
        "shadow": (32, 10, 13, 215),
        "wash": (22, 7, 10, 166),
    },
    "night_dossier": {
        "accent": (109, 156, 255, 255),
        "accent_soft": (109, 156, 255, 52),
        "shadow": (18, 13, 34, 220),
        "wash": (11, 8, 24, 172),
    },
    "daily": {
        "accent": (145, 232, 201, 255),
        "accent_soft": (145, 232, 201, 48),
        "shadow": (4, 13, 18, 212),
        "wash": (4, 13, 18, 174),
    },
}
STORY_LAYOUTS = ("poster", "split", "signal_tape", "focus_card", "quote_wall")


@dataclass
class DailyStory:
    slot: str
    topic: str
    caption: str
    slides: list[Path]
    published_at: str
    body_text: list[str] = field(default_factory=list)
    source_label: str = ""
    visual_queries: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    source_url: str = ""


def run_daily_youtube(date_value: str | None = None, upload: bool = True, force: bool = False) -> dict[str, Any]:
    target_date = _daily_youtube_target_date(date_value)
    output_dir = OUTPUT_ROOT / "youtube" / target_date.isoformat()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "run.json"
    existing = _read_json(manifest_path)

    if existing.get("youtube_video_id") and not force:
        return {
            "ok": True,
            "skipped": True,
            "skip_reason": "already_uploaded",
            **existing,
        }

    stories = collect_daily_stories(target_date.isoformat())
    if not stories:
        return {
            "ok": True,
            "skipped": True,
            "skip_reason": "no_published_instagram_stories",
            "error": f"No published Instagram stories found for {target_date.isoformat()}",
            "date": target_date.isoformat(),
        }

    script = build_daily_script(stories, target_date.isoformat())
    from tools.reel_hook import experiment_status, apply_hook, render_video_cover, apply_opening, story_cover_spec
    # A continuous script owns its lead and transitions; never reorder passages
    # after narration has been written and fact-reviewed.
    if not script.get("version"):
        script = apply_hook(script, stories, experiment_status())
    script["reel_cover"] = story_cover_spec(script, stories)
    # Set before rendering so a failed export cannot later publish with neither
    # caption attribution nor a completed end card.
    script["credits_placement"] = "end_card"
    script_path = output_dir / "script.json"
    script_path.write_text(
        json.dumps(script, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    video_path = render_daily_short(stories, script, output_dir)
    # Persist the exact complete sentences that survived measured audio fitting.
    script_path.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    hook = script.get("hook_experiment")
    cover_spec = story_cover_spec(script, stories)
    script["reel_cover"] = cover_spec
    cover = render_video_cover(stories[cover_spec["story_index"]], cover_spec["headline"], output_dir / "reel_cover.jpg")
    apply_opening(video_path, cover, shutil.which("ffmpeg"), cover_spec["opening_seconds"])
    from tools.reel_visuals import visual_credits
    script["visual_credits"] = visual_credits(output_dir)
    if script["visual_credits"]:
        script["description"] += "\n\nVisual sources:\n" + "\n".join(script["visual_credits"])
    from tools.reel_credits import apply_end_card
    sources = ["\n".join(part for part in (s.source_label or "Cronisphere published post", s.source_url) if part)
               for s in stories]
    script["source_end_card"] = apply_end_card(video_path, output_dir, sources,
        shutil.which("ffmpeg"), shutil.which("ffprobe"))
    script_path.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    if script.get("version"):
        from tools.video_briefing import finalize_quality
        finalize_quality(video_path, script, shutil.which("ffmpeg"), shutil.which("ffprobe"))
    result: dict[str, Any] = {
        "ok": True,
        "date": target_date.isoformat(),
        "story_count": len(stories),
        "video_path": str(video_path),
        "script_path": str(script_path),
        "rendered_at": utc_now_iso(),
        "upload_requested": upload,
        "forced": force,
        "hook_experiment": hook,
        "reel_cover": cover_spec,
    }

    if upload and youtube_credentials_configured():
        try:
            upload_result = upload_youtube_video(video_path, script)
            result.update(upload_result)
        except Exception as exc:
            error = str(exc)
            token_revoked = "invalid_grant" in error or "expired or revoked" in error
            result.update(
                {
                    "ok": True,
                    "uploaded": False,
                    "upload_skipped": "youtube_oauth_refresh_failed" if token_revoked else "youtube_upload_failed",
                    "upload_error": error,
                    "needs_youtube_reauth": token_revoked,
                }
            )
    elif upload:
        result.update(
            {
                "ok": True,
                "uploaded": False,
                "upload_skipped": "missing_youtube_oauth_credentials",
                "upload_error": "YouTube OAuth credentials are missing on Render",
                "needs_youtube_reauth": True,
            }
        )

    _write_json(manifest_path, result)
    return result


def _daily_youtube_target_date(date_value: str | None = None) -> date:
    if date_value:
        return datetime.strptime(date_value, "%Y-%m-%d").date()
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    # A daily video is strictly about posts published on its own calendar day.
    # If a scheduler starts after midnight, do not silently create yesterday's
    # recap: the collector will look for the new ET day and safely skip if it
    # has no completed posts yet.
    return datetime.now(timezone).date()


def collect_daily_stories(date_value: str) -> list[DailyStory]:
    target_date = datetime.strptime(date_value, "%Y-%m-%d").date()
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    stories: list[DailyStory] = []

    if not OUTPUT_ROOT.exists():
        return _collect_instagram_stories(target_date, timezone)

    for output_dir in OUTPUT_ROOT.iterdir():
        if not output_dir.is_dir() or output_dir.name == "youtube":
            continue
        manifest = read_run_manifest(output_dir)
        if not manifest.get("posted") and manifest.get("publish_status") != "published":
            continue

        published_at = str(manifest.get("published_at") or manifest.get("updated_at") or "")
        published_dt = _parse_datetime(published_at)
        if not published_dt or published_dt.astimezone(timezone).date() != target_date:
            continue

        content = _read_json(output_dir / "content.json")
        caption_path = output_dir / "caption.txt"
        caption = str(content.get("caption") or "")
        if not caption and caption_path.exists():
            caption = caption_path.read_text(encoding="utf-8")

        slides = sorted(output_dir.glob("slide_*.png")) or sorted(output_dir.glob("slide_*.jpg"))
        if not slides:
            continue

        stories.append(
            DailyStory(
                slot=str(manifest.get("scheduled_slot") or "adhoc"),
                topic=str(manifest.get("topic") or content.get("topic") or output_dir.name),
                caption=caption,
                slides=slides,
                published_at=published_at,
                body_text=[str(s) for s in content.get("slides", [])],
                source_label=str((content.get("selected_source") or {}).get("source") or "Cronisphere published post"),
                source_url=str((content.get("selected_source") or {}).get("url") or ""),
            )
        )

    stories.sort(key=lambda item: (SLOT_ORDER.get(item.slot, 99), item.published_at))
    if stories:
        return stories
    return _collect_instagram_stories(target_date, timezone)


def _collect_instagram_stories(
    target_date,
    timezone: ZoneInfo,
) -> list[DailyStory]:
    """Recover the editorial day from Instagram when Render's disk was recycled."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not user_id:
        return []

    try:
        response = requests.get(
            f"https://graph.facebook.com/{version}/{user_id}/media",
            params={
                "fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}",
                "limit": 30,
                "access_token": token,
            },
            timeout=(5, 30),
        )
        response.raise_for_status()
        media_items = response.json().get("data", [])
    except requests.RequestException as exc:
        _log_youtube(f"YOUTUBE_INSTAGRAM_RECOVERY_FAILED error={_safe_request_error(exc)}")
        return []
    recovery_dir = OUTPUT_ROOT / "youtube" / target_date.isoformat() / "instagram"
    recovery_dir.mkdir(parents=True, exist_ok=True)
    recovered: list[DailyStory] = []

    for item in media_items:
        # A recap must never ingest its own narration/caption as news.
        if item.get("media_type") not in {"IMAGE", "CAROUSEL_ALBUM"}:
            continue
        published_at = str(item.get("timestamp") or "")
        published_dt = _parse_datetime(published_at)
        if not published_dt or published_dt.astimezone(timezone).date() != target_date:
            continue

        image_url = _instagram_cover_url(item)
        caption = str(item.get("caption") or "").strip()
        if not image_url or not caption:
            continue

        media_id = str(item.get("id") or len(recovered))
        image_path = recovery_dir / f"{media_id}.jpg"
        image_response = requests.get(image_url, timeout=(5, 45))
        image_response.raise_for_status()
        image_path.write_bytes(image_response.content)
        if not _is_valid_image(image_path):
            _log_youtube(f"YOUTUBE_INSTAGRAM_RECOVERY_SKIP_INVALID_IMAGE id={media_id} url={image_url}")
            image_path.unlink(missing_ok=True)
            continue

        history = _read_json(Path("data/post_history.json")).get("posts", [])
        post = next((p for p in reversed(history)
                     if str((p.get("publish") or {}).get("instagram_media_id")) == media_id
                     and p.get("status") == "published"), {})
        headline = str(post.get("topic") or caption.splitlines()[0]).strip()
        recovered.append(
            DailyStory(
                slot=str(post.get("slot") or "instagram_feed"),
                topic=headline or "Cronisphere Daily",
                caption=caption,
                slides=[image_path],
                published_at=published_at,
                body_text=[str(s) for s in post.get("slides", [])],
                source_label=str((post.get("selected_source") or {}).get("source") or "Cronisphere published post"),
                source_url=str((post.get("selected_source") or {}).get("url") or ""),
            )
        )

    recovered.sort(key=lambda item: item.published_at)
    return recovered


def _instagram_cover_url(item: dict[str, Any]) -> str:
    children = (item.get("children") or {}).get("data") or []
    for child in children:
        if child.get("media_type") == "IMAGE" and child.get("media_url"):
            return str(child["media_url"])
        if child.get("media_type") in {"VIDEO", "REELS"} and child.get("thumbnail_url"):
            return str(child["thumbnail_url"])
    if item.get("media_type") == "IMAGE":
        return str(item.get("media_url") or "")
    if item.get("media_type") in {"VIDEO", "REELS"}:
        return str(item.get("thumbnail_url") or "")
    return ""


def build_daily_script(stories: list[DailyStory], date_value: str) -> dict[str, Any]:
    if os.getenv("YOUTUBE_SPOKEN_SCRIPT_ENABLED", "false").lower() == "true":
        from tools.reel_script import build_spoken_script
        return build_spoken_script(stories, date_value)
    # Keep the established production path until a real free-model preview passes.
    if os.getenv("YOUTUBE_CONTINUOUS_SCRIPT_ENABLED", "false").lower() != "true":
        return _build_legacy_daily_script(stories, date_value)
    from tools.video_briefing import build_script
    return build_script(stories, date_value)


def _build_legacy_daily_script(stories: list[DailyStory], date_value: str) -> dict[str, Any]:
    # Three concise, continuous topical passages make one useful short rather
    # than a stitched-together recap of every carousel.
    segments: list[dict[str, str]] = []

    chapters = _daily_briefing_chapters(stories)
    segment_seconds = min(30, 60 / max(1, len(chapters)))
    for index, chapter in enumerate(chapters, 1):
        story = stories[chapter["story_index"]]
        headline = chapter["headline"]
        summary = chapter["summary"]
        segments.append(
            {
                "kind": "story",
                "format": "stock_daily",
                "slot": story.slot,
                "story_index": chapter["story_index"],
                "layout": STORY_LAYOUTS[(index - 1) % len(STORY_LAYOUTS)],
                "label": chapter["label"],
                "headline": headline,
                "summary": summary,
                "subtitle": _video_subtitle(summary),
                "narration": _daily_chapter_narration(chapter),
                "video_queries": _stock_video_queries(story, headline, summary),
                "max_seconds": segment_seconds,
            }
        )

    return {
        "date": date_value,
        "title": _clean_topic(stories[0].topic, limit=85) if stories else "Markets and AI Explained",
        "description": (
            "A concise look at the day's published Cronisphere posts: markets, "
            "AI infrastructure, and the forces connecting them.\n\n"
            "#Cronisphere #Finance #ArtificialIntelligence #Shorts"
        ),
        "tags": ["Cronisphere", "finance", "AI", "markets", "technology", "news"],
        "segments": segments,
        "video_mode": os.getenv("YOUTUBE_DAILY_VIDEO_MODE", "stock").strip().lower(),
    }


def _daily_briefing_chapters(stories: list[DailyStory]) -> list[dict[str, Any]]:
    chapter_specs = (
        ("MARKETS", "Markets and Capital", {"market_open", "power_close"}),
        ("AI", "AI and Infrastructure", {"ai_lunch", "tech_signal", "night_dossier"}),
        ("BIG PICTURE", "What Matters Next", {"daily_editorial"}),
    )
    chapters: list[dict[str, Any]] = []
    assigned: set[int] = set()
    for label, headline, slots in chapter_specs:
        indexes = [index for index, story in enumerate(stories) if story.slot in slots]
        if not indexes:
            continue
        assigned.update(indexes)
        points = [_daily_briefing_point(stories[index]) for index in indexes]
        chapters.append({"label": label, "headline": _clean_topic(stories[indexes[0]].topic, limit=58), "summary": " ".join(point for point in points if point), "story_index": indexes[0], "source_slots": [stories[index].slot for index in indexes]})
    for index, story in enumerate(stories):
        if index in assigned:
            continue
        chapters.append({"label": _slot_label(story.slot), "headline": _clean_topic(story.topic), "summary": _daily_briefing_point(story), "story_index": index, "source_slots": [story.slot]})
    return chapters


def _daily_briefing_point(story: DailyStory) -> str:
    # Visual character limits must never be applied to spoken sentences.
    headline = _clean_topic(story.topic, limit=len(story.topic) + 1).rstrip(".!?")
    points = []
    for paragraph in (story.caption.splitlines() if story.caption.strip() else story.body_text):
        paragraph = paragraph.strip()
        if not paragraph or paragraph.startswith(("#", "Source:", "Sources:", "Fonte:")):
            continue
        if paragraph.rstrip(".!?").casefold() == headline.casefold():
            continue
        for sentence in _narration_sentences(paragraph):
            if sentence.endswith("?") or re.search(r"\b(follow|subscribe|comment|save this|thread of the day|daily recap|under a minute)\b", sentence, re.I):
                continue
            points.append(sentence)
    # The headline belongs on the cover, not in the voice track. This legacy
    # path is still extractive; the original spoken writer has a separate gate.
    if not points:
        raise ValueError("No complete explanatory sentence available; do not read the article title")
    return " ".join(points[:2])


def _daily_chapter_narration(chapter: dict[str, Any]) -> str:
    summary = str(chapter.get("summary") or "").strip()
    return summary


def render_daily_short(
    stories: list[DailyStory],
    script: dict[str, Any],
    output_dir: Path,
) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required for YouTube rendering")
    if script.get("version") == "continuous_v2":
        from tools.video_briefing import render
        return render(stories, script, output_dir, ffmpeg, ffprobe)
    video_mode = str(script.get("video_mode") or os.getenv("YOUTUBE_DAILY_VIDEO_MODE", "stock")).strip().lower()
    if video_mode in {"stock", "pexels", "reel"}:
        return _render_stock_daily_short(stories, script, output_dir, ffmpeg, ffprobe)

    segment_dir = output_dir / "segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    rendered_segments: list[Path] = []
    for index, segment in enumerate(script["segments"]):
        background_path = None
        if segment["kind"] == "story":
            source_index = int(segment.get("story_index", 0))
            if source_index < len(stories) and stories[source_index].slides:
                background_path = stories[source_index].slides[0]
        elif segment["kind"] == "intro" and stories and stories[0].slides:
            background_path = stories[0].slides[0]
        elif segment["kind"] == "outro" and stories and stories[-1].slides:
            background_path = stories[-1].slides[0]

        frame_path = segment_dir / f"frame_{index:02d}.jpg"
        audio_path = segment_dir / f"audio_{index:02d}.mp3"
        video_path = segment_dir / f"video_{index:02d}.mp4"
        _render_vertical_frame(segment, frame_path, background_path, index, len(script["segments"]))
        _create_narration(segment["narration"], audio_path)
        duration = max(3.8, _media_duration(audio_path, ffprobe))
        _render_segment(frame_path, audio_path, video_path, duration, ffmpeg)
        rendered_segments.append(video_path)

    concat_path = segment_dir / "concat.txt"
    concat_path.write_text(
        "".join(f"file '{path.resolve()}'\n" for path in rendered_segments),
        encoding="utf-8",
    )
    final_path = output_dir / "cronisphere-daily.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(final_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return final_path


def _render_stock_daily_short(
    stories: list[DailyStory],
    script: dict[str, Any],
    output_dir: Path,
    ffmpeg: str,
    ffprobe: str,
) -> Path:
    segment_dir = output_dir / "segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    stock_dir = output_dir / "stock_video"
    stock_dir.mkdir(parents=True, exist_ok=True)

    rendered_segments: list[Path] = []
    stock_sources: list[dict[str, str]] = []
    used_stock_keys: set[str] = set()
    date_label = _daily_video_date_label(script)
    audio_base_speed = 1.0  # Speech timestamps and playback must use the same clock.
    prepared = []
    if script.get("version") == "spoken_v3":
        # Measure the complete reviewed narration before downloading/rendering
        # footage. Never throw away a sentence to meet a per-topic quota.
        from tools.reel_script import prepare_spoken_audio
        prepared = prepare_spoken_audio(stories, script, segment_dir, ffmpeg, ffprobe)

    for index, segment in enumerate(script.get("segments", [])):
        background_path = None
        story: DailyStory | None = None
        if segment.get("kind") == "story":
            source_index = int(segment.get("story_index", 0))
            if source_index < len(stories):
                story = stories[source_index]
                if story.slides:
                    background_path = story.slides[0]
        elif segment.get("kind") == "intro" and stories and stories[0].slides:
            background_path = stories[0].slides[0]
        elif segment.get("kind") == "outro" and stories and stories[-1].slides:
            background_path = stories[-1].slides[0]

        frame_path = segment_dir / f"frame_{index:02d}.jpg"
        audio_path = segment_dir / f"audio_{index:02d}.mp3"
        fast_audio_path = segment_dir / f"audio_{index:02d}_fast.mp3"
        subtitles_path = segment_dir / f"subs_{index:02d}.ass"
        video_path = segment_dir / f"video_{index:02d}.mp4"

        max_seconds = _daily_video_segment_max_seconds(segment)
        narration, duration, speech_words = prepared[index] if prepared else _prepare_daily_narration(
            str(segment.get("narration") or ""), max_seconds, audio_base_speed,
            audio_path, fast_audio_path, ffmpeg, ffprobe,
            preserve_script=bool(segment.get("preserve_narration")),
        )
        segment["narration"] = narration
        _write_daily_video_subtitles(subtitles_path, narration, duration, words=speech_words)

        label = str(
            segment.get("label")
            or _video_slot_label(str(segment.get("slot") or (story.slot if story else "daily")))
        )
        headline = str(segment.get("headline") or (story.topic if story else "Cronisphere Daily"))
        clip_info: dict[str, str] = {}
        try:
            if segment.get("kind") in {"intro", "outro"}:
                branded_frame = _render_daily_brand_frame(
                    segment=segment,
                    stories=stories,
                    destination=frame_path,
                    background_path=background_path,
                    date_label=date_label,
                )
                _render_daily_image_segment(
                    ffmpeg=ffmpeg,
                    image=branded_frame,
                    audio=fast_audio_path,
                    subtitles=subtitles_path,
                    destination=video_path,
                    duration=duration,
                    label=label,
                    headline=headline,
                    date_label=date_label,
                    clean_frame=True,
                )
                clip_info = {"stock_provider": "brand_frame", "stock_url": str(branded_frame)}
            elif segment.get("kind") == "story" and story is not None:
                clip_path, shot_sources = _prepare_story_footage(story, segment, stock_dir, index, duration, used_stock_keys, ffmpeg, ffprobe)
                clip_info = {"stock_provider": "sequence", "shots": shot_sources}
                _render_daily_stock_segment(
                    ffmpeg=ffmpeg,
                    clip=clip_path,
                    audio=fast_audio_path,
                    subtitles=subtitles_path,
                    destination=video_path,
                    duration=duration,
                    label=label,
                    headline=headline,
                    date_label=date_label,
                    source_credit=_footage_credit(shot_sources),
                )
            else:
                raise RuntimeError("stock video is only used for story segments")
        except Exception as exc:
            _log_youtube(
                "YOUTUBE_DAILY_STOCK_FALLBACK "
                f"index={index} slot={segment.get('slot')} error={_safe_request_error(exc)[:240]}"
            )
            if story is None:
                raise
            from tools.reel_visuals import ensure_story_photo, photo_credit
            fallback_image, photo_meta = ensure_story_photo(story, output_dir)
            clip_info = {"stock_provider": "licensed_photo", "stock_url": photo_meta["source_url"]}
            _render_daily_image_segment(
                ffmpeg=ffmpeg,
                image=fallback_image,
                audio=fast_audio_path,
                subtitles=subtitles_path,
                destination=video_path,
                duration=duration,
                label=label,
                headline=headline,
                date_label=date_label,
                source_credit=photo_credit(photo_meta),
            )

        rendered_segments.append(video_path)
        stock_sources.extend(clip_info.pop("shots", []) or [
            {
                "slot": str(segment.get("slot") or ""),
                "headline": headline,
                "duration": f"{duration:.2f}",
                "audio_speed": f"{audio_base_speed:.2f}",
                **clip_info,
            }
        ])

    concat_path = segment_dir / "concat.txt"
    concat_path.write_text(
        "".join(f"file '{path.resolve()}'\n" for path in rendered_segments),
        encoding="utf-8",
    )
    final_path = output_dir / "cronisphere-daily.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(final_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    (output_dir / "video_sources.json").write_text(
        json.dumps(stock_sources, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return final_path


def _render_daily_brand_frame(
    *,
    segment: dict[str, Any],
    stories: list[DailyStory],
    destination: Path,
    background_path: Path | None,
    date_label: str,
) -> Path:
    palette = YOUTUBE_PALETTES.get(str(segment.get("slot") or "daily"), YOUTUBE_PALETTES["daily"])
    accent = palette["accent"][:3]
    ink = (25, 28, 31, 255)
    paper = (255, 255, 255, 255)
    muted = (206, 214, 220, 235)

    if background_path and background_path.exists():
        try:
            with Image.open(background_path) as source:
                bg = _cover_resize(source.convert("RGB"), CANVAS).convert("RGBA")
                bg = bg.filter(ImageFilter.GaussianBlur(18))
                bg.alpha_composite(Image.new("RGBA", CANVAS, (0, 0, 0, 112)))
        except Exception:
            bg = Image.new("RGBA", CANVAS, (8, 10, 13, 255))
    else:
        bg = Image.new("RGBA", CANVAS, (8, 10, 13, 255))

    canvas = bg
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle((0, 0, 1080, 1920), fill=(5, 7, 9, 106))
    draw.rectangle((0, 0, 1080, 188), fill=(*accent, 238))
    draw.rectangle((0, 188, 1080, 204), fill=ink)
    draw.rectangle((74, 1460, 1006, 1700), fill=(0, 0, 0, 206))
    draw.rectangle((74, 1452, 290, 1466), fill=(*accent, 255))

    _paste_clean_video_logo(canvas, (82, 48), (86, 86), invert=False)
    draw.text((190, 72), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 42), fill=ink)
    draw.text((1006, 78), date_label, font=_font("Roboto-Bold.ttf", 32), fill=ink, anchor="ra")

    is_intro = segment.get("kind") == "intro"
    eyebrow = "DAILY VIDEO RECAP" if is_intro else "END OF BRIEFING"
    headline = str(segment.get("headline") or "Cronisphere Daily")
    if is_intro:
        subline = f"{len(stories)} posts from the day in under one minute."
    else:
        subline = "Read the carousels in the feed and save the briefing."

    draw.text((86, 342), eyebrow, font=_font("Roboto-Bold.ttf", 34), fill=(*accent, 255))
    headline_font = _fit_font(draw, headline.upper(), "Roboto-Bold.ttf", 92, 48, 900, 380)
    headline_wrapped = _wrap(draw, headline.upper(), headline_font, 900)
    draw.multiline_text((82, 438), headline_wrapped, font=headline_font, fill=paper, spacing=18)

    sub_font = _fit_font(draw, subline, "Roboto-Bold.ttf", 48, 32, 850, 150)
    draw.multiline_text((112, 1498), _wrap(draw, subline, sub_font, 840), font=sub_font, fill=paper, spacing=12)
    draw.text((112, 1638), "@cronispherenews", font=_font("Roboto-Bold.ttf", 31), fill=muted)

    if is_intro:
        y = 930
        for index, story in enumerate(stories[:4], 1):
            label = _video_slot_label(story.slot)
            line = _shorten(_clean_topic(story.topic), 64)
            draw.rectangle((82, y + 5, 132, y + 55), fill=(*accent, 255))
            draw.text((107, y + 15), str(index), font=_font("Roboto-Bold.ttf", 27), fill=ink, anchor="ma")
            draw.text((158, y - 2), label, font=_font("Roboto-Bold.ttf", 24), fill=(*accent, 255))
            draw.text((158, y + 32), line, font=_font("Roboto-Bold.ttf", 30), fill=paper)
            y += 128

    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(destination, "JPEG", quality=94, optimize=True)
    return destination


def _daily_video_audio_speed() -> float:
    try:
        speed = float(os.getenv("YOUTUBE_DAILY_AUDIO_SPEED", "1.0"))
    except ValueError:
        return 1.0
    return max(0.85, min(1.15, speed))


def _daily_video_segment_max_seconds(segment: dict[str, Any]) -> float:
    if segment.get("max_seconds") is not None:
        try:
            ceiling = 60.0 if segment.get("preserve_narration") else 30.0
            return max(4.0, min(ceiling, float(segment["max_seconds"])))
        except (TypeError, ValueError):
            pass
    key = "YOUTUBE_DAILY_MAX_SECONDS_PER_STORY" if segment.get("kind") == "story" else "YOUTUBE_DAILY_MAX_SECONDS_INTRO_OUTRO"
    default = "15" if segment.get("kind") == "story" else "6"
    try:
        seconds = float(os.getenv(key, default))
    except ValueError:
        seconds = float(default)
    return max(4.0, min(30.0, seconds))


def _fit_daily_video_narration(text: str, max_seconds: float, audio_speed: float) -> str:
    max_words = max(1, int((max_seconds - 0.35) * 2.1 * audio_speed))
    selected = []
    for sentence in _narration_sentences(text):
        if len(" ".join([*selected, sentence]).split()) > max_words:
            break
        selected.append(sentence)
    if not selected:
        raise ValueError("No complete narration sentence fits the segment; rewrite the script")
    return " ".join(selected)


def _narration_sentences(text: str) -> list[str]:
    from tools.spoken_text import complete_sentences
    return complete_sentences(text)


def _prepare_daily_narration(text, max_seconds, speed, audio_path, fast_audio_path, ffmpeg, ffprobe, *, preserve_script=False):
    from tools.video_briefing import synthesize, align_scenes
    # No atempo processing: timestamps must describe the actual final voice.
    narration = text.strip() if preserve_script else _fit_daily_video_narration(text, max_seconds, 1.0)
    if preserve_script and " ".join(_narration_sentences(narration)) != narration:
        raise ValueError("Reviewed narration contains an incomplete sentence")
    while narration:
        audio_path.unlink(missing_ok=True)
        fast_audio_path.unlink(missing_ok=True)
        words = asyncio.run(synthesize(narration, audio_path,
            **({"rate": "+0%", "pitch": "+0Hz"} if preserve_script else {})))
        measured = _media_duration(audio_path, ffprobe)
        if measured <= 0:
            raise RuntimeError("Narration has no measurable audio")
        align_scenes({"narration": narration, "scenes": [{"narration": narration}]}, words, measured)
        if measured + 0.35 <= max_seconds:
            shutil.copyfile(audio_path, fast_audio_path)
            audio_path.with_suffix(".words.json").write_text(json.dumps(words, ensure_ascii=False))
            return narration, max(3.6, measured + 0.35), words
        if preserve_script:
            raise RuntimeError("Reviewed narration exceeds its time budget; rewrite it, never remove its ending")
        # Shorten content, not words or playback time. Re-synthesize and measure.
        narration = " ".join(_narration_sentences(narration)[:-1])
    raise RuntimeError("Narration exceeds its time budget; refusing to cut off speech")


def _speed_up_audio(ffmpeg: str, source: Path, destination: Path, speed: float, ffprobe: str) -> None:
    if (
        destination.exists()
        and destination.stat().st_mtime >= source.stat().st_mtime
        and _audio_is_valid(destination, ffprobe)
    ):
        return
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(source),
            "-filter:a",
            f"atempo={speed:.3f}",
            "-vn",
            "-codec:a",
            "libmp3lame",
            "-q:a",
            "3",
            str(destination),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _render_daily_stock_segment(
    *,
    ffmpeg: str,
    clip: Path,
    audio: Path,
    subtitles: Path,
    destination: Path,
    duration: float,
    label: str,
    headline: str,
    date_label: str,
    source_credit: str = "Illustrative footage",
    story_layout: bool = False,
    subject_box=None,
    hidden_lead_in: float = 0.0,
) -> None:
    safe_duration = float(duration)
    if not math.isfinite(safe_duration) or safe_duration <= 0:
        raise ValueError("Scene duration must be finite and positive")
    if not 0 <= hidden_lead_in <= 3 or hidden_lead_in >= safe_duration:
        raise ValueError("Hidden video lead-in must fit the three-second opening cover")
    from tools.reel_visuals import render_editorial_overlay, story_media_filter
    overlay = render_editorial_overlay(headline, label, source_credit, destination.with_suffix(".overlay.png"), story_layout=story_layout)
    background = story_media_filter(subject_box) if story_layout else (
        "[0:v]split=2[washsrc][mainsrc];"
        "[washsrc]scale=1080:1320:force_original_aspect_ratio=increase,crop=1080:1320,boxblur=20:2[wash];"
        "[mainsrc]scale=1080:1320:force_original_aspect_ratio=decrease[main];"
        "[wash][main]overlay=(W-w)/2:(H-h)/2,pad=1080:1920:0:0:black,setsar=1[bg];"
    )
    if hidden_lead_in:
        # The opening card covers these frames. Start the actual source clip
        # when that card ends, so no loop or frozen footage is visible.
        background = (f"[0:v]tpad=start_mode=clone:start_duration={hidden_lead_in:.3f}[footage];"
                      + background.replace("[0:v]", "[footage]"))
    filter_complex = background + (
        "[bg][2:v]overlay=0:0:shortest=1,"
        f"{_subtitles_filter(subtitles)},fps=25,format=yuv420p[vout]"
    )
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(clip),
            "-i",
            str(audio),
            "-loop", "1", "-i", str(overlay),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "1:a:0",
            "-t",
            f"{safe_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
            "-crf",
            os.getenv("YOUTUBE_FFMPEG_CRF", "23"),
            "-threads",
            os.getenv("YOUTUBE_FFMPEG_THREADS", "1"),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "44100",
            "-shortest",
            str(destination),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _render_daily_image_segment(
    *,
    ffmpeg: str,
    image: Path,
    audio: Path,
    subtitles: Path,
    destination: Path,
    duration: float,
    label: str,
    headline: str,
    date_label: str,
    clean_frame: bool = False,
    source_credit: str = "Illustrative photo",
    story_layout: bool = False,
) -> None:
    safe_duration = max(duration, 3.6)
    extra_inputs = []
    if clean_frame:
        filter_complex = (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,"
            "fps=25,format=yuv420p[vout]"
        )
    else:
        from tools.reel_visuals import render_editorial_overlay, story_media_filter
        overlay = render_editorial_overlay(headline, label, source_credit, destination.with_suffix(".overlay.png"), story_layout=story_layout)
        extra_inputs = ["-loop", "1", "-i", str(overlay)]
        background = story_media_filter() if story_layout else (
            "[0:v]scale=1080:1320:force_original_aspect_ratio=increase,"
            "crop=1080:1320,pad=1080:1920:0:0:black,setsar=1[bg];"
        )
        filter_complex = background + (
            "[bg][2:v]overlay=0:0:shortest=1,"
            f"{_subtitles_filter(subtitles)},fps=25,format=yuv420p[vout]"
        )
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            str(image),
            "-i",
            str(audio),
            *extra_inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "1:a:0",
            "-t",
            f"{safe_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
            "-crf",
            os.getenv("YOUTUBE_FFMPEG_CRF", "23"),
            "-threads",
            os.getenv("YOUTUBE_FFMPEG_THREADS", "1"),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "44100",
            "-shortest",
            str(destination),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _prepare_story_footage(story, segment, output_dir, index, duration, used_keys, ffmpeg, ffprobe):
    """Use two different shots for long passages, without looping short source clips."""
    count = 2 if duration > 9 else 1
    shot_duration = duration / count
    clips, sources = [], []
    for shot in range(count):
        clip, meta = _download_daily_stock_clip(story, segment, output_dir, index * 10 + shot,
                                               shot_duration, used_keys)
        clips.append(clip)
        sources.append(meta)
    if len(clips) == 1:
        return clips[0], sources
    destination = output_dir / f"sequence_{index:02d}.mp4"
    command = [ffmpeg, "-y"]
    filters = []
    for i, clip in enumerate(clips):
        command.extend(["-i", str(clip)])
        filters.append(f"[{i}:v]trim=duration={shot_duration:.3f},setpts=PTS-STARTPTS,split=2[b{i}][f{i}]")
        filters.append(f"[b{i}]scale=1080:1320:force_original_aspect_ratio=increase,crop=1080:1320,boxblur=20:2[w{i}]")
        filters.append(f"[f{i}]scale=1080:1320:force_original_aspect_ratio=decrease[m{i}]")
        filters.append(f"[w{i}][m{i}]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=25[v{i}]")
    filters.append("".join(f"[v{i}]" for i in range(count)) + f"concat=n={count}:v=1:a=0[out]")
    command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-an", "-t", f"{duration:.3f}",
                    "-c:v", "libx264", "-preset", os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
                    "-threads", "1", "-pix_fmt", "yuv420p", str(destination)])
    subprocess.run(command, check=True, capture_output=True, text=True)
    if _media_duration(destination, ffprobe) + 0.08 < duration:
        raise RuntimeError("Footage sequence is too short; refusing to cut off narration")
    return destination, sources


def _download_daily_stock_clip(
    story: DailyStory,
    segment: dict[str, Any],
    output_dir: Path,
    index: int,
    needed_duration: float,
    used_keys: set[str] | None = None,
) -> tuple[Path, dict[str, str]]:
    from tools.reel_visuals import subject_queries, representative
    used_keys = used_keys if used_keys is not None else set()
    destination = output_dir / f"clip_{index:02d}.mp4"
    meta_path = destination.with_suffix(".json")
    if destination.exists() and destination.stat().st_size > 100_000 and meta_path.exists():
        cached = _stock_meta_for_output(_read_json(meta_path))
        key = _stock_video_memory_key(cached)
        matches = any(cached.get("stock_query") == q and representative(
            cached.get("stock_title", "") + " " + cached.get("stock_description", ""), anchors)
            for q, anchors in subject_queries(story))
        if key and key not in used_keys and all(cached.get(k) for k in ("stock_license_url", "stock_license", "stock_author", "stock_url")) and matches and _media_duration(destination, shutil.which("ffprobe")) + 0.05 >= needed_duration:
            used_keys.add(key)
            return destination, cached

    target_date = _stock_target_date(output_dir)
    recent_keys = _recent_stock_video_keys(target_date)
    last_error = ""
    for query, anchors in subject_queries(story):
        candidates = _search_stock_video_candidates(query, limit=8)
        if candidates:
            seed = f"{story.topic}:{query}"
            offset = (target_date.toordinal() + int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)) % len(candidates)
            candidates = candidates[offset:] + candidates[:offset]
            candidates.sort(key=lambda item: item.get("provider") != "Wikimedia Commons")
        for candidate in candidates:
            if not all(candidate.get(k) for k in ("license_url", "license", "author", "source_url")) or not representative(str(candidate.get("title") or "") + " " + str(candidate.get("description") or ""), anchors):
                continue
            key = _stock_video_memory_key(candidate)
            if key and (key in recent_keys or key in used_keys):
                continue
            url = str(candidate.get("video_url") or "")
            if not url:
                continue
            try:
                destination.unlink(missing_ok=True)
                _download_stock_video(url, destination)
                if destination.exists() and destination.stat().st_size > 100_000:
                    if _media_duration(destination, shutil.which("ffprobe")) + 0.05 < needed_duration:
                        last_error = "Source clip is too short; looping is disabled"
                        continue
                    meta = {
                        "stock_provider": str(candidate.get("provider") or ""),
                        "stock_remote_id": str(candidate.get("remote_id") or ""),
                        "stock_url": str(candidate.get("source_url") or url),
                        "stock_title": str(candidate.get("title") or ""),
                        "stock_description": str(candidate.get("description") or ""),
                        "stock_author": str(candidate.get("author") or ""),
                        "stock_author_url": str(candidate.get("author_url") or ""),
                        "stock_query": query,
                        "stock_license": str(candidate.get("license") or ""),
                        "stock_license_url": str(candidate.get("license_url") or ""),
                        "stock_context": str(candidate.get("context") or "Illustrative footage"),
                        "stock_capture_date": str(candidate.get("capture_date") or ""),
                    }
                    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    _record_stock_video_use(target_date, meta)
                    if key:
                        used_keys.add(key)
                    return destination, _stock_meta_for_output(meta)
            except Exception as exc:
                last_error = _safe_request_error(exc)[-500:]
    raise RuntimeError(f"Could not download stock clip for {story.topic}: {last_error}")


def _stock_meta_for_output(meta: dict[str, Any]) -> dict[str, str]:
    return {
        key: str(meta.get(key) or "")
        for key in (
            "stock_provider",
            "stock_remote_id",
            "stock_url",
            "stock_title",
            "stock_description",
            "stock_author",
            "stock_author_url",
            "stock_query",
            "stock_license",
            "stock_license_url",
            "stock_context",
            "stock_capture_date",
        )
    }


def _stock_credit(meta: dict) -> str:
    when = " / " + meta["stock_capture_date"] if meta.get("stock_capture_date") else ""
    return f"{meta.get('stock_context', 'Illustrative footage')}{when} | {meta.get('stock_author', '')} / {meta.get('stock_provider', '')}"


def _footage_credit(sources: list[dict]) -> str:
    if len(sources) == 1:
        return _stock_credit(sources[0])
    archive_count = sum("archive" in s.get("stock_context", "").lower() for s in sources)
    label = "Archive footage" if archive_count == len(sources) else "Illustrative footage"
    if 0 < archive_count < len(sources):
        label = "Archive and illustrative footage"
    return label + " | Credits on final frame"


def _search_stock_video_candidates(query: str, limit: int, *, errors=None) -> list[dict[str, str]]:
    providers = [
        provider.strip().lower()
        for provider in os.getenv("VIDEO_PROVIDERS", "commons,pexels,pixabay").split(",")
        if provider.strip()
    ]
    candidates: list[dict[str, str]] = []
    for provider in providers:
        try:
            if provider == "commons":
                from tools.reel_visuals import commons_videos
                candidates.extend(commons_videos(query, limit))
            elif provider == "pexels":
                candidates.extend(_search_pexels_videos(query, limit))
            elif provider == "pixabay":
                candidates.extend(_search_pixabay_videos(query, limit))
        except Exception as exc:
            if errors is not None:
                errors.append(type(exc).__name__)
            _log_youtube(f"YOUTUBE_STOCK_SEARCH_FAILED provider={provider} query={query[:100]} error={_safe_request_error(exc)}")
    return candidates


def _search_pexels_videos(query: str, limit: int) -> list[dict[str, str]]:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    response = requests.get(
        "https://api.pexels.com/v1/videos/search",
        headers={"Authorization": api_key},
        params={
            "query": query,
            "per_page": min(max(limit, 1), 30),
            "size": "medium",
            "locale": "en-US",
        },
        timeout=(5, 20),
    )
    response.raise_for_status()
    candidates: list[dict[str, str]] = []
    for video in response.json().get("videos", []):
        # Visually inspected 2026-10-15: this is an untextured floating iPod
        # rotation, not filmed hardware. Its title omits the animation label,
        # and the frame reviewer previously accepted it incorrectly.
        if str(video.get("id")) == "9558108":
            continue
        video_url = _pexels_video_file_url(video)
        if not video_url:
            continue
        candidates.append(
            {
                "provider": "pexels",
                "remote_id": str(video.get("id") or ""),
                "source_url": str(video.get("url") or ""),
                "video_url": video_url,
                "duration": video.get("duration"),
                "title": str(video.get("url") or "").rstrip("/").rsplit("/", 1)[-1].replace("-", " "),
                "author": str((video.get("user") or {}).get("name") or ""),
                "author_url": str((video.get("user") or {}).get("url") or ""),
                "license": "Pexels License",
                "license_url": "https://www.pexels.com/license/",
                "context": "Illustrative footage",
            }
        )
    return candidates


def _pexels_video_file_url(video: dict[str, Any]) -> str:
    max_bytes = _stock_video_max_bytes()
    files = video.get("video_files") if isinstance(video.get("video_files"), list) else []
    candidates = []
    for item in files:
        if not isinstance(item, dict):
            continue
        link = str(item.get("link") or "")
        width = int(item.get("width") or 0)
        height = int(item.get("height") or 0)
        file_size = int(item.get("file_size") or 0)
        if not link or not link.lower().split("?", 1)[0].endswith(".mp4"):
            continue
        portrait = height > width and width >= 600 and height >= 960
        landscape = width >= height and width >= 960 and height >= 360
        if not (portrait or landscape):
            continue
        if file_size and file_size > max_bytes:
            continue
        candidates.append((0 if portrait else 1, abs(width - 1080), abs(height - 1920), file_size or max_bytes, link))
    candidates.sort()
    return candidates[0][4] if candidates else ""


def _search_pixabay_videos(query: str, limit: int) -> list[dict[str, str]]:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []
    response = requests.get(
        "https://pixabay.com/api/videos/",
        params={
            "key": api_key,
            "q": query,
            "video_type": "film",
            "safesearch": "true",
            "min_width": 960,
            "min_height": 360,
            "per_page": min(max(limit, 3), 20),
            "order": "popular",
        },
        timeout=(5, 20),
    )
    response.raise_for_status()
    candidates: list[dict[str, str]] = []
    for hit in response.json().get("hits", []):
        video_url = _pixabay_video_file_url(hit)
        if not video_url:
            continue
        user = str(hit.get("user") or "")
        user_id = str(hit.get("user_id") or "")
        candidates.append(
            {
                "provider": "pixabay",
                "remote_id": str(hit.get("id") or ""),
                "source_url": str(hit.get("pageURL") or ""),
                "video_url": video_url,
                "duration": hit.get("duration"),
                # The search query is not evidence of what the returned clip shows.
                "title": str(hit.get("tags") or ""),
                "author": user,
                "author_url": f"https://pixabay.com/users/{user}-{user_id}/" if user and user_id else "",
                "license": "Pixabay Content License",
                "license_url": "https://pixabay.com/service/license-summary/",
                "context": "Illustrative footage",
            }
        )
    return candidates


def _pixabay_video_file_url(hit: dict[str, Any]) -> str:
    max_bytes = _stock_video_max_bytes()
    videos = hit.get("videos") if isinstance(hit.get("videos"), dict) else {}
    candidates = []
    for rank, key in enumerate(("medium", "small", "large", "tiny")):
        item = videos.get(key)
        if not isinstance(item, dict):
            continue
        link = str(item.get("url") or "")
        width = int(item.get("width") or 0)
        height = int(item.get("height") or 0)
        file_size = int(item.get("size") or 0)
        if not link or width < height or width < 960 or height < 360:
            continue
        if file_size and file_size > max_bytes:
            continue
        candidates.append((rank, abs(width - 1280), file_size or max_bytes, link))
    candidates.sort()
    return candidates[0][3] if candidates else ""


def _download_stock_video(url: str, destination: Path) -> None:
    from tools.reel_visuals import footage_user_agent
    if not url:
        raise ValueError("empty stock video URL")
    destination.parent.mkdir(parents=True, exist_ok=True)
    max_bytes = _stock_video_max_bytes()
    with requests.get(url, headers={"User-Agent": footage_user_agent()}, stream=True, timeout=(5, 45)) as response:
        response.raise_for_status()
        content_length = int(response.headers.get("Content-Length") or 0)
        if content_length and content_length > max_bytes:
            raise RuntimeError(f"stock video too large: {content_length} bytes")
        total = 0
        with destination.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(f"stock video exceeded max bytes: {total}")
                handle.write(chunk)


def _stock_video_max_bytes() -> int:
    try:
        return int(os.getenv("YOUTUBE_DAILY_STOCK_MAX_BYTES", "60000000"))
    except ValueError:
        return 60_000_000


def _stock_video_queries(
    story: DailyStory,
    headline: str,
    summary: str,
    provided: object = None,
) -> list[str]:
    queries = _clean_stock_queries(provided)
    text = " ".join([story.slot, story.topic, story.caption, headline, summary]).lower()
    queries.append(_clean_stock_query(headline or story.topic))
    if any(term in text for term in ("fed", "bce", "rates", "tassi", "wall street", "mercati", "borsa", "market", "financial", "bank")):
        queries.extend(["financial markets trading floor", "stock market screens trading desk", "central bank finance"])
    if any(term in text for term in ("openai", "anthropic", "chatgpt", "llm", "agent")) or re.search(r"\bai\b", text):
        queries.extend(["artificial intelligence data center", "software engineers monitors", "server room artificial intelligence"])
    if any(term in text for term in ("nvidia", "chip", "gpu", "compute", "data center")):
        queries.extend(["data center servers", "semiconductor chip manufacturing", "gpu server racks"])
    if any(term in text for term in ("private equity", "kkr", "ipo", "m&a", "merger", "earnings")):
        queries.extend(["corporate finance meeting", "investment banking office", "business district finance"])
    if any(term in text for term in ("cyber", "hack", "security", "rogue")):
        queries.extend(["cybersecurity operations center", "code security monitoring", "network security screen"])
    queries.append("technology finance newsroom")
    seen: set[str] = set()
    cleaned: list[str] = []
    for query in queries:
        query = _clean_stock_query(query)
        key = query.lower()
        if query and key not in seen:
            seen.add(key)
            cleaned.append(query)
    return cleaned[:8]


def _clean_stock_queries(value: object) -> list[str]:
    if isinstance(value, list):
        return [_clean_stock_query(str(item)) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [_clean_stock_query(value)]
    return []


def _clean_stock_query(text: str) -> str:
    text = re.sub(r"\s+-\s+[^-]{2,50}$", "", str(text))
    text = re.sub(r"[^A-Za-z0-9& ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    words = [word for word in text.split() if word.lower() not in {"cronisphere", "notizia", "giorno"}]
    return " ".join(words[:8])


def _stock_target_date(output_dir: Path) -> date:
    for part in reversed(output_dir.parts):
        try:
            return date.fromisoformat(part)
        except ValueError:
            continue
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    return datetime.now(timezone).date()


def _stock_video_usage_path() -> Path:
    return OUTPUT_ROOT / "youtube" / "video_usage.json"


def _recent_stock_video_keys(target_date: date) -> set[str]:
    raw = _read_json(_stock_video_usage_path())
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    try:
        repeat_days = int(os.getenv("YOUTUBE_DAILY_VIDEO_REPEAT_DAYS", "8"))
    except ValueError:
        repeat_days = 8
    keys: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        used_raw = str(item.get("date") or "")
        try:
            used_date = date.fromisoformat(used_raw)
        except ValueError:
            continue
        if timedelta(0) <= target_date - used_date <= timedelta(days=max(0, repeat_days)):
            key = _stock_video_memory_key(item)
            if key:
                keys.add(key)
    return keys


def _record_stock_video_use(target_date: date, meta: dict[str, Any]) -> None:
    path = _stock_video_usage_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = _read_json(path)
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    entry = {"date": target_date.isoformat(), **meta}
    items.append(entry)
    raw["items"] = items[-180:]
    _write_json(path, raw)


def _stock_video_memory_key(item: dict[str, Any]) -> str:
    provider = str(item.get("provider") or item.get("stock_provider") or "").strip().lower()
    remote_id = str(item.get("remote_id") or item.get("stock_remote_id") or "").strip()
    source_url = str(item.get("source_url") or item.get("stock_url") or "").strip()
    if provider and remote_id:
        return f"{provider}:{remote_id}"
    if provider and source_url:
        return f"{provider}:{source_url}"
    return source_url


def _daily_video_date_label(script: dict[str, Any]) -> str:
    # Keep the video evergreen: the publication date adds no editorial value.
    return "DAILY EDITION"


def _write_daily_video_subtitles(path: Path, text: str, duration: float, *, words=None) -> None:
    from tools.video_briefing import align_scenes, write_captions
    if not words:
        raise ValueError("Speech word timestamps are required; evenly timed subtitles are disabled")
    align_scenes({"narration": text, "scenes": [{"narration": text}]}, words, duration)
    write_captions(words, path, post_style=True)


def _caption_chunks(text: str) -> list[str]:
    words = re.sub(r"\s+", " ", text).strip().split()
    chunks: list[str] = []
    index = 0
    while index < len(words):
        take = 5 if len(words[index]) < 8 else 4
        chunks.append(_shorten(" ".join(words[index : index + take]), 42))
        index += take
    return chunks or ["CRONISPHERE"]


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole = int(seconds % 60)
    centiseconds = int(math.floor((seconds - int(seconds)) * 100))
    return f"{hours}:{minutes:02d}:{whole:02d}.{centiseconds:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def _video_drawtext(text: str, x: int, y: int, size: int, *, anchor_right: bool = False) -> str:
    escaped = str(text).replace("\\", "\\\\").replace("'", " ").replace(":", "\\:")
    x_expr = f"{x}-text_w" if anchor_right else str(x)
    return (
        f"drawtext=fontfile={shlex.quote(str(ASSETS_DIR / 'Roboto-Bold.ttf'))}:"
        f"text='{escaped}':x={x_expr}:y={y}:fontsize={size}:"
        "fontcolor=white:shadowcolor=black@0.72:shadowx=2:shadowy=2"
    )


def _subtitles_filter(path: Path) -> str:
    return (
        "subtitles="
        f"filename={shlex.quote(str(path.resolve()))}:"
        f"fontsdir={shlex.quote(str(ASSETS_DIR.resolve()))}"
    )


def _video_slot_label(slot: str) -> str:
    return _slot_label(slot).replace("CAPITAL & POWER", "POWER CLOSE")


def _limit_words(text: str, limit: int) -> str:
    words = re.sub(r"\s+", " ", text).strip().split()
    if len(words) <= limit:
        return " ".join(words).rstrip(" ,;:")
    words = words[:limit]
    weak_endings = {
        "a", "ad", "al", "allo", "alla", "ai", "agli", "alle", "da", "dal",
        "dalla", "dei", "del", "della", "delle", "degli", "di", "e", "gli",
        "il", "in", "la", "le", "lo", "nel", "nella", "nelle", "o", "per",
        "su", "tra", "un", "una", "uno",
    }
    while words and words[-1].strip(" ,;:.").lower() in weak_endings:
        words.pop()
    return " ".join(words).rstrip(" ,;:.")


def youtube_credentials_configured() -> bool:
    return all(
        os.getenv(name, "").strip()
        for name in (
            "YOUTUBE_CLIENT_ID",
            "YOUTUBE_CLIENT_SECRET",
            "YOUTUBE_REFRESH_TOKEN",
        )
    )


def upload_youtube_video(video_path: Path, script: dict[str, Any]) -> dict[str, Any]:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    credentials = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    privacy_status = os.getenv("YOUTUBE_PRIVACY_STATUS", "private").strip()
    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": script["title"][:100],
                "description": script["description"][:5000],
                "tags": script["tags"],
                "categoryId": "25",
                "defaultLanguage": "it",
            },
            "status": {
                "privacyStatus": privacy_status,
                "selfDeclaredMadeForKids": False,
                "containsSyntheticMedia": True,
            },
        },
        media_body=MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True),
        notifySubscribers=False,
    )
    response = request.execute()
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video id: {response}")
    return {
        "uploaded": True,
        "youtube_video_id": video_id,
        "youtube_url": f"https://www.youtube.com/shorts/{video_id}",
        "youtube_privacy_status": privacy_status,
        "uploaded_at": utc_now_iso(),
    }


def publish_daily_video_to_instagram(date_value: str | None = None) -> dict[str, Any]:
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))
    target_date = (
        datetime.strptime(date_value, "%Y-%m-%d").date()
        if date_value
        else datetime.now(timezone).date()
    )
    output_dir = OUTPUT_ROOT / "youtube" / target_date.isoformat()
    manifest_path = output_dir / "run.json"
    manifest = _read_json(manifest_path)
    video_path = Path(str(manifest.get("video_path") or output_dir / "cronisphere-daily.mp4"))
    if not video_path.is_absolute():
        video_path = Path(video_path)
    if not video_path.exists():
        return {
            "ok": True,
            "skipped": True,
            "skip_reason": "youtube_daily_video_missing",
            "error": f"YouTube daily video not found for {target_date.isoformat()}: {video_path}",
            "date": target_date.isoformat(),
        }

    script_path = output_dir / "script.json"
    script = _read_json(script_path)
    caption = _instagram_reel_caption(script, target_date.isoformat())

    from tools.instagram_graph import publish_reel, publish_story, publish_video_story

    result: dict[str, Any] = {
        "ok": True,
        "date": target_date.isoformat(),
        "video_path": str(video_path),
    }
    cover_path = output_dir / "reel_cover.jpg"
    if not cover_path.is_file() or not _is_valid_image(cover_path):
        return {**result, "ok": False, "error": "Reel cover missing or invalid; regenerate the daily video before publishing"}
    if script.get("source_end_card"):
        from tools.reel_credits import require_end_card
        require_end_card(video_path, script["source_end_card"])
    if script.get("version"):
        from tools.video_briefing import require_quality
        require_quality(video_path)
    result.update(publish_reel(str(video_path), caption, str(output_dir), cover_path=str(cover_path)))
    try:
        result.update(publish_video_story(str(video_path), str(output_dir)))
    except Exception as exc:
        fallback_story_path = _render_instagram_video_story_fallback(script, output_dir, target_date.isoformat())
        fallback_result = publish_story(str(fallback_story_path), str(output_dir), prepare=False)
        result.update(
            {
                "video_story_posted": False,
                "video_story_error": str(exc),
                "story_fallback_posted": fallback_result.get("story_posted", False),
                "instagram_story_media_id": fallback_result.get("instagram_story_media_id"),
                "story_fallback_path": str(fallback_story_path),
            }
        )

    manifest.update(
        {
            "instagram_reel": {
                "posted": result.get("reel_posted", False),
                "instagram_reel_media_id": result.get("instagram_reel_media_id"),
                "posted_at": utc_now_iso(),
            },
            "instagram_video_story": {
                "posted": result.get("video_story_posted", False),
                "instagram_video_story_media_id": result.get("instagram_video_story_media_id"),
                "error": result.get("video_story_error"),
                "fallback_posted": result.get("story_fallback_posted", False),
                "instagram_story_media_id": result.get("instagram_story_media_id"),
                "fallback_path": result.get("story_fallback_path"),
                "posted_at": utc_now_iso(),
            },
        }
    )
    _write_json(manifest_path, manifest)
    return result


def _instagram_reel_caption(script: dict[str, Any], date_value: str) -> str:
    if script.get("credits_placement") == "end_card" and not script.get("source_end_card"):
        raise ValueError("Source end card is incomplete; regenerate before publishing")
    date_label = datetime.strptime(date_value, "%Y-%m-%d").strftime("%B %d, %Y")
    title = str(script.get("title") or f"Markets and AI briefing for {date_label}")
    summary = script.get("instagram_summary")
    if not summary:
        parts = []
        for segment in script.get("segments", []):
            if segment.get("kind") != "story":
                continue
            headline = str(segment.get("headline") or "").strip()
            sentences = _narration_sentences(str(segment.get("narration") or ""))
            if sentences and sentences[0].rstrip(".!?").casefold() == headline.rstrip(".!?").casefold():
                sentences = sentences[1:]
            parts.append("\n".join(p for p in (headline, sentences[0] if sentences else "") if p))
        summary = "\n\n".join(dict.fromkeys(parts))
    # Old renders retain caption attribution until an end card is actually
    # rendered. The publisher checks its video hash before using a clean caption.
    credits = ("\n\nVisual sources:\n" + "\n".join(script["visual_credits"])
               if script.get("visual_credits") and not script.get("source_end_card") else "")
    caption = (
        f"{summary or title}\n\n"
        "#Cronisphere #Finance #ArtificialIntelligence #Markets #TechNews #Investing"
    ) + credits
    if len(caption) > 2200:
        raise ValueError("Visual attribution exceeds the Instagram caption limit; shorten the credits without omitting required attribution")
    return caption


def _render_instagram_video_story_fallback(
    script: dict[str, Any],
    output_dir: Path,
    date_value: str,
) -> Path:
    segments = [segment for segment in script.get("segments", []) if segment.get("kind") != "intro"]
    first_segment = segments[0] if segments else {}
    palette = YOUTUBE_PALETTES.get(str(first_segment.get("slot") or ""), YOUTUBE_PALETTES["daily"])
    accent = palette["accent"]
    accent_soft = palette["accent_soft"]
    headline = str(script.get("title") or first_segment.get("headline") or "Cronisphere Daily")

    destination = output_dir / "instagram_daily_story.jpg"
    canvas = Image.new("RGBA", CANVAS, (5, 10, 14, 255))
    texture = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    texture_draw = ImageDraw.Draw(texture)
    for index, y in enumerate(range(-240, CANVAS[1], 180)):
        color = accent_soft if index % 2 == 0 else (255, 255, 255, 22)
        texture_draw.rectangle((-120, y, 1240, y + 54), fill=color)
    texture = texture.rotate(-10, resample=Image.Resampling.BICUBIC, expand=False)
    canvas.alpha_composite(texture)

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((88, 118, 992, 1760), radius=34, outline=accent, width=3, fill=(6, 13, 18, 218))
    draw.text((126, 188), "CRONISPHERE DAILY", font=_font("Roboto-Bold.ttf", 54), fill=accent)
    draw.text((126, 266), "THE DAY IN CONTEXT", font=_font("Roboto-Bold.ttf", 36), fill=(226, 238, 242, 220))

    headline_font = _fit_font(draw, headline, "Roboto-Bold.ttf", 88, 48, 828, 440)
    wrapped_headline = _wrap(draw, headline, headline_font, 828)
    draw.multiline_text((126, 470), wrapped_headline, font=headline_font, fill=(255, 255, 255, 255), spacing=16)

    points = [
        _clean_story_line(str(segment.get("headline") or segment.get("label") or ""))
        for segment in segments[:3]
    ]
    points = [point for point in points if point]
    y = 1040
    point_font = _font("Roboto-Bold.ttf", 38)
    for point in points:
        draw.rounded_rectangle((126, y, 164, y + 38), radius=19, fill=accent)
        draw.multiline_text(
            (190, y - 8),
            _wrap(draw, point, point_font, 700),
            font=point_font,
            fill=(236, 244, 246, 245),
            spacing=10,
        )
        y += 178

    draw.rounded_rectangle((126, 1556, 954, 1670), radius=20, fill=accent)
    draw.text(
        (540, 1620),
        "GUARDA IL REEL NEL FEED",
        font=_font("Roboto-Bold.ttf", 42),
        fill=(4, 10, 14, 255),
        anchor="mm",
    )
    draw.text(
        (540, 1732),
        "@cronispherenews",
        font=_font("Roboto-Bold.ttf", 34),
        fill=(238, 246, 248, 230),
        anchor="mm",
    )
    canvas.convert("RGB").save(destination, format="JPEG", quality=94, optimize=True)
    return destination


def _clean_story_line(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return _shorten(text.rstrip(".!?"), 78)


def _render_vertical_frame(
    segment: dict[str, str],
    destination: Path,
    background_path: Path | None,
    segment_index: int,
    total_segments: int,
) -> None:
    visual_style = os.getenv("YOUTUBE_VISUAL_STYLE", "clean").strip().lower()
    if visual_style == "hipster":
        _render_hipster_vertical_frame(segment, destination, background_path, segment_index, total_segments)
        return
    if visual_style in {"clean", "parallel", "parallel_clean"}:
        _render_clean_vertical_frame(segment, destination, background_path, segment_index, total_segments)
        return

    palette = YOUTUBE_PALETTES.get(segment.get("slot", ""), YOUTUBE_PALETTES["daily"])
    accent = palette["accent"]
    accent_soft = palette["accent_soft"]
    text_color = (248, 246, 238, 255)
    muted_color = (225, 232, 230, 230)
    layout = segment.get("layout") or ("intro" if segment["kind"] == "intro" else "outro")

    if background_path and background_path.exists():
        with Image.open(background_path) as source:
            source = source.convert("RGB")
            full_background = _cover_resize(source, CANVAS)
            background = full_background.filter(ImageFilter.GaussianBlur(18))
            sharp_cover = _cover_resize(source, (920, 920))
    else:
        full_background = Image.new("RGB", CANVAS, (6, 18, 22))
        background = full_background
        sharp_cover = None

    canvas = background.convert("RGBA")
    canvas.alpha_composite(Image.new("RGBA", CANVAS, palette["wash"]))
    draw = ImageDraw.Draw(canvas, "RGBA")

    _draw_youtube_texture(draw, accent_soft, segment_index)

    if segment["kind"] == "intro":
        _render_intro_frame(draw, segment, accent, text_color, muted_color, max(0, total_segments - 2))
    elif segment["kind"] == "outro":
        _render_outro_frame(draw, segment, accent, text_color, muted_color)
    elif layout == "split":
        _render_split_story(canvas, draw, segment, sharp_cover, accent, text_color, muted_color)
    elif layout == "signal_tape":
        _render_signal_tape_story(canvas, draw, segment, sharp_cover, accent, text_color, muted_color)
    elif layout == "focus_card":
        _render_focus_card_story(canvas, draw, segment, sharp_cover, accent, text_color, muted_color)
    elif layout == "quote_wall":
        _render_quote_wall_story(canvas, draw, segment, sharp_cover, accent, text_color, muted_color)
    else:
        _render_poster_story(canvas, draw, segment, full_background, accent, text_color, muted_color)

    _draw_logo(canvas, draw, accent, segment)
    _draw_youtube_footer(draw, accent, total_segments, segment_index)
    canvas.convert("RGB").save(destination, "JPEG", quality=94, optimize=True)


def _render_clean_vertical_frame(
    segment: dict[str, str],
    destination: Path,
    background_path: Path | None,
    segment_index: int,
    total_segments: int,
) -> None:
    slot = segment.get("slot") or "daily"
    palette = YOUTUBE_PALETTES.get(slot, YOUTUBE_PALETTES["daily"])
    accent = palette["accent"][:3]
    paper = (255, 255, 255, 255)
    ink = (25, 28, 31, 255)
    muted = (92, 98, 105, 255)
    top_bar = (*_pastel_rgb(accent, 0.58), 255)

    canvas = Image.new("RGBA", CANVAS, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((0, 0, 44, 1920), fill=(*accent, 255))
    draw.rectangle((44, 0, 58, 1920), fill=ink)
    draw.rectangle((0, 0, 1080, 254), fill=top_bar)
    draw.rectangle((58, 254, 1080, 266), fill=ink)
    _draw_clean_video_header(draw, canvas, segment, segment_index, total_segments, ink, paper)

    cover_box = (140, 300, 940, 1300) if segment["kind"] == "story" else (140, 320, 940, 930)
    cover = _load_video_cover(background_path, cover_box) if segment["kind"] == "story" else None
    if cover is not None:
        canvas.alpha_composite(cover, (cover_box[0], cover_box[1]))
    else:
        draw.rectangle(cover_box, fill=(43, 47, 52, 255))
        for x in range(cover_box[0] + 42, cover_box[2], 126):
            draw.rectangle((x, cover_box[1] + 88, x + 54, cover_box[3] - 88), fill=(75, 80, 87, 210))
    draw.rectangle(cover_box, outline=ink, width=6)
    draw.rectangle((cover_box[0], cover_box[3] - 18, cover_box[2], cover_box[3]), fill=(*accent, 255))

    has_story_cover = segment["kind"] == "story" and cover is not None
    if segment["kind"] == "intro":
        headline = segment.get("headline") or "Cronisphere Daily"
        subtitle = f"{max(0, total_segments - 2)} posts, one editorial line."
    elif segment["kind"] == "outro":
        headline = segment.get("headline") or "The day's frame"
        subtitle = "Read the posts, compare the sources, come back tomorrow."
    else:
        headline = segment.get("headline") or "Signal of the day"
        subtitle = segment.get("subtitle") or _video_subtitle(segment.get("summary", ""))

    headline = _shorten(headline, 86).upper()
    subtitle = _video_subtitle(subtitle)
    title_bottom = 1300
    if not has_story_cover:
        title_font = _fit_font(draw, headline, "Roboto-Bold.ttf", 72, 42, 900, 270)
        title_wrapped = _wrap(draw, headline, title_font, 900)
        title_bottom = _draw_youtube_highlighted_lines(
            draw,
            title_wrapped,
            title_font,
            74,
            1010,
            930,
            paper,
            ink,
            spacing=10,
            pad_x=22,
            pad_y=8,
        )

    if subtitle:
        subtitle_font = _fit_font(draw, subtitle, "Roboto-Bold.ttf", 48, 31, 820, 176)
        subtitle_wrapped = _wrap(draw, subtitle, subtitle_font, 830)
        subtitle_y = 1362 if has_story_cover else min(title_bottom + 58, 1482)
        draw.rectangle((118, subtitle_y - 18, 136, subtitle_y + 172), fill=(*accent, 255))
        draw.multiline_text((168, subtitle_y), subtitle_wrapped, font=subtitle_font, fill=ink, spacing=13)

    progress_width = int(824 * ((segment_index + 1) / max(1, total_segments)))
    progress_y = 1652
    draw.rectangle((128, progress_y, 952, progress_y + 9), fill=(25, 28, 31, 44))
    draw.rectangle((128, progress_y, 128 + progress_width, progress_y + 9), fill=(*accent, 255))
    draw.text((74, 1740), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 32), fill=ink)
    draw.text((1006, 1740), "DAILY RECAP", font=_font("Roboto-Bold.ttf", 28), fill=muted, anchor="ra")
    draw.rectangle((0, 1818, 1080, 1920), fill=ink)
    draw.rectangle((66, 1818, 258, 1920), fill=(*accent, 255))
    draw.text((104, 1853), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 22), fill=ink)
    draw.text((1006, 1853), "FINANCE / AI / POWER", font=_font("Roboto-Bold.ttf", 23), fill=(255, 255, 255, 220), anchor="ra")

    canvas.convert("RGB").save(destination, "JPEG", quality=94, optimize=True)


def _draw_clean_video_header(
    draw: ImageDraw.ImageDraw,
    canvas: Image.Image,
    segment: dict[str, str],
    segment_index: int,
    total_segments: int,
    ink: tuple[int, int, int, int],
    paper: tuple[int, int, int, int],
) -> None:
    label = segment.get("label") or "CRONISPHERE DAILY"
    label_font = _font("Roboto-Bold.ttf", 26)
    box_w = min(760, int(draw.textlength(label, font=label_font)) + 132)
    draw.rectangle((74, 58, 74 + box_w, 138), fill=ink)
    _paste_clean_video_logo(canvas, (96, 77), (42, 42), invert=True)
    draw.text((154, 78), label, font=label_font, fill=paper)
    draw.rectangle((936, 58, 1022, 138), fill=ink)
    draw.text((979, 81), f"{segment_index + 1:02d}", font=_font("Roboto-Bold.ttf", 29), fill=paper, anchor="ma")
    draw.rectangle((74, 174, 1022, 180), fill=ink)
    draw.rectangle((74, 196, 288, 204), fill=ink)


def _paste_clean_video_logo(
    canvas: Image.Image,
    xy: tuple[int, int],
    size: tuple[int, int],
    invert: bool,
) -> None:
    logo_path = ASSETS_DIR / "logo.png"
    if not logo_path.exists():
        return
    try:
        with Image.open(logo_path) as logo_source:
            logo = logo_source.convert("RGBA")
            logo.thumbnail(size, Image.Resampling.LANCZOS)
            if invert:
                r, g, b, alpha = logo.split()
                rgb = Image.merge("RGB", (r, g, b)).point(lambda value: 255 - value)
                logo = Image.merge("RGBA", (*rgb.split(), alpha))
            canvas.paste(logo, xy, logo)
    except Exception:
        return


def _load_video_cover(background_path: Path | None, box: tuple[int, int, int, int]) -> Image.Image | None:
    if not background_path or not background_path.exists():
        return None
    try:
        with Image.open(background_path) as source:
            width = box[2] - box[0]
            height = box[3] - box[1]
            cover = _cover_resize(source.convert("RGB"), (width, height)).convert("RGBA")
            cover = cover.filter(ImageFilter.UnsharpMask(radius=1.4, percent=125, threshold=3))
            cover.alpha_composite(Image.new("RGBA", cover.size, (25, 28, 31, 54)))
            return cover
    except Exception:
        return None


def _pastel_rgb(color: tuple[int, int, int], strength: float) -> tuple[int, int, int]:
    return tuple(int(255 * (1 - strength) + channel * strength) for channel in color)


def _render_hipster_vertical_frame(
    segment: dict[str, str],
    destination: Path,
    background_path: Path | None,
    segment_index: int,
    total_segments: int,
) -> None:
    paper = (236, 230, 210, 255)
    black = (8, 8, 8, 255)
    acid = (231, 255, 68, 255)
    red = (248, 64, 53, 255)
    canvas = Image.new("RGBA", CANVAS, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((0, 0, 1080, 210), fill=black)
    draw.rectangle((0, 210, 1080, 282), fill=acid)
    for x in range(-110, 1160, 86):
        draw.polygon([(x, 210), (x + 42, 210), (x + 82, 282), (x + 40, 282)], fill=black)
    _draw_logo(canvas, draw, acid, {"label": ""})
    draw.text((190, 88), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 42), fill=(255, 255, 255, 255))
    label = segment.get("label") or "DAILY"
    draw.text((88, 338), label, font=_font("Roboto-Bold.ttf", 32), fill=black)
    draw.text((992, 338), f"{segment_index + 1}.0{total_segments}", font=_font("Roboto-Bold.ttf", 28), fill=black, anchor="ra")

    cover: Image.Image | None = None
    if background_path and background_path.exists():
        try:
            with Image.open(background_path) as source:
                cover = _cover_resize(source.convert("RGB"), (892, 560)).convert("RGBA")
        except Exception:
            cover = None
    if cover is not None:
        gray = cover.convert("L").convert("RGBA")
        gray.alpha_composite(Image.new("RGBA", gray.size, (20, 28, 30, 78)))
        canvas.alpha_composite(gray.rotate(-2, expand=True), (94, 415))
    else:
        draw.rectangle((94, 430, 986, 990), fill=(28, 34, 34, 255))
        for radius in range(28, 330, 24):
            draw.ellipse((540 - radius, 710 - radius, 540 + radius, 710 + radius), outline=(245, 240, 222, 110), width=5)

    if segment["kind"] == "intro":
        headline = segment.get("headline") or "Today's briefing"
        summary = f"{max(0, total_segments - 2)} stories, one editorial line"
    elif segment["kind"] == "outro":
        headline = segment.get("headline") or "Save the briefing"
        summary = "Read the posts, compare the sources, come back tomorrow"
    else:
        headline = segment.get("headline") or segment.get("topic") or "Signal of the day"
        summary = segment.get("summary") or ""

    headline_font = _fit_font(draw, headline.upper(), "PlayfairDisplay.ttf", 86, 42, 860, 360)
    headline_wrapped = _wrap(draw, headline.upper(), headline_font, 860)
    title_fill = acid if segment_index % 3 == 0 else ((255, 255, 255, 255) if segment_index % 3 == 1 else red)
    title_bottom = _draw_youtube_highlighted_lines(
        draw,
        headline_wrapped,
        headline_font,
        86,
        1070,
        908,
        title_fill,
        black,
        spacing=8,
        pad_x=22,
        pad_y=8,
    )

    if summary:
        summary_font = _fit_font(draw, summary, "Roboto-Bold.ttf", 44, 26, 850, 260)
        summary_wrapped = _wrap(draw, summary, summary_font, 850)
        _draw_youtube_highlighted_lines(
            draw,
            summary_wrapped,
            summary_font,
            86,
            min(title_bottom + 54, 1450),
            908,
            paper,
            black,
            spacing=10,
            pad_x=20,
            pad_y=7,
        )

    progress_width = int(824 * ((segment_index + 1) / max(1, total_segments)))
    draw.rectangle((128, 1640, 952, 1648), fill=(8, 8, 8, 50))
    draw.rectangle((128, 1640, 128 + progress_width, 1648), fill=red if segment_index % 2 else acid)
    draw.text((128, 1700), "@cronispherenews", font=_font("Roboto-Bold.ttf", 32), fill=black)
    draw.text((952, 1700), "READ, DOUBT, SAVE", font=_font("Roboto-Bold.ttf", 28), fill=black, anchor="ra")
    draw.text((128, 1794), "FINANCE / AI / POWER", font=_font("Roboto-Bold.ttf", 34), fill=(8, 8, 8, 230))
    canvas.convert("RGB").save(destination, "JPEG", quality=94, optimize=True)


def _draw_youtube_highlighted_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    x: int,
    y: int,
    max_width: int,
    text_fill: tuple[int, int, int, int],
    highlight_fill: tuple[int, int, int, int],
    spacing: int = 6,
    pad_x: int = 16,
    pad_y: int = 6,
) -> int:
    cursor = y
    for line in text.splitlines() or [text]:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = min(max_width, bbox[2] - bbox[0] + (pad_x * 2))
        line_height = bbox[3] - bbox[1]
        draw.rectangle((x, cursor - pad_y, x + line_width, cursor + line_height + pad_y), fill=highlight_fill)
        draw.text((x + pad_x, cursor - bbox[1]), line, font=font, fill=text_fill)
        cursor += line_height + (pad_y * 2) + spacing
    return cursor


def _draw_logo(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    accent: tuple[int, int, int, int],
    segment: dict[str, str],
) -> None:
    logo_path = ASSETS_DIR / "logo.png"
    if logo_path.exists():
        with Image.open(logo_path) as logo_source:
            logo = logo_source.convert("RGBA")
            logo.thumbnail((82, 82), Image.Resampling.LANCZOS)
            canvas.paste(logo, (88, 88), logo)

    draw.text(
        (992, 118),
        segment["label"],
        font=_font("Roboto-Bold.ttf", 25),
        fill=accent,
        anchor="ra",
    )


def _draw_youtube_texture(
    draw: ImageDraw.ImageDraw,
    accent_soft: tuple[int, int, int, int],
    segment_index: int,
) -> None:
    spacing = 150 if segment_index % 2 else 120
    for x in range(-80, CANVAS[0] + 80, spacing):
        draw.line((x, 0, x + 420, CANVAS[1]), fill=accent_soft, width=1)
    if segment_index % 3 == 0:
        for y in range(220, CANVAS[1], 210):
            draw.line((0, y, CANVAS[0], y), fill=accent_soft, width=1)
    draw.rectangle((48, 48, 1032, 1872), outline=accent_soft, width=2)


def _render_intro_frame(
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
    story_count: int,
) -> None:
    draw.rectangle((76, 1195, 1004, 1568), fill=(0, 0, 0, 112), outline=accent, width=3)
    draw.rectangle((76, 1195, 180, 1568), fill=accent)
    draw.text((128, 390), "TODAY'S SIGNAL", font=_font("Roboto-Bold.ttf", 36), fill=accent)
    draw.multiline_text(
        (128, 475),
        f"{story_count} stories\nin under\none minute",
        font=_font("PlayfairDisplay.ttf", 104),
        fill=text_color,
        spacing=20,
    )
    draw.text((226, 1272), "CRONISPHERE DAILY", font=_font("Roboto-Bold.ttf", 44), fill=text_color)
    draw.multiline_text(
        (226, 1344),
        _wrap(draw, segment["headline"], _font("Roboto-Bold.ttf", 38), 700),
        font=_font("Roboto-Bold.ttf", 38),
        fill=muted_color,
        spacing=16,
    )


def _render_outro_frame(
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    draw.rectangle((96, 360, 984, 1480), fill=(0, 0, 0, 114), outline=accent, width=3)
    draw.text((150, 430), "SAVE THIS BRIEFING", font=_font("Roboto-Bold.ttf", 34), fill=accent)
    headline_font = _fit_font(draw, segment["headline"], "PlayfairDisplay.ttf", 86, 48, 760, 650)
    draw.multiline_text(
        (150, 560),
        _wrap(draw, segment["headline"], headline_font, 760),
        font=headline_font,
        fill=text_color,
        spacing=18,
    )
    draw.text((150, 1325), "Follow @cronispherenews", font=_font("Roboto-Bold.ttf", 42), fill=muted_color)


def _render_poster_story(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    full_background: Image.Image,
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    hero = full_background.convert("RGBA")
    hero.alpha_composite(Image.new("RGBA", CANVAS, (0, 0, 0, 82)))
    canvas.alpha_composite(hero)
    draw.rectangle((92, 1040, 988, 1625), fill=(0, 0, 0, 130), outline=accent, width=3)
    _draw_headline_summary(draw, segment, (134, 1105), 810, 390, 78, 44, text_color, muted_color)


def _render_split_story(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    sharp_cover: Image.Image | None,
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    _paste_cover(canvas, sharp_cover, (82, 250, 998, 980), radius=0)
    draw.rectangle((82, 1015, 998, 1595), fill=(0, 0, 0, 124), outline=accent, width=3)
    draw.rectangle((82, 1015, 998, 1082), fill=accent)
    draw.text((126, 1032), "WHY IT MATTERS", font=_font("Roboto-Bold.ttf", 31), fill=(5, 14, 18, 255))
    _draw_headline_summary(draw, segment, (126, 1128), 830, 390, 68, 40, text_color, muted_color)


def _render_signal_tape_story(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    sharp_cover: Image.Image | None,
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    _paste_cover(canvas, sharp_cover, (130, 290, 950, 1045), radius=0)
    for y in (230, 1045):
        draw.rectangle((0, y, 1080, y + 88), fill=accent)
        draw.text((82, y + 24), "BREAKING SIGNAL / CRONISPHERE / DAILY", font=_font("Roboto-Bold.ttf", 30), fill=(8, 14, 18, 255))
    _draw_headline_summary(draw, segment, (112, 1175), 856, 390, 70, 40, text_color, muted_color)


def _render_focus_card_story(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    sharp_cover: Image.Image | None,
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    _paste_cover(canvas, sharp_cover, (395, 245, 1010, 860), radius=0)
    draw.rectangle((82, 530, 790, 1510), fill=(0, 0, 0, 142), outline=accent, width=3)
    draw.text((128, 605), "THE TAKE", font=_font("Roboto-Bold.ttf", 34), fill=accent)
    _draw_headline_summary(draw, segment, (128, 710), 590, 600, 70, 38, text_color, muted_color)


def _render_quote_wall_story(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    sharp_cover: Image.Image | None,
    accent: tuple[int, int, int, int],
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    _paste_cover(canvas, sharp_cover, (84, 220, 996, 790), radius=0)
    draw.text((104, 900), '"', font=_font("PlayfairDisplay.ttf", 178), fill=accent)
    _draw_headline_summary(draw, segment, (164, 960), 800, 520, 76, 40, text_color, muted_color)


def _draw_headline_summary(
    draw: ImageDraw.ImageDraw,
    segment: dict[str, str],
    origin: tuple[int, int],
    max_width: int,
    max_height: int,
    headline_size: int,
    summary_size: int,
    text_color: tuple[int, int, int, int],
    muted_color: tuple[int, int, int, int],
) -> None:
    x, y = origin
    summary = segment.get("summary", "")
    headline_max_height = max_height if not summary else max(150, int(max_height * 0.66))
    headline_font = _fit_font(
        draw,
        segment["headline"],
        "PlayfairDisplay.ttf",
        headline_size,
        38,
        max_width,
        headline_max_height,
    )
    headline = _wrap(draw, segment["headline"], headline_font, max_width)
    draw.multiline_text(
        (x, y),
        headline,
        font=headline_font,
        fill=text_color,
        spacing=18,
    )
    headline_box = draw.multiline_textbbox(
        (x, y),
        headline,
        font=headline_font,
        spacing=18,
    )

    if summary:
        summary_y = headline_box[3] + 56
        summary_available = max(70, y + max_height - summary_y)
        summary_font = _fit_font(
            draw,
            summary,
            "Roboto-Bold.ttf",
            summary_size,
            24,
            max_width,
            summary_available,
        )
        summary_text = _wrap(draw, summary, summary_font, max_width)
        draw.multiline_text(
            (x, summary_y),
            summary_text,
            font=summary_font,
            fill=muted_color,
            spacing=18,
        )


def _paste_cover(
    canvas: Image.Image,
    cover: Image.Image | None,
    box: tuple[int, int, int, int],
    radius: int = 0,
) -> None:
    if cover is None:
        return
    width = box[2] - box[0]
    height = box[3] - box[1]
    image = _cover_resize(cover.convert("RGB"), (width, height)).convert("RGBA")
    mask = Image.new("L", (width, height), 255)
    if radius:
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle((0, 0, width, height), radius=radius, fill=255)
    shadow = Image.new("RGBA", (width + 36, height + 36), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rectangle((18, 18, width + 18, height + 18), fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    canvas.alpha_composite(shadow, (box[0] - 18, box[1] - 18))
    canvas.paste(image, (box[0], box[1]), mask)


def _draw_youtube_footer(
    draw: ImageDraw.ImageDraw,
    accent: tuple[int, int, int, int],
    total_segments: int,
    segment_index: int,
) -> None:
    progress_width = int(824 * ((segment_index + 1) / max(1, total_segments)))
    draw.rectangle((128, 1630, 952, 1638), fill=(248, 246, 238, 42))
    draw.rectangle((128, 1630, 128 + progress_width, 1638), fill=accent)
    draw.text(
        (128, 1690),
        "@cronispherenews",
        font=_font("Roboto-Bold.ttf", 30),
        fill=accent,
    )
    draw.text(
        (952, 1690),
        "FINANCE / AI / POWER",
        font=_font("Roboto-Bold.ttf", 25),
        fill=(238, 240, 236, 210),
        anchor="ra",
    )
    draw.text(
        (128, 1780),
        "CRONISPHERE",
        font=_font("Roboto-Bold.ttf", 38),
        fill=(248, 246, 238, 255),
    )


def _create_narration(text: str, destination: Path) -> None:
    voice_style = _youtube_voice_style()
    default_voice = "en-US-AriaNeural"
    default_rate = "-2%" if voice_style in {"market_briefing", "italian_market_radio"} else "+4%"
    default_pitch = "-1Hz" if voice_style in {"market_briefing", "italian_market_radio"} else "-2Hz"
    configured_voice = os.getenv("YOUTUBE_TTS_VOICE", "").strip()
    voice = default_voice if not configured_voice or configured_voice.startswith("it-IT-") else configured_voice
    tts_rate = os.getenv("YOUTUBE_TTS_RATE", default_rate)
    tts_pitch = os.getenv("YOUTUBE_TTS_PITCH", default_pitch)
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required for narration")

    # Never mistake a previous attempt's audio for this script's speech.
    destination.unlink(missing_ok=True)
    try:
        use_macos_say = os.getenv("YOUTUBE_USE_MACOS_SAY", "1").strip().lower() not in {"0", "false", "no"}
        if use_macos_say and platform.system() == "Darwin" and shutil.which("say"):
            aiff_path = destination.with_suffix(".aiff")
            subprocess.run(
                [
                    "say",
                    "-v",
                    os.getenv("YOUTUBE_MACOS_VOICE", "Samantha"),
                    "-r",
                    os.getenv("YOUTUBE_MACOS_RATE", "185"),
                    "-o",
                    str(aiff_path),
                    text,
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [ffmpeg, "-y", "-i", str(aiff_path), "-codec:a", "libmp3lame", str(destination)],
                check=True,
                capture_output=True,
            )
            aiff_path.unlink(missing_ok=True)
            if _audio_is_valid(destination, ffprobe):
                _polish_narration(destination, ffmpeg, ffprobe)
                return

        import edge_tts

        raw_destination = destination.with_name(f"{destination.stem}_raw{destination.suffix}")
        raw_destination.unlink(missing_ok=True)
        asyncio.run(edge_tts.Communicate(text, voice, rate=tts_rate, pitch=tts_pitch).save(str(raw_destination)))
        if _audio_is_valid(raw_destination, ffprobe):
            raw_destination.replace(destination)
            _polish_narration(destination, ffmpeg, ffprobe)
            raw_destination.unlink(missing_ok=True)
        else:
            raw_destination.unlink(missing_ok=True)
        if _audio_is_valid(destination, ffprobe):
            return
    except Exception as exc:
        _log_youtube(f"YOUTUBE_TTS_FAILED error={_safe_request_error(exc)}")
        destination.unlink(missing_ok=True)
        raise RuntimeError("Speech generation failed; refusing to publish silent narration") from exc

    destination.unlink(missing_ok=True)
    raise RuntimeError("Speech generation returned invalid audio; refusing to publish")


def _polish_narration(path: Path, ffmpeg: str, ffprobe: str) -> None:
    if os.getenv("YOUTUBE_AUDIO_POLISH", "1").strip().lower() in {"0", "false", "no"}:
        return

    polished = path.with_name(f"{path.stem}_polished{path.suffix}")
    audio_filter = ",".join(
        [
            "aformat=channel_layouts=stereo",
            "highpass=f=75",
            "lowpass=f=12500",
            "equalizer=f=220:t=q:w=1:g=-1.5",
            "equalizer=f=3200:t=q:w=1.2:g=2.2",
            "acompressor=threshold=-18dB:ratio=2.2:attack=8:release=140",
            "loudnorm=I=-16:TP=-1.5:LRA=11",
            "apad=pad_dur=0.18",
        ]
    )
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(path),
                "-af",
                audio_filter,
                "-codec:a",
                "libmp3lame",
                "-q:a",
                "3",
                str(polished),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        if _audio_is_valid(polished, ffprobe):
            polished.replace(path)
        else:
            polished.unlink(missing_ok=True)
    except Exception:
        polished.unlink(missing_ok=True)


def _audio_is_valid(path: Path, ffprobe: str) -> bool:
    if not path.exists() or path.stat().st_size < 1024:
        return False
    try:
        return _media_duration(path, ffprobe) > 0.25
    except (OSError, subprocess.CalledProcessError):
        return False


def _render_segment(
    frame_path: Path,
    audio_path: Path,
    destination: Path,
    duration: float,
    ffmpeg: str,
) -> None:
    frame_rate = os.getenv("YOUTUBE_FRAME_RATE", "24")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            str(frame_path),
            "-i",
            str(audio_path),
            "-vf",
            f"scale=1080:1920:flags=lanczos,fps={frame_rate},format=yuv420p",
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            os.getenv("YOUTUBE_FFMPEG_PRESET", "ultrafast"),
            "-crf",
            os.getenv("YOUTUBE_FFMPEG_CRF", "23"),
            "-threads",
            os.getenv("YOUTUBE_FFMPEG_THREADS", "1"),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-shortest",
            str(destination),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _media_duration(path: Path, ffprobe: str) -> float:
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 4.0


def _youtube_voice_style() -> str:
    return os.getenv("YOUTUBE_VOICE_STYLE", "market_briefing").strip().lower()


def _intro_narration(date_label: str, story_count: int, voice_style: str) -> str:
    if voice_style in {"market_briefing", "italian_market_radio"}:
        return _variant(
            [
                (
                    f"{_spoken_brand()}, briefing for {date_label}. "
                    f"We line up {story_count} posts published today. "
                    "One by one: what happened, why it matters, and what could change next."
                ),
                (
                    f"{_spoken_brand()}, recap for {date_label}. "
                    f"Today we revisit {story_count} posts already out in the feed. "
                    "Start with the facts, then follow what they can change."
                ),
                (
                    f"{_spoken_brand()}, daily brief for {date_label}. "
                    f"This video runs through {story_count} posts from the day. "
                    "A few minutes, only the operational point."
                ),
            ],
            date_label,
        )
    return _variant(
        [
            (
                f"{_spoken_brand()} Daily for {date_label}. "
                f"A quick recap of {story_count} posts from the day. "
                "The question is simple: what happened, and what changes now?"
            ),
            (
                f"{_spoken_brand()} Daily, {date_label}. "
                f"We take {story_count} stories already published in the feed and put them in order."
            ),
        ],
        date_label,
    )


def _outro_narration(voice_style: str, story_count: int = 0) -> str:
    count = max(0, int(story_count))
    recap = f"all {count} posts from today" if count else "all of today's posts"
    if voice_style in {"market_briefing", "italian_market_radio"}:
        return _variant(
            [
                (
                    f"That was the full recap: {recap}. "
                    "The feed has the sources and the deeper context."
                ),
                (
                    f"We covered {recap}, from the facts to what changes next. "
                    "The full posts and sources are in the feed."
                ),
                (
                    f"Today's loop is complete: {recap}. "
                    "Save the video, then check the feed for the detail behind each story."
                ),
            ],
            datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))).date().isoformat(),
        )
    return _variant(
        [
            f"That was the full recap of {recap}. The feed has the context and sources for every post.",
            f"We covered {recap}. The full context and sources are in the feed.",
        ],
        datetime.now(ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "America/Toronto"))).date().isoformat(),
    )


def _story_narration(
    index: int,
    total: int,
    slot: str,
    headline: str,
    summary: str,
    voice_style: str = "",
) -> str:
    if voice_style in {"market_briefing", "italian_market_radio"}:
        return _market_radio_story_narration(index, total, slot, headline, summary)

    prefix = _natural_story_prefix(index, total, slot, headline)

    summary = summary.strip()
    if summary:
        bridge = _variant(
            ["In brief", "The practical point", "The thing to understand", "Here is what matters"],
            f"{slot}:{index}:{headline}",
        )
        return f"{prefix}: {headline}. {bridge}: {summary}."
    return f"{prefix}: {headline}."


def _market_radio_story_narration(index: int, total: int, slot: str, headline: str, summary: str) -> str:
    headline = _spoken_text(headline)
    summary = _spoken_text(summary)
    opening = _natural_story_prefix(index, total, slot, headline) + "."

    bridge = _variant(
        [
            "The concrete shift is what matters.",
            "The useful part is what happens next.",
            "The question is what changes now.",
            "The practical consequences are the point.",
        ],
        f"bridge:{slot}:{index}:{headline}",
    )
    if index == 1:
        bridge = _variant(
            ["It is the cleanest way to open the recap.", "We start here because it shapes the rest."],
            headline,
        )
    elif index == total:
        bridge = _variant(
            ["We keep it for last because it completes the frame.", "We close here because it makes the theme practical."],
            headline,
        )

    if summary:
        closing = _variant(
            [
                "Watch timing, reactions, and the next moves.",
                "The thing to follow now is who moves first.",
                "Watch whether this stays isolated or becomes a direction.",
            ],
            f"close:{slot}:{index}:{headline}",
        )
        return f"{opening} {headline}. {bridge} {summary}. {closing}"
    return f"{opening} {headline}. {bridge}"


def _natural_story_prefix(index: int, total: int, slot: str, seed: str) -> str:
    if index == 1:
        options = {
            "market_open": ["We start with markets", "We open with markets"],
            "ai_lunch": ["We open with artificial intelligence", "We start with AI"],
            "tech_signal": ["We open with technology", "We start on the tech front"],
        }.get(slot, ["We start here", "We open with this"])
    elif index == total:
        options = {
            "night_dossier": ["We close with the night dossier", "Final pass: the night dossier"],
            "power_close": ["We close on capital and power", "Final pass from the capital side"],
        }.get(slot, ["We close with this", "Last point in the recap"])
    else:
        options = {
            "ai_lunch": ["Now AI enters the frame", "Here the story turns to AI"],
            "tech_signal": ["Then comes the tech front", "On the technology side"],
            "power_close": ["Then we look at capital and power", "From here we move to capital"],
            "night_dossier": ["In the night dossier", "Later, in the dossier"],
            "market_open": ["Back to markets", "On the market side"],
        }.get(slot, ["Next post", "Another point"])
    return _variant(options, f"{slot}:{index}:{total}:{seed}")


def _variant(options: list[str], seed: str) -> str:
    if not options:
        return ""
    index = sum(ord(char) for char in str(seed)) % len(options)
    return options[index]


def _spoken_brand() -> str:
    return os.getenv("YOUTUBE_SPOKEN_BRAND", "Cronisphere").strip() or "Cronisphere"


def _spoken_text(text: str) -> str:
    text = re.sub(r"\s+#\w+", "", text)
    text = text.replace("…", "")
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text


def _clean_topic(topic: str, limit: int = 110) -> str:
    topic = re.sub(
        r"^(?:finanza|ai|tech|intelligenza artificiale),?\s*notizia del giorno:\s*",
        "",
        topic,
        flags=re.IGNORECASE,
    )
    topic = re.sub(
        r"^(?:finance|ai|tech|artificial intelligence),?\s*(?:story of the day|daily story):\s*",
        "",
        topic,
        flags=re.IGNORECASE,
    )
    topic = re.sub(r"\s+-\s+[^-]{2,40}$", "", topic).strip()
    return _shorten(topic, limit)


def _summary_sentence(text: str, limit: int = 190) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+#\w+", "", text)
    return _shorten(text, limit).rstrip(".")


def _video_subtitle(text: str, limit: int = 92) -> str:
    text = re.sub(r"\s+#\w+", "", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        return ""
    first_sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip(" .")
    subtitle = _shorten(first_sentence or text, limit).rstrip(" .,:;")
    if subtitle and not re.search(r"[…!?]$", subtitle):
        subtitle += "."
    return subtitle


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    shortened = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{shortened}…"


def _slot_label(slot: str) -> str:
    return {
        "market_open": "MARKET OPEN",
        "ai_lunch": "AI LUNCH",
        "tech_signal": "TECH SIGNAL",
        "power_close": "CAPITAL & POWER",
        "night_dossier": "NIGHT DOSSIER",
        "daily": "DAILY RECAP",
    }.get(slot, "DAILY RECAP")


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    filename: str,
    start_size: int,
    min_size: int,
    max_width: int,
    max_height: int,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for size in range(start_size, min_size - 1, -2):
        font = _font(filename, size)
        wrapped = _wrap(draw, text, font, max_width)
        box = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=18)
        if box[2] - box[0] <= max_width and box[3] - box[1] <= max_height:
            return font
    return _font(filename, min_size)


def _font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(ASSETS_DIR / filename), size)
    except Exception:
        return ImageFont.load_default()


def _wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


def _cover_resize(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    ratio = max(size[0] / image.width, size[1] / image.height)
    resized = image.resize(
        (int(image.width * ratio), int(image.height * ratio)),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - size[0]) // 2
    top = (resized.height - size[1]) // 2
    return resized.crop((left, top, left + size[0], top + size[1]))


def _is_valid_image(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except Exception:
        return False


def _parse_datetime(value: str) -> datetime | None:
    try:
        normalized = value.replace("Z", "+00:00")
        normalized = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", normalized)
        parsed = datetime.fromisoformat(normalized)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=ZoneInfo("UTC"))
    except ValueError:
        return None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    temp_path = path.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temp_path.replace(path)


def _log_youtube(message: str) -> None:
    try:
        with open("cronisphere.log", "a", encoding="utf-8") as handle:
            handle.write(f"[{utc_now_iso()}] {message}\n")
    except OSError:
        pass


def _safe_request_error(exc: object) -> str:
    text = str(exc)
    text = re.sub(r"(access_token=)[^&\s)]+", r"\1<redacted>", text)
    return text


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Render and optionally upload the daily Cronisphere Short.")
    parser.add_argument("--date", help="Local editorial date in YYYY-MM-DD format.")
    parser.add_argument("--no-upload", action="store_true", help="Render without uploading to YouTube.")
    parser.add_argument("--force", action="store_true", help="Render/upload even if a video id already exists for the date.")
    args = parser.parse_args()
    print(
        json.dumps(
            run_daily_youtube(date_value=args.date, upload=not args.no_upload, force=args.force),
            ensure_ascii=False,
            indent=2,
        )
    )
