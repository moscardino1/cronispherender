"""Limited three-Reel experiment: story cover and first frame only."""
from __future__ import annotations

import json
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


def render_cover(story, headline: str, destination: Path) -> Path:
    from tools.youtube_daily import _font, _fit_font, _wrap, _cover_resize, _read_json
    if not story.slides or not story.slides[0].exists():
        raise RuntimeError("Hook cover requires a real image from the published post")
    cover_path = story.slides[0]
    trace = _read_json(cover_path.parent / "decision_trace.json")
    backgrounds = (trace.get("images") or {}).get("backgrounds") or []
    photo = next((Path(p) for p in backgrounds if Path(p).is_file()), None)
    with Image.open(photo or cover_path) as raw:
        picture = raw.convert("RGB")
        if photo is None:
            # Studio magazine covers put the source photo in the top half.
            # Reuse that image rather than another unrelated stock shot.
            picture = picture.crop((0, int(picture.height * .08), picture.width, int(picture.height * .48)))
        picture = _cover_resize(picture, (1080, 1120))
    canvas = Image.new("RGB", (1080, 1920), "#f4f1e8")
    canvas.paste(picture, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((72, 1020, 1008, 1575), fill="#f4f1e8")
    font = _fit_font(draw, headline, "Roboto-Bold.ttf", 100, 52, 840, 425)
    draw.multiline_text((110, 1080), _wrap(draw, headline, font, 840), font=font, fill="#101d27", spacing=14)
    draw.rectangle((110, 1590, 210, 1596), fill="#208a7c")
    draw.text((110, 1630), "CRONISPHERE", font=_font("Roboto-Bold.ttf", 30), fill="#31444b")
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
