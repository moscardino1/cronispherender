"""Subject-first covers and a short, silent closing identity for Tech Files."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from tools.brand import VERSION as CARD_STYLE
from tools.reel_runtime import FOLLOW_SECONDS, OPENING_SECONDS

COVER_VERSION = "subject_first_v2"
BODY_LAYOUT = "timed_captions_only_v1"
OUTRO_VERSION = "tech_series_outro_v6_blue_glass"
OUTRO_SECONDS = FOLLOW_SECONDS
OPENING_VERSION = "spoken_cover_hold_v3"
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
    if (not 3 <= len(title.split()) <= 24 or len(title) > 180
            or any(mark in title for mark in ("?", "…", "..."))
            or re.match(r"^(how|why|who|what|when|where|which)\b", title, re.I)):
        raise ValueError("Cover title must be a factual complete sentence in 3–24 words")
    from tools.title_quality import terminal_fragment_error
    if terminal_fragment_error(title, field="cover title"):
        raise ValueError("Cover title must be complete, never truncated")
    return title


def cover_contract(episode):
    from tools.brand import first_sentence
    scenes = episode.get("scenes") or []
    if not scenes or not scenes[0].get("narration"):
        raise ValueError("Cover title requires the reviewed opening narration")
    try:
        title = validate_cover_title(first_sentence(scenes[0]["narration"]))
    except ValueError as exc:
        raise ValueError("Cover title requires a factual complete opening sentence") from exc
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
    return {"version": OUTRO_VERSION, "style": CARD_STYLE, "series": series, "tagline": "new story every day",
            "cta": f"follow {HANDLE}", "duration_seconds": OUTRO_SECONDS}


def require_video_sequence(report, scenes):
    records = report.get("scene_visuals", [])
    if (len(records) != len(scenes)
            or any(r.get("kind") != "video" or r.get("scene") != i
                   or not all(r.get(k) for k in ("stock_url", "stock_author", "stock_license", "stock_license_url"))
                   or r.get("stock_query") not in {q for q, _ in scenes[i]["visual_queries"]}
                   for i, r in enumerate(records))):
        raise ValueError("Tech Files requires reviewed video for every scene after the opening cover")


def render_series_outro(folder: Path, series: str, photo: Path, *, footer="Sources and footage credits in caption"):
    from tools.brand import render_end
    spec = outro_copy(series)
    card = render_end(folder / "series_end_card.png", series, footer)
    return card, {**spec, "card_sha256": hashlib.sha256(card.read_bytes()).hexdigest(),
                  "background_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}


def opening_cover_report(cover: Path):
    return {"version": OPENING_VERSION, "start_seconds": 0.0,
            "duration_seconds": OPENING_SECONDS, "narration_starts_at": 0.0,
            "cover_sha256": hashlib.sha256(cover.read_bytes()).hexdigest()}


def opening_frame_time(opening):
    if ((opening.get("version"), opening.get("duration_seconds")) not in
            ((OPENING_VERSION, OPENING_SECONDS), ("spoken_cover_hold_v2", 1.5))
            or opening.get("start_seconds") != 0 or opening.get("narration_starts_at") != 0):
        raise ValueError("Missing or stale 3-second opening title")
    return opening["duration_seconds"] - .1


def require_cover_sequence(report, cover: Path):
    expected = opening_cover_report(cover)
    # Already approved queued exports remain publishable. New renders always
    # use v3; avoid invalidating their immutable predecessors during recovery.
    legacy = {**expected, "version": "spoken_cover_hold_v2", "duration_seconds": 1.5}
    if report.get("opening_cover") not in (expected, legacy):
        raise ValueError("Missing or stale 3-second opening cover; regenerate the Tech Files artifact")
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
