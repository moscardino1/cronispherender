"""Subject-first covers and a short, silent closing identity for Tech Files."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from PIL import Image, ImageDraw
from tools.reel_runtime import FOLLOW_SECONDS, OPENING_SECONDS

COVER_VERSION = "subject_first_v2"
BODY_LAYOUT = "timed_captions_only_v1"
OUTRO_VERSION = "tech_series_outro_v4"
OUTRO_SECONDS = FOLLOW_SECONDS
CARD_STYLE = "cover_photo_highlights_v1"
OPENING_VERSION = "spoken_cover_hold_v1"
HANDLE = "@cronispherenews"
TAGLINES = {
    "Tech Files": "one idea. clearly explained.",
    "Daily Brief": "one story. the bigger picture.",
    "After the Close": "one story. the bigger picture.",
    "Tech Origins": "new story every day.",
    "Tech Scandals": "The promises. The evidence. The fallout.",
}


def validate_cover_title(value):
    title = re.sub(r"\s+", " ", str(value or "")).strip()
    if (not 2 <= len(title.split()) <= 7 or len(title) > 48
            or any(mark in title for mark in ("?", "…", "..."))
            or re.match(r"^(how|why|who|what|when|where|which)\b", title, re.I)):
        raise ValueError("Cover title must name the subject in 2–7 words, not a curiosity question")
    from tools.title_quality import terminal_fragment_error
    if terminal_fragment_error(title, field="cover title"):
        raise ValueError("Cover title must be complete, never truncated")
    return title


def cover_contract(episode):
    title = validate_cover_title(episode.get("cover_title"))
    subtitle = str(episode.get("cover_subtitle") or "").strip()
    if (len(subtitle.split()) > 9 or len(subtitle) > 60
            or any(mark in subtitle for mark in ("\n", "…", "..."))):
        raise ValueError("Cover subtitle must be a short, single-line hook or empty")
    series = episode.get("series", "Tech Origins")
    if series not in TAGLINES:
        raise ValueError("Unrecognised tech-history series")
    return {"version": COVER_VERSION, "title": title, "subtitle": "", "series": series}


def render_reel_cover(photo: Path, title: str, destination: Path, *, series: str, original_day=None):
    """One cover layout for Origins, Scandals, Tech Files and daily news."""
    from tools.reel_visuals import render_photo_cover
    if series not in TAGLINES:
        raise ValueError("Unrecognised Reel series")
    label = series.upper()
    if original_day:
        from datetime import date
        label += " / " + date.fromisoformat(original_day).strftime("%d %b %Y").upper()
    return render_photo_cover(photo, title, {}, destination, label=label,
                              credit_on_end_card=True, story_layout=True,
                              profile_title=True, factual_title=True)


def outro_copy(series):
    if series not in TAGLINES:
        raise ValueError("Unrecognised tech-history series")
    return {"version": OUTRO_VERSION, "style": CARD_STYLE, "series": series, "tagline": TAGLINES[series],
            "cta": f"follow {HANDLE}", "duration_seconds": OUTRO_SECONDS}


def require_video_sequence(report, scenes):
    records = report.get("scene_visuals", [])
    if (len(records) != len(scenes)
            or any(r.get("kind") != "video" or r.get("scene") != i
                   or not all(r.get(k) for k in ("stock_url", "stock_author", "stock_license", "stock_license_url"))
                   or r.get("stock_query") not in {q for q, _ in scenes[i]["visual_queries"]}
                   for i, r in enumerate(records))):
        raise ValueError("Tech Files requires reviewed video for every scene after the opening cover")


def render_series_outro(folder: Path, series: str, photo: Path):
    from tools.reel_visuals import cover_photo_canvas, render_editorial_overlay
    from tools.compositor import FONT_BODY, _load_font, _draw_highlighted_lines
    spec = outro_copy(series)
    folder.mkdir(parents=True, exist_ok=True)
    canvas = cover_photo_canvas(photo)
    overlay = render_editorial_overlay(series.upper(), "CRONISPHERE", "",
        folder / "series_end_card.overlay.png", cover=True, story_layout=True,
        profile_title=True, factual_title=True, subtitle=spec["tagline"])
    with Image.open(overlay) as layer:
        canvas.alpha_composite(layer.convert("RGBA"))
    _draw_highlighted_lines(ImageDraw.Draw(canvas), spec["cta"], _load_font(FONT_BODY, 54),
        x=52, y=1050, max_width=976, text_fill=(255, 255, 255, 255),
        highlight_fill=(0, 0, 0, 255), spacing=1, pad_x=18, pad_y=6)
    card = folder / "series_end_card.png"
    canvas.convert("RGB").save(card)
    return card, {**spec, "card_sha256": hashlib.sha256(card.read_bytes()).hexdigest(),
                  "background_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}


def opening_cover_report(cover: Path):
    return {"version": OPENING_VERSION, "start_seconds": 0.0,
            "duration_seconds": OPENING_SECONDS, "narration_starts_at": 0.0,
            "cover_sha256": hashlib.sha256(cover.read_bytes()).hexdigest()}


def require_cover_sequence(report, cover: Path):
    if report.get("opening_cover") != opening_cover_report(cover):
        raise ValueError("Missing or stale three-second opening cover; regenerate the Tech Files artifact")
    background = report.get("background_sha256", "")
    if (report.get("style") != CARD_STYLE or not re.fullmatch(r"[0-9a-f]{64}", background)
            or (report.get("series_card") or report.get("outro", {})).get("background_sha256") != background):
        raise ValueError("Credits and series ending must use the same cover-photo style")


def require_series_outro(report, *, series=None, start=None):
    if not isinstance(report, dict):
        raise ValueError("Missing series ending; regenerate the Tech Files artifact")
    expected = outro_copy(series or report.get("series"))
    if (any(report.get(key) != value for key, value in expected.items())
            or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("card_sha256", "")))):
        raise ValueError("Stale or incorrect series ending; regenerate the Tech Files artifact")
    if start is not None and (not isinstance(report.get("start_seconds"), (int, float))
                              or abs(report["start_seconds"] - start) > 0.1):
        raise ValueError("Series ending must start at its reported position, never cover narration")
