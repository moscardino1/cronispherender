"""Subject-first covers and a short, silent closing identity for Tech Files."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from tools.brand import CURRENT_THING, VERSION as CARD_STYLE, SUPPORTED_VERSIONS
from tools.reel_runtime import FOLLOW_SECONDS, OPENING_SECONDS

COVER_VERSION = "subject_first_v2"
BODY_LAYOUT = "timed_captions_only_v1"
OUTRO_VERSION = "tech_series_outro_v6_blue_glass"
OUTRO_SECONDS = FOLLOW_SECONDS
OPENING_VERSION = "motion_title_v1"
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
    # A complete year is a normal ending, not a truncated numeric list.
    dated_sentence = re.search(r"\bin\s+(?:18|19|20)\d{2}[.!]?$", title, re.I)
    if terminal_fragment_error(title, field="cover title") and not dated_sentence:
        raise ValueError("Cover title must be complete, never truncated")
    return title


def cover_contract(episode):
    from tools.brand import first_sentence
    scenes = episode.get("scenes") or []
    if not scenes or not scenes[0].get("narration"):
        raise ValueError("Cover title requires the reviewed opening narration")
    try:
        title = validate_cover_title(episode.get("cover_title") if episode.get("cover_title_version") == "fact_title_v1"
                                     else first_sentence(scenes[0]["narration"]))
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


def require_video_sequence(report, scenes, *, archive_plan=None):
    from tools.tech_video_query_plan import validate_provenance
    records = report.get("scene_visuals", [])
    if archive_plan is not None:
        if len(records) != 3 or len(scenes) != 3:
            raise ValueError("Archive pilot requires three source-bound moving scenes")
        for index, (record, scene) in enumerate(zip(records, scenes)):
            archive_plan.require_source(scene, record, index)
        return
    if (len(records) != len(scenes)
            or any(r.get("kind") != "video" or r.get("scene") != i
                   or not all(r.get(k) for k in ("stock_url", "stock_author", "stock_license", "stock_license_url"))
                   or (not validate_provenance(r, scenes[i], i) if r.get("query_provenance") or "metadata_evidence" in r.get("visual_review", {})
                       else r.get("stock_query") not in {q for q, _ in scenes[i]["visual_queries"]})
                   for i, r in enumerate(records))):
        raise ValueError("Tech Files requires reviewed video for every narrated scene")


def render_series_outro(folder: Path, series: str, photo: Path, *, footer="Sources and footage credits in caption", subject_box=None, placement=None, private_archive=False):
    from tools.brand import render_end
    spec = outro_copy(series)
    archive_style = {}
    if private_archive:
        from tools.origins_archive_preview import PREVIEW_TAGLINE
        spec["tagline"] = PREVIEW_TAGLINE
        archive_style["private_archive"] = True
    card = render_end(folder / "series_end_card.png", series, footer, photo=photo, subject_box=subject_box,
                      placement=placement, **archive_style)
    return card, {**spec, "card_sha256": hashlib.sha256(card.read_bytes()).hexdigest(),
                  "background_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}


def opening_cover_report(cover: Path):
    return {"version": OPENING_VERSION, "start_seconds": 0.0,
            "duration_seconds": OPENING_SECONDS, "narration_starts_at": OPENING_SECONDS,
            "cover_sha256": hashlib.sha256(cover.read_bytes()).hexdigest()}


def opening_frame_time(opening):
    if not isinstance(opening, dict):
        raise ValueError("Missing or stale opening title")
    supported = ((OPENING_VERSION, OPENING_SECONDS, OPENING_SECONDS),
                 ("silent_cover_intro_v5", 2.0, 2.0),
                 ("silent_cover_intro_v4", 3.0, 3.0),
                 ("spoken_cover_hold_v3", 3.0, 0.0), ("spoken_cover_hold_v2", 1.5, 0.0))
    if ((opening.get("version"), opening.get("duration_seconds"), opening.get("narration_starts_at"))
            not in supported or opening.get("start_seconds") != 0):
        raise ValueError("Missing or stale opening title")
    return .1 if opening.get("version") == OPENING_VERSION else opening["duration_seconds"] - .1


def narration_offset(opening):
    """Validate timing before translating body-relative scenes into export time."""
    opening_frame_time(opening)
    return float(opening["narration_starts_at"])


def require_cover_sequence(report, cover: Path):
    expected = opening_cover_report(cover)
    # Preserve immutable, previously approved v2/v3 exports during recovery.
    legacy = [{**expected, "version": version, "duration_seconds": hold, "narration_starts_at": 0.0}
              for version, hold in (("spoken_cover_hold_v2", 1.5), ("spoken_cover_hold_v3", 3.0))]
    legacy.append({**expected, "version": "silent_cover_intro_v4", "duration_seconds": 3.0, "narration_starts_at": 3.0})
    if report.get("opening_cover") not in (expected, *legacy):
        raise ValueError("Missing or stale opening cover; regenerate the Tech Files artifact")
    background = report.get("background_sha256", "")
    if (report.get("style") not in SUPPORTED_VERSIONS or not re.fullmatch(r"[0-9a-f]{64}", background)
            or (report.get("series_card") or report.get("outro", {})).get("background_sha256") != background):
        raise ValueError("Credits and series ending must use the same cover-photo style")


def require_series_outro(report, *, series=None, start=None, private_archive=False):
    if not isinstance(report, dict):
        raise ValueError("Missing series ending; regenerate the Tech Files artifact")
    expected = outro_copy(series or report.get("series"))
    if private_archive:
        if expected["series"] != "Tech Origins":
            raise ValueError("Private archive ending is restricted to Tech Origins")
        from tools.origins_archive_preview import PREVIEW_TAGLINE
        expected["tagline"] = PREVIEW_TAGLINE
    if report.get("style") in SUPPORTED_VERSIONS:
        expected["style"] = report["style"]
    if report.get("style") == CURRENT_THING:
        from tools.brand_current import RECEIPTS_SECONDS
        expected["duration_seconds"] = RECEIPTS_SECONDS
    if (any(report.get(key) != value for key, value in expected.items())
            or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("card_sha256", "")))):
        raise ValueError("Stale or incorrect series ending; regenerate the Tech Files artifact")
    if start is not None and (not isinstance(report.get("start_seconds"), (int, float))
                              or abs(report["start_seconds"] - start) > 0.1):
        raise ValueError("Series ending must start at its reported position, never cover narration")
