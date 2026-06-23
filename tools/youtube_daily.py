from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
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
}


@dataclass
class DailyStory:
    slot: str
    topic: str
    caption: str
    slides: list[Path]
    published_at: str


def run_daily_youtube(date_value: str | None = None, upload: bool = True) -> dict[str, Any]:
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "Europe/Rome"))
    target_date = (
        datetime.strptime(date_value, "%Y-%m-%d").date()
        if date_value
        else datetime.now(timezone).date()
    )
    output_dir = OUTPUT_ROOT / "youtube" / target_date.isoformat()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "run.json"
    existing = _read_json(manifest_path)

    if existing.get("youtube_video_id"):
        return {
            "ok": True,
            "skipped": True,
            "skip_reason": "already_uploaded",
            **existing,
        }

    stories = collect_daily_stories(target_date.isoformat())
    if not stories:
        return {
            "ok": False,
            "error": f"No published Instagram stories found for {target_date.isoformat()}",
            "date": target_date.isoformat(),
        }

    script = build_daily_script(stories, target_date.isoformat())
    script_path = output_dir / "script.json"
    script_path.write_text(
        json.dumps(script, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    video_path = render_daily_short(stories, script, output_dir)
    result: dict[str, Any] = {
        "ok": True,
        "date": target_date.isoformat(),
        "story_count": len(stories),
        "video_path": str(video_path),
        "script_path": str(script_path),
        "rendered_at": utc_now_iso(),
        "upload_requested": upload,
    }

    if upload and youtube_credentials_configured():
        upload_result = upload_youtube_video(video_path, script)
        result.update(upload_result)
    elif upload:
        result.update(
            {
                "ok": False,
                "uploaded": False,
                "upload_skipped": "missing_youtube_oauth_credentials",
                "error": "YouTube OAuth credentials are missing on Render",
            }
        )

    _write_json(manifest_path, result)
    return result


def collect_daily_stories(date_value: str) -> list[DailyStory]:
    target_date = datetime.strptime(date_value, "%Y-%m-%d").date()
    timezone = ZoneInfo(os.getenv("SCHEDULED_POST_TIMEZONE", "Europe/Rome"))
    stories: list[DailyStory] = []

    if not OUTPUT_ROOT.exists():
        return stories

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
            caption = caption_path.read_text(encoding="utf-8").split("\n\n", 1)[0]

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
            )
        )

    stories.sort(key=lambda item: (SLOT_ORDER.get(item.slot, 99), item.published_at))
    max_stories = int(os.getenv("YOUTUBE_DAILY_MAX_STORIES", "4"))
    if stories:
        return stories[:max_stories]
    return _collect_instagram_stories(target_date, timezone, max_stories)


