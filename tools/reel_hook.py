"""Limited three-Reel experiment: story cover and first frame only."""
from __future__ import annotations

import json
import hashlib
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import requests
from PIL import Image, ImageDraw

CONFIG = Path(__file__).resolve().parents[1] / "editorial/reel_hook_experiment.json"


def _timestamp(value: str) -> datetime:
    value = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", value.replace("Z", "+00:00"))
    return datetime.fromisoformat(value)


def experiment_status() -> dict:
    config = json.loads(CONFIG.read_text())
    if not config.get("enabled"):
        return {**config, "active": False}
    start = datetime.fromisoformat(config["starts_at"])
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    account = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0")
    if not token or not account:
        raise RuntimeError("Cannot count Reel experiment without Instagram credentials")
    params = {"fields": "id,timestamp,media_product_type", "limit": 50}
    reels = set()
    # Count actual published Reels, not attempts, using durable Instagram state.
    for _ in range(20):
        response = requests.get(f"https://graph.facebook.com/{version}/{account}/media",
                                headers={"Authorization": f"Bearer {token}"}, params=params, timeout=(5, 30))
        data = response.json()
        if response.status_code >= 400 or "error" in data:
            raise RuntimeError("Cannot verify three-Reel experiment budget; Instagram read failed")
        items = data.get("data", [])
        for item in items:
            stamp = _timestamp(item["timestamp"])
            if stamp >= start and item.get("media_product_type") == "REELS":
                reels.add(item["id"])
        if len(reels) >= config["reel_limit"]:
            break
        if not items or any(_timestamp(i["timestamp"]) < start for i in items):
            break
        paging = data.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if not paging.get("next") or not after:
            break
        params["after"] = after
    else:
        raise RuntimeError("Cannot establish complete experiment count")
    return {**config, "active": len(reels) < config["reel_limit"],
            "published_reel_ids": sorted(reels), "trial_number": len(reels)+1}


def apply_hook(script: dict, stories: list, status: dict) -> dict:
    if not status.get("active") or not stories:
        return script
    from tools.youtube_daily import _read_json, _clean_topic
    history = _read_json(Path("data/post_history.json")).get("posts", [])
    scores = {p.get("topic"): float((p.get("selected_source") or {}).get("score") or 0)
              for p in history if p.get("status") == "published"}
    strongest = max(range(len(stories)), key=lambda i: scores.get(stories[i].topic, 0))
    first = next((s for s in script["segments"] if s.get("story_index") == strongest), None)
    # A grouped segment may represent several posts. Retain its narration and
    # use its existing source if the strongest post has no separate segment.
    if first is None:
        first = script["segments"][0]
        strongest = int(first.get("story_index", 0))
    script["segments"] = [first] + [s for s in script["segments"] if s is not first]
    story = stories[strongest]
    headline = _clean_topic(story.topic, limit=140)
    if story.slides:
        content = _read_json(story.slides[0].parent / "content.json")
        copy = content.get("slides") or []
        if copy and isinstance(copy[0], str) and ":" in copy[0]:
            candidate = copy[0].split(":", 1)[0].strip()
            if 3 <= len(candidate.split()) <= 12:
                headline = candidate
    first["headline"] = headline
    # Only lead-story selection, cover, and opening visuals change. Existing
    # narration, voice, durations and remaining scenes are retained.
    script["hook_experiment"] = {**status, "story_index": strongest, "headline": headline}
    return script


def story_cover_spec(script: dict, stories: list) -> dict:
    """A legible cover is a publishing requirement, not a limited experiment.

    Outside the experiment keep the existing story order and opening duration.
    """
    lead = next((segment for segment in script.get("segments", [])
                 if segment.get("kind") == "story"), None)
    if lead is None:
        raise ValueError("Cannot create a Reel cover without a story segment")
    index = int(lead.get("story_index", 0))
    if not 0 <= index < len(stories):
        raise ValueError("Reel cover references a missing story")
    from tools.youtube_daily import _clean_topic
    hook = script.get("hook_experiment") or {}
    headline = (script.get("title") if script.get("version") else None) or hook.get("headline") or _clean_topic(stories[index].topic, limit=140)
    return {"story_index": index, "headline": headline,
            "opening_seconds": hook.get("opening_seconds", 1.5)}