def _collect_instagram_stories(
    target_date,
    timezone: ZoneInfo,
    max_stories: int,
) -> list[DailyStory]:
    """Recover the editorial day from Instagram when Render's disk was recycled."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not user_id:
        return []

    response = requests.get(
        f"https://graph.facebook.com/{version}/{user_id}/media",
        params={
            "fields": "id,caption,timestamp,media_type,media_url,children{media_type,media_url}",
            "limit": 30,
            "access_token": token,
        },
        timeout=(5, 30),
    )
    response.raise_for_status()
    media_items = response.json().get("data", [])
    recovery_dir = OUTPUT_ROOT / "youtube" / target_date.isoformat() / "instagram"
    recovery_dir.mkdir(parents=True, exist_ok=True)
    recovered: list[DailyStory] = []

    for item in media_items:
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

        headline = caption.splitlines()[0].strip()
        recovered.append(
            DailyStory(
                slot="instagram_feed",
                topic=headline or "Cronisphere Daily",
                caption=caption,
                slides=[image_path],
                published_at=published_at,
            )
        )

    recovered.sort(key=lambda item: item.published_at)
    return recovered[:max_stories]


def _instagram_cover_url(item: dict[str, Any]) -> str:
    children = (item.get("children") or {}).get("data") or []
    for child in children:
        if child.get("media_type") == "IMAGE" and child.get("media_url"):
            return str(child["media_url"])
    return str(item.get("media_url") or "")


def build_daily_script(stories: list[DailyStory], date_value: str) -> dict[str, Any]:
    date_label = datetime.strptime(date_value, "%Y-%m-%d").strftime("%d/%m/%Y")
    segments: list[dict[str, str]] = [
        {
            "kind": "intro",
            "label": "CRONISPHERE DAILY",
            "headline": f"Le notizie che contano, {date_label}",
            "narration": (
                "Cronisphere Daily. Finanza, intelligenza artificiale e potere: "
                "ecco cosa ha cambiato davvero la giornata."
            ),
        }
    ]

    for index, story in enumerate(stories, 1):
        headline = _clean_topic(story.topic)
        summary = _summary_sentence(story.caption or headline)
        segments.append(
            {
                "kind": "story",
                "label": f"{index:02d} / {len(stories):02d} · {_slot_label(story.slot)}",
                "headline": headline,
                "summary": summary,
                "narration": f"Notizia {index}. {headline}. {summary}",
            }
        )

    segments.append(
        {
            "kind": "outro",
            "label": "THE SIGNAL",
            "headline": "Il vantaggio non è sapere tutto. È capire prima cosa conta.",
            "narration": (
                "Il vantaggio non è sapere tutto. È capire prima cosa conta. "
                "Segui Cronisphere per il prossimo segnale."
            ),
        }
    )

    return {
        "date": date_value,
        "title": f"AI, mercati e potere: il briefing del {date_label}",
        "description": (
            f"Il briefing quotidiano Cronisphere del {date_label}. "
            "Notizie e analisi su finanza, intelligenza artificiale e potere.\n\n"
            "#Cronisphere #Finanza #IntelligenzaArtificiale #Shorts"
        ),
        "tags": ["Cronisphere", "finanza", "AI", "mercati", "tecnologia", "news"],
        "segments": segments,
    }


def render_daily_short(
    stories: list[DailyStory],
    script: dict[str, Any],
    output_dir: Path,
) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required for YouTube rendering")

    segment_dir = output_dir / "segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    rendered_segments: list[Path] = []
    story_index = 0

    for index, segment in enumerate(script["segments"]):
        background_path = None
        if segment["kind"] == "story":
            background_path = stories[story_index].slides[0]
            story_index += 1

        frame_path = segment_dir / f"frame_{index:02d}.jpg"
        audio_path = segment_dir / f"audio_{index:02d}.mp3"
        video_path = segment_dir / f"video_{index:02d}.mp4"
        _render_vertical_frame(segment, frame_path, background_path)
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


def _render_vertical_frame(
    segment: dict[str, str],
    destination: Path,
    background_path: Path | None,
) -> None:
    if background_path and background_path.exists():
        with Image.open(background_path) as source:
            source = source.convert("RGB")
            background = _cover_resize(source, CANVAS).filter(ImageFilter.GaussianBlur(28))
    else:
        background = Image.new("RGB", CANVAS, (6, 18, 22))

    canvas = background.convert("RGBA")
    canvas.alpha_composite(Image.new("RGBA", CANVAS, (4, 13, 18, 188)))
    draw = ImageDraw.Draw(canvas, "RGBA")
    accent = (112, 232, 255, 255)

    for x in range(0, CANVAS[0], 120):
        draw.line((x, 0, x, CANVAS[1]), fill=(112, 232, 255, 14), width=1)
    for y in range(0, CANVAS[1], 120):
        draw.line((0, y, CANVAS[0], y), fill=(112, 232, 255, 14), width=1)

    draw.rectangle((64, 64, 1016, 1856), outline=(112, 232, 255, 110), width=2)
    draw.rectangle((64, 64, 82, 1856), fill=(112, 232, 255, 220))

    logo_path = ASSETS_DIR / "logo.png"
    if logo_path.exists():
        with Image.open(logo_path) as logo_source:
            logo = logo_source.convert("RGBA")
            logo.thumbnail((92, 92), Image.Resampling.LANCZOS)
            canvas.paste(logo, (128, 112), logo)

    draw.text(
        (952, 144),
        segment["label"],
        font=_font("Roboto-Bold.ttf", 28),
        fill=accent,
        anchor="ra",
    )
    draw.line((128, 260, 952, 260), fill=(112, 232, 255, 130), width=2)

    headline_font = _fit_font(draw, segment["headline"], "PlayfairDisplay.ttf", 92, 58, 820, 650)
    headline = _wrap(draw, segment["headline"], headline_font, 820)
    headline_y = 400 if segment["kind"] != "story" else 350
    draw.multiline_text(
        (128, headline_y),
        headline,
        font=headline_font,
        fill=(248, 246, 238, 255),
        spacing=18,
    )
    headline_box = draw.multiline_textbbox(
        (128, headline_y),
        headline,
        font=headline_font,
        spacing=18,
    )

    summary = segment.get("summary", "")
    if summary:
        summary_font = _font("Roboto-Bold.ttf", 42)
        summary_text = _wrap(draw, summary, summary_font, 820)
        draw.multiline_text(
            (128, min(1280, headline_box[3] + 100)),
            summary_text,
            font=summary_font,
            fill=(225, 232, 230, 240),
            spacing=22,
        )

    draw.line((128, 1630, 952, 1630), fill=(112, 232, 255, 130), width=2)
    draw.text(
        (128, 1690),
        "@cronispherenews",
        font=_font("Roboto-Bold.ttf", 30),
        fill=accent,
    )
    draw.text(
        (952, 1690),
        "FINANZA / AI / POTERE",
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

    canvas.convert("RGB").save(destination, "JPEG", quality=94, optimize=True)


def _create_narration(text: str, destination: Path) -> None:
    voice = os.getenv("YOUTUBE_TTS_VOICE", "it-IT-DiegoNeural")
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required for narration")

    try:
        if platform.system() == "Darwin" and shutil.which("say"):
            aiff_path = destination.with_suffix(".aiff")
            subprocess.run(
                ["say", "-v", os.getenv("YOUTUBE_MACOS_VOICE", "Alice"), "-o", str(aiff_path), text],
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
                return

        import edge_tts

        asyncio.run(edge_tts.Communicate(text, voice).save(str(destination)))
        if _audio_is_valid(destination, ffprobe):
            return
    except Exception:
        pass

    destination.unlink(missing_ok=True)
    duration = max(4.0, len(text.split()) / 2.5)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t",
            f"{duration:.2f}",
            "-codec:a",
            "libmp3lame",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )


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


def _clean_topic(topic: str) -> str:
    topic = re.sub(
        r"^(?:finanza|ai),?\s*notizia del giorno:\s*",
        "",
        topic,
        flags=re.IGNORECASE,
    )
    topic = re.sub(r"\s+-\s+[^-]{2,40}$", "", topic).strip()
    return _shorten(topic, 110)


def _summary_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+#\w+", "", text)
    return _shorten(text, 190).rstrip(".")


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
    }.get(slot, "DAILY SIGNAL")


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


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Render and optionally upload the daily Cronisphere Short.")
    parser.add_argument("--date", help="Local editorial date in YYYY-MM-DD format.")
    parser.add_argument("--no-upload", action="store_true", help="Render without uploading to YouTube.")
    args = parser.parse_args()
    print(
        json.dumps(
            run_daily_youtube(date_value=args.date, upload=not args.no_upload),
            ensure_ascii=False,
            indent=2,
        )
    )