def _source_photo(story, cover_path: Path) -> Image.Image:
    """Use the original image, including after a Render disk recycle.

    The recovery collector downloads the published slide, not the original
    background. A dark text panel in that slide is not a suitable Reel photo.
    """
    from tools.youtube_daily import _read_json

    trace = _read_json(cover_path.parent / "decision_trace.json")
    backgrounds = (trace.get("images") or {}).get("backgrounds") or []
    for raw_path in backgrounds:
        path = Path(raw_path)
        if path.is_file():
            with Image.open(path) as source:
                return source.convert("RGB")

    # post_history is persisted on GitHub even when Render's output folder is
    # recycled. Match the exact story, never borrow an image from another post.
    history = _read_json(Path("data/post_history.json")).get("posts", [])
    def caption_key(value):
        # Published Instagram captions include hashtags absent from history.
        return re.sub(r"\s+", " ", re.sub(r"#\w+", "", str(value or ""))).strip()

    matching = next((post for post in reversed(history)
                     if post.get("status") == "published" and (post.get("topic") == story.topic
                         or (caption_key(story.caption) and caption_key(post.get("caption")) == caption_key(story.caption)))), None)
    if matching:
        from io import BytesIO
        for image in matching.get("images") or []:
            path = Path(str(image.get("path") or ""))
            if path.is_file():
                with Image.open(path) as source:
                    return source.convert("RGB")
            url = str(image.get("url") or "")
            if not url.startswith("https://"):
                continue
            try:
                response = requests.get(url, timeout=(5, 30))
                response.raise_for_status()
                with Image.open(BytesIO(response.content)) as source:
                    return source.convert("RGB")
            except (requests.RequestException, OSError):
                continue

    # A studio-magazine slide has its photo at the top. On a recycled disk,
    # this may be the only image left. Never render an all-black fallback.
    with Image.open(cover_path) as source:
        photo = source.convert("RGB")
        photo = photo.crop((0, int(photo.height * .08), photo.width, int(photo.height * .48)))
    if max(photo.convert("L").getextrema()) < 35:
        raise RuntimeError("Hook cover has no usable story image")
    return photo


def _cover_headline(draw: ImageDraw.ImageDraw, headline: str):
    from tools.youtube_daily import _font, _wrap

    for size in range(100, 25, -2):
        font = _font("Roboto-Bold.ttf", size)
        wrapped = _wrap(draw, headline, font, 840)
        box = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=14)
        if box[2] - box[0] <= 840 and box[3] - box[1] <= 425:
            return wrapped, font
    raise ValueError("Hook headline cannot fit in the cover panel")


def render_cover(story, headline: str, destination: Path) -> Path:
    from tools.youtube_daily import _font, _cover_resize
    if not story.slides or not story.slides[0].exists():
        raise RuntimeError("Hook cover requires a real image from the published post")
    cover_path = story.slides[0]
    picture = _cover_resize(_source_photo(story, cover_path), (1080, 1120))
    canvas = Image.new("RGB", (1080, 1920), "#f4f1e8")
    canvas.paste(picture, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((72, 1020, 1008, 1575), fill="#f4f1e8")
    wrapped, font = _cover_headline(draw, headline)
    draw.multiline_text((110, 1080), wrapped, font=font, fill="#101d27", spacing=14)
    draw.rectangle((110, 1590, 210, 1596), fill="#208a7c")
    draw.text((110, 1630), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 30), fill="#31444b")
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, "JPEG", quality=95)
    return destination


def render_video_cover(story, headline: str, destination: Path) -> Path:
    """Give the Reel its own editorial identity, separate from feed imagery."""
    from tools.youtube_daily import _font

    palettes = [
        ("#dfff70", "#172327", "#f46b52"),
        ("#ffb9a4", "#252039", "#694aff"),
        ("#9ee5f2", "#182a3c", "#f8d26a"),
        ("#d8c8ff", "#242134", "#ff8469"),
    ]
    seed = int(hashlib.sha256((story.slot + story.topic).encode("utf-8")).hexdigest()[:8], 16)
    paper, ink, accent = palettes[seed % len(palettes)]
    canvas = Image.new("RGB", (1080, 1920), paper)
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((670, 170, 1320, 820), fill=accent)
    for i in range(6):
        x = 735 + (i % 3) * 86
        y = 310 + (i // 3) * 92
        draw.ellipse((x, y, x + 20, y + 20), fill=ink)
    draw.rounded_rectangle((62, 92, 382, 169), radius=13, fill=ink)
    draw.text((85, 111), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 31), fill=paper)
    draw.rectangle((75, 547, 1005, 1352), fill=ink)
    draw.rectangle((75, 547, 1005, 559), fill=accent)
    text = headline.strip()
    if not text:
        raise ValueError("Video cover needs a concrete headline")
    wrapped, font = _cover_headline(draw, text)
    # Keep the entire headline inside Instagram's centre grid crop.
    box = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=14)
    text_height = box[3] - box[1]
    draw.multiline_text((113, 547 + (805 - text_height) // 2 - 25), wrapped, font=font, fill=paper, spacing=14)
    draw.rectangle((113, 1273, 268, 1282), fill=accent)
    draw.text((77, 1457), "@cronispherenews", font=_font("Roboto-Bold.ttf", 34), fill=ink)
    for i, height in enumerate((45, 72, 110, 78, 135)):
        x = 703 + i * 58
        draw.rounded_rectangle((x, 1750 - height, x + 28, 1750), radius=8, fill=ink)
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, "JPEG", quality=95)
    return destination


def apply_opening(video: Path, cover: Path, ffmpeg: str, seconds: float = 3) -> None:
    """Replace first visual seconds while preserving the existing audio track."""
    revised = video.with_name("hook-opening.mp4")
    subprocess.run([ffmpeg, "-y", "-i", str(video), "-loop", "1", "-i", str(cover),
                    "-filter_complex", f"[1:v]setsar=1[cover];[0:v][cover]overlay=0:0:enable='lt(t,{seconds})':shortest=1,format=yuv420p[v]",
                    "-map", "[v]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                    "-threads", os.getenv("YOUTUBE_FFMPEG_THREADS", "1"), "-c:a", "copy", "-movflags", "+faststart",
                    str(revised)], check=True, capture_output=True)
    revised.replace(video)
