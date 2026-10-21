"""Photographic Reel assets with explicit provenance and the post design system."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

PEXELS_LICENSE = "https://www.pexels.com/license/"
# Its provider caption says Federal Reserve, but the facade identifies the
# Tennessee State Office Building. Never reuse this known misidentified photo.
MISIDENTIFIED_PEXELS_PHOTOS = {"6534073"}


def plain(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))).strip()


def subject_queries(story) -> list[tuple[str, tuple[str, ...]]]:
    """Concrete subjects, never a generic technology/newsroom escape hatch."""
    if getattr(story, "visual_queries", None):
        return [(query, tuple(anchors)) for query, anchors in story.visual_queries]
    text = " ".join([story.topic, story.caption, *story.body_text]).lower()
    subjects = []
    for term, query in [("openai", "OpenAI"), ("anthropic", "Anthropic"),
                        ("nvidia", "Nvidia"), ("microsoft", "Microsoft"),
                        ("tesla", "Tesla factory"), ("apple", "Apple headquarters"),
                        ("federal reserve", "Federal Reserve building"),
                        ("european central bank", "European Central Bank")]:
        if re.search(r"\b" + re.escape(term) + r"\b", text):
            subjects.append((query, (term,)))
    if re.search(r"\b(tariffs?|cargo|trade|shipping)\b", text):
        subjects.extend([("container port cargo", ("container", "cargo", "port")),
                         ("cargo ship", ("cargo", "container"))])
    if re.search(r"\b(chips?|semiconductor|gpu)\b", text):
        subjects.append(("semiconductor chip", ("semiconductor", "chip", "circuit")))
    if re.search(r"\b(ai|compute|cloud|servers?|data center)\b", text):
        subjects.append(("data center server racks", ("server", "data center", "datacenter")))
    if re.search(r"\b(energy|power|electricity)\b", text):
        subjects.append(("electricity power grid", ("electricity", "power", "grid")))
    if re.search(r"\b(rates?|banks?|markets?|stocks?|finance|financial)\b", text):
        subjects.extend([("stock exchange", ("stock exchange", "trading", "stock market")),
                         ("bank building", ("bank",))])
    if not subjects:
        # A narrow topic search can fail; do not silently substitute unrelated imagery.
        words = re.findall(r"[A-Za-z]{4,}", story.topic)
        words = [w for w in words if w.lower() not in {"story", "today", "watch", "daily", "finance"}]
        subjects = [(" ".join(words[:5]), tuple(w.lower() for w in words[:3]))] if words else []
    return list(dict.fromkeys(subjects))[:5]


def safe_footage_description(description: str) -> bool:
    text = plain(description).lower().replace("-", "_").replace("_", " ")
    # Commons searches can return adult webcam material or talking-head title
    # cards that happen to mention the subject. Neither is suitable b-roll.
    if re.search(r"camgirl|onlyfans|\b(porn\w*|nude|nudity|erotic|sexual|sexwork|interviews?|webcam models?)\b", text):
        return False
    if re.search(r"\b(ai generated|generative ai|computer generated|sora|animated|animation|gif|motion graphics|illustration|rendering|wallpaper|logo|icon)\b", text):
        return False
    if (re.search(r"\b(?:emoji|emoticon)s?\b", text)
            and re.search(r"\b(?:green screen|black background|green background|3d|vfx)\b", text)):
        return False
    return True


def representative(description: str, anchors: tuple[str, ...]) -> bool:
    text = plain(description).lower().replace("-", " ").replace("_", " ")
    return safe_footage_description(description) and any(
        re.search(r"\b" + re.escape(term) + r"\b", text) for term in anchors)


def reusable_license(url: str) -> bool:
    return bool(re.fullmatch(r"https?://creativecommons\.org/(?:licenses/by/(?:2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)/?", url))


def commons_videos(query: str, limit: int = 8) -> list[dict]:
    response = requests.get("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": query + " filetype:video", "gsrlimit": min(limit, 8),
        "prop": "videoinfo", "viprop": "url|extmetadata|size|mime|derivatives",
    }, headers={"User-Agent": "CronisphereNews/1.0 (editorial media sourcing)"}, timeout=(5, 20))
    response.raise_for_status()
    candidates = []
    for page in response.json().get("query", {}).get("pages", {}).values():
        info = (page.get("videoinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        get = lambda key: plain((meta.get(key) or {}).get("value", ""))
        license_url = get("LicenseUrl").replace("http://", "https://")
        if license_url.startswith("//"):
            license_url = "https:" + license_url
        if not reusable_license(license_url) or not get("Artist"):
            continue
        versions = [v for v in info.get("derivatives", [])
                    if int(v.get("width") or 0) >= 640 and int(v.get("height") or 0) >= 480 and "video/" in str(v.get("type"))
                    and urlparse(v.get("src", "")).hostname == "upload.wikimedia.org"]
        versions.sort(key=lambda v: abs(int(v.get("width", 0)) - 1280))
        if not versions:
            continue
        candidates.append({"provider": "Wikimedia Commons", "remote_id": str(page.get("pageid", "")),
            "video_url": versions[0]["src"], "source_url": info.get("descriptionurl", ""),
            "title": plain(page.get("title", "")).removeprefix("File:"),
            "description": get("ImageDescription"),
            "author": get("Artist"), "license": get("LicenseShortName"), "license_url": license_url,
            "context": "Illustrative archive footage", "capture_date": get("DateTimeOriginal")})
    return candidates


def _commons_photos(query: str) -> list[dict]:
    response = requests.get("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": query + " filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 8,
        "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1600,
    }, headers={"User-Agent": "CronisphereNews/1.0 (editorial media sourcing)"}, timeout=(5, 20))
    response.raise_for_status()
    results = []
    for page in response.json().get("query", {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        get = lambda key: plain((meta.get(key) or {}).get("value", ""))
        license_url = get("LicenseUrl")
        if license_url.startswith("//"):
            license_url = "https:" + license_url
        # Other licenses need additional conditions; this automatic path is deliberately narrow.
        if not reusable_license(license_url):
            continue
        if info.get("mime") not in {"image/jpeg", "image/png"} or min(info.get("width", 0), info.get("height", 0)) < 700:
            continue
        results.append({"provider": "Wikimedia Commons", "remote_id": str(page.get("pageid", "")),
            "url": info.get("thumburl") or info.get("url"), "source_url": info.get("descriptionurl", ""),
            "description": plain(page.get("title", "") + " " + get("ImageDescription")),
            "title": plain(page.get("title", "")).removeprefix("File:"),
            "author": get("Artist"), "license": get("LicenseShortName"), "license_url": license_url,
            "context": "Archive photo", "changes": "Cropped; headline overlay"})
    return results


def _pexels_photos(query: str) -> list[dict]:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        return []
    response = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key},
                            params={"query": query, "per_page": 12}, timeout=(5, 20))
    response.raise_for_status()
    return [{"provider": "Pexels", "remote_id": str(p.get("id", "")),
             "url": (p.get("src") or {}).get("large2x"), "source_url": p.get("url", ""),
             "description": p.get("alt", ""), "author": p.get("photographer", ""),
             "title": p.get("alt", ""),
             "license": "Pexels License", "license_url": PEXELS_LICENSE,
             "context": "Illustrative photo", "changes": "Cropped; headline overlay"}
            for p in response.json().get("photos", [])
            if str(p.get("id")) not in MISIDENTIFIED_PEXELS_PHOTOS
            and min(p.get("width", 0), p.get("height", 0)) >= 700]


def ensure_story_photo(story, output_dir: Path, *, exclude_urls: set[str] | None = None) -> tuple[Path, dict]:
    exclude_urls = exclude_urls or set()
    from tools.image_sources import _recent_image_records, _image_identity_key, _normalize_image_url
    fingerprint = hashlib.sha256(story.topic.encode()).hexdigest()[:16]
    folder = output_dir / "visuals" / fingerprint
    folder.mkdir(parents=True, exist_ok=True)
    photo, sidecar = folder / "photo.jpg", folder / "source.json"
    if photo.exists() and sidecar.exists():
        meta = json.loads(sidecar.read_text())
        matches = any(meta.get("query") == q and representative(meta.get("description", ""), anchors)
                      for q, anchors in subject_queries(story))
        misidentified = (str(meta.get("provider", "")).lower() == "pexels"
                         and str(meta.get("remote_id")) in MISIDENTIFIED_PEXELS_PHOTOS)
        if not misidentified and meta.get("sha256") == hashlib.sha256(photo.read_bytes()).hexdigest() and meta.get("license_url") and meta.get("source_url") not in exclude_urls and matches:
            return photo, meta
    recent = _recent_image_records()
    used = {_image_identity_key(str(r.get("url") or ""), str(r.get("provider") or "")) for r in recent}
    hashes = {r.get("sha256") for r in recent if r.get("sha256")}
    for query, anchors in subject_queries(story):
        for search in (_commons_photos, _pexels_photos):
            try:
                candidates = search(query)
            except (requests.RequestException, ValueError):
                continue
            for candidate in candidates:
                if candidate.get("source_url") in exclude_urls:
                    continue
                if not candidate.get("author") or not representative(candidate["description"], anchors):
                    continue
                url = candidate.get("url") or ""
                identity = _image_identity_key(url, candidate["provider"].lower())
                if identity in used or _normalize_image_url(url) in used:
                    continue
                if urlparse(url).hostname not in {"upload.wikimedia.org", "thumb.wikimedia.org", "images.pexels.com"}:
                    continue
                try:
                    with requests.get(url, stream=True, timeout=(5, 25)) as response:
                        response.raise_for_status()
                        payload = bytearray()
                        for chunk in response.iter_content(262144):
                            payload.extend(chunk)
                            if len(payload) > 20_000_000:
                                raise ValueError("Photo exceeds download limit")
                    digest = hashlib.sha256(payload).hexdigest()
                    if digest in hashes:
                        continue
                    from io import BytesIO
                    with Image.open(BytesIO(payload)) as source:
                        if min(source.size) < 600:
                            continue
                        source.convert("RGB").save(photo, "JPEG", quality=95)
                except (requests.RequestException, OSError, ValueError):
                    continue
                candidate.update({"query": query, "sha256": hashlib.sha256(photo.read_bytes()).hexdigest()})
                sidecar.write_text(json.dumps(candidate, ensure_ascii=False, indent=2))
                return photo, candidate
    raise RuntimeError("No new, relevant licensed photograph found for this Reel; review its visual source before publishing")


def photo_credit(meta: dict) -> str:
    return f"{meta.get('context', 'Photo')} | {meta.get('author', '')} / {meta.get('provider', '')}"


def fallback_queries(story):
    """Broaden by subject family; never present adjacent footage as the event."""
    text = " ".join([story.topic, story.caption, *(q for q, _ in subject_queries(story))]).lower()
    families = [
        (r"apollo|moon|nasa|space|landing", [("moon", ("moon",)), ("1960s computer", ("computer",))], [("NASA spacecraft", ("nasa", "spacecraft"))]),
        (r"computer|ibm|apple|ipod|internet|network|chip|software|barcode|camera|phone|walkman|kindle", [("computer hardware", ("computer", "hardware"))], [("electronic circuit", ("circuit", "electronics"))]),
        (r"theranos|blood|medical|laboratory", [("laboratory equipment", ("laboratory",))], [("medical research", ("medical", "research"))]),
        (r"volkswagen|diesel|car|emission", [("diesel engine", ("diesel", "engine"))], [("car factory", ("car", "factory"))]),
        (r"bank|finance|market|stock|crypto|bitcoin|tether|luna", [("stock exchange", ("stock exchange",))], [("bank building", ("bank",))]),
    ]
    for pattern, broad, adjacent in families:
        if re.search(pattern, text):
            return [("broader", p) for p in broad] + [("topic_adjacent", p) for p in adjacent]
    return []


def _record_visual(folder, index, tier, kind, meta):
    record = {"scene": index, "tier": tier, "kind": kind,
              "query": meta.get("query", meta.get("stock_query", ""))}
    with (Path(folder) / "visual_fallbacks.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    print("Visual selection: " + json.dumps(record), flush=True)


def _record_video_failure(folder, index, query, seconds, error):
    # Do not log exception strings: provider errors can contain credential URLs.
    record = {"scene": index, "query": query, "kind": "video", "status": "unavailable",
              "required_seconds": round(seconds, 3), "error_type": type(error).__name__}
    with (Path(folder) / "visual_fallbacks.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    print("Video query failed: " + json.dumps(record), flush=True)


def select_scene_visual(story, scene, folder, stock, index, seconds, used_clips, used_photos,
                        *, fallback_photo=None, allow_neutral=True, video_only=False):
    """Prefer fresh subject media; optionally reuse this episode's credited photo."""
    from dataclasses import replace
    from tools.youtube_daily import _download_daily_stock_clip
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if video_only and scene.get("visual_kind") == "photo":
        raise ValueError("Tech Origins scenes require licensed video, never still photos")
    # Video-only scenes use reviewed alternatives for this narration. Broad
    # subject-family searches can match a building while speech describes emoji.
    plans = [("exact", p) for p in subject_queries(story)]
    if not video_only:
        plans += fallback_queries(story)
    seen = set()
    for tier, plan in plans:
        if plan[0] in seen:
            continue
        seen.add(plan[0])
        focused = replace(story, visual_queries=[plan])
        if scene.get("visual_kind") != "photo":
            try:
                clip, meta = _download_daily_stock_clip(focused, scene, stock, index, seconds, used_clips)
                _record_visual(folder, index, tier, "video", meta)
                return "video", clip, meta
            except (RuntimeError, ValueError, requests.RequestException) as exc:
                _record_video_failure(folder, index, plan[0], seconds, exc)
        if video_only:
            continue
        try:
            photo, meta = ensure_story_photo(focused, folder, exclude_urls=used_photos)
        except (RuntimeError, ValueError, requests.RequestException):
            continue
        used_photos.add(meta["source_url"])
        _record_visual(folder, index, tier, "photo", meta)
        return "photo", photo, meta
    if video_only:
        raise RuntimeError(f"Scene {index}: no relevant licensed video after alternate queries/providers; revise its visual plan")
    if fallback_photo is not None:
        # This is the already-selected *episode* photo, not an unrelated stock
        # escape hatch. Reuse only after fresh licensed media has been exhausted.
        photo, meta = fallback_photo
        digest = hashlib.sha256(Path(photo).read_bytes()).hexdigest()
        if (meta.get("generated_neutral") or meta.get("sha256") != digest
                or not all(meta.get(key) for key in ("source_url", "license_url", "license", "author"))):
            raise ValueError("Fallback photo must retain its verified image and attribution")
        with Image.open(photo) as source:
            source.verify()
        credit = folder / "visuals" / ("reused_" + digest[:16]) / "source.json"
        credit.parent.mkdir(parents=True, exist_ok=True)
        credit.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        used_photos.add(meta["source_url"])
        _record_visual(folder, index, "episode_photo_reuse", "photo", meta)
        return "photo", Path(photo), meta
    if not allow_neutral:
        raise RuntimeError("No relevant licensed photo available; refusing a blank Tech Files frame")
    # The existing headline and timed subtitles supply the text. This original
    # neutral background is deliberately not filed as a licensed photograph.
    destination = folder / f"neutral_{index}.png"
    Image.new("RGB", (1080, 1920), "#20242b").save(destination)
    meta = {"provider": "Cronisphere", "context": "Editorial text frame", "generated_neutral": True,
            "source_url": "", "query": ""}
    _record_visual(folder, index, "neutral_text", "photo", meta)
    return "photo", destination, meta


def ensure_cover_visual(story, folder, *, exclude_urls=None):
    _, image, meta = select_scene_visual(story, {"visual_kind": "photo"}, folder,
        Path(folder) / "stock", "cover", 0, set(), exclude_urls or set(), allow_neutral=False)
    return image, meta


def cover_photo_canvas(photo: Path) -> Image.Image:
    """The cover's full photographic wash and uncropped subject, without text."""
    with Image.open(photo) as source:
        full = ImageOps.fit(source.convert("RGB"), (1080, 1920)).filter(ImageFilter.GaussianBlur(24)).convert("RGBA")
        subject = ImageOps.contain(source.convert("RGBA"), (1080, 620))
        full.alpha_composite(subject, ((1080 - subject.width) // 2, 1020 + (620 - subject.height) // 2))
    return full


def story_media_filter(subject_box=None) -> str:
    """Full-height backdrop with the complete artifact kept at its own aspect ratio."""
    if subject_box is not None:
        # Crop around the union of reviewed subject boxes with breathing room.
        # The full device stays visible while landscape stock becomes legible.
        left, top, right, bottom = subject_box
        left, top = max(0, left - .12), max(0, top - .12)
        right, bottom = min(1, right + .12), min(1, bottom + .12)
        return (
            "[0:v]split=2[washsrc][mainsrc];"
            "[washsrc]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[wash];"
            f"[mainsrc]crop=iw*{right-left:.6f}:ih*{bottom-top:.6f}:iw*{left:.6f}:ih*{top:.6f},"
            "scale=1080:1440:force_original_aspect_ratio=decrease[main];"
            "[wash][main]overlay=(W-w)/2:180+(1440-h)/2,setsar=1[bg];"
        )
    return (
        "[0:v]split=2[washsrc][mainsrc];"
        "[washsrc]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[wash];"
        "[mainsrc]scale=1080:1440:force_original_aspect_ratio=decrease[main];"
        "[wash][main]overlay=(W-w)/2:180+(1440-h)/2,setsar=1[bg];"
    )


def render_editorial_overlay(headline: str, label: str, credit: str, destination: Path, *, cover: bool = False, story_layout: bool = False, profile_title: bool = False, subtitle: str = "", factual_title: bool = False) -> Path:
    from tools.compositor import FONT_BODY, _load_font, _fit_highlight_font_for_box, _wrap_text_to_pixels, _draw_highlighted_lines
    canvas = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    if story_layout and not cover:
        # The spoken ASS captions supply the only text during a daily Reel.
        # Keep this shared layer transparent for every series, even if older
        # callers still supply their internal headlines, badges or credits.
        destination.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(destination)
        return destination
    draw = ImageDraw.Draw(canvas)
    if story_layout:
        # A translucent lower scrim keeps text legible without a separate black panel.
        for y in range(1320, 1920):
            draw.line((0, y, 1080, y), fill=(0, 0, 0, int(205 * (y - 1320) / 600)))
    else:
        draw.rectangle((0, 1320, 1080, 1920), fill=(0, 0, 0, 255))
    label_font = _load_font(FONT_BODY, 25)
    label_width = min(800, int(draw.textlength(label, font=label_font)) + 36)
    # Keep the whole title inside both portrait and square centre-crop previews.
    profile_title = cover and profile_title
    label_y = 420 if profile_title else 180
    draw.rectangle((52, label_y, 52 + label_width, label_y + 52), fill="black" if profile_title else "white")
    draw.text((70, label_y + 11), label, font=label_font, fill="white" if profile_title else "black")
    title_height = 300 if profile_title else (340 if cover else 228)
    font = _fit_highlight_font_for_box(draw, headline, FONT_BODY, 112 if profile_title else (96 if cover else 68), 38,
                                      918, title_height, spacing=1, pad_y=6)
    wrapped = _wrap_text_to_pixels(draw, headline, font, 918)
    from tools.compositor import _highlighted_block_height
    if profile_title:
        if factual_title:
            from tools.tech_history_branding import validate_cover_title
            headline = validate_cover_title(headline)
        else:
            from tools.reel_hook import validate_cover_hook
            headline = validate_cover_hook(headline)
        title_height = 360 if factual_title else 410
        fitted = False
        for limit in ((2, 3) if factual_title else (2,)):
            for size in (range(160, 87, -2) if factual_title else range(192, 119, -2)):
                font = _load_font(FONT_BODY, size)
                wrapped = _wrap_text_to_pixels(draw, headline, font, 918)
                if len(wrapped.splitlines()) <= limit and _highlighted_block_height(draw, wrapped, font, spacing=1, pad_y=6) <= title_height:
                    fitted = True
                    break
            if fitted:
                break
        if not fitted:
            raise ValueError("Cover title cannot fit readable lines; rewrite it")
    if (_highlighted_block_height(draw, wrapped, font, spacing=1, pad_y=6) > title_height
            or any(draw.textlength(line, font=font) > 918 for line in wrapped.splitlines())):
        raise ValueError("Headline does not fit the video safe area; rewrite it, never clip it")
    title_y = (1120 if cover else 270) if story_layout else (1050 if cover else 1080)
    if profile_title:
        title_y = 495
    _draw_highlighted_lines(draw, wrapped, font, x=52, y=title_y,
                            max_width=976, text_fill=(255, 255, 255, 255) if profile_title else (0, 0, 0, 255),
                            highlight_fill=(0, 0, 0, 255) if profile_title else (255, 255, 255, 255),
                            spacing=1, pad_x=18, pad_y=6)
    if profile_title and subtitle:
        subtitle_y = title_y + _highlighted_block_height(draw, wrapped, font, spacing=1, pad_y=6) + 24
        if factual_title:
            # The hook is subordinate and must occupy one line, not compete
            # with the subject title. Never clip or silently remove words.
            for size in range(48, 35, -2):
                sub_font = _load_font(FONT_BODY, size)
                if "\n" not in subtitle and draw.textlength(subtitle, font=sub_font) <= 918:
                    break
            else:
                raise ValueError("Cover subtitle must fit one readable line; rewrite it")
        else:
            sub_font = _fit_highlight_font_for_box(draw, subtitle, FONT_BODY, 54, 42, 918, 145, spacing=1, pad_y=6)
        sub_lines = _wrap_text_to_pixels(draw, subtitle, sub_font, 918)
        if len(sub_lines.splitlines()) > 2 or _highlighted_block_height(draw, sub_lines, sub_font, spacing=1, pad_y=6) > 145:
            raise ValueError("Cover subtitle must fit two readable lines")
        _draw_highlighted_lines(draw, sub_lines, sub_font, x=52, y=subtitle_y, max_width=976,
                                text_fill=(255, 255, 255, 255), highlight_fill=(0, 0, 0, 255),
                                spacing=1, pad_x=18, pad_y=6)
    credit_font = _load_font(FONT_BODY, 23)
    credit = _wrap_text_to_pixels(draw, credit, credit_font, 900)
    draw.multiline_text((60, 1670), credit, font=credit_font, fill=(220, 220, 220, 255), spacing=6)
    draw.text((60, 1775), "CRONISPHERE", font=_load_font(FONT_BODY, 25), fill="white")
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination)
    return destination


def render_photo_cover(photo: Path, headline: str, meta: dict, destination: Path, *, label: str = "CRONISPHERE / THE STORY", credit_on_end_card: bool = False, story_layout: bool = False, profile_title: bool = False, subtitle: str = "", factual_title: bool = False) -> Path:
    from tools.youtube_daily import _cover_resize
    with Image.open(photo) as source:
        if story_layout:
            if profile_title:
                full = cover_photo_canvas(photo)
            else:
                full = ImageOps.fit(source.convert("RGB"), (1080, 1920)).filter(ImageFilter.GaussianBlur(24)).convert("RGBA")
                canvas = ImageOps.contain(source.convert("RGBA"), (1080, 1440))
                full.alpha_composite(canvas, ((1080 - canvas.width) // 2, 180 + (1440 - canvas.height) // 2))
        else:
            canvas = _cover_resize(source.convert("RGB"), (1080, 1320)).convert("RGBA")
            full = Image.new("RGBA", (1080, 1920), "black")
            full.alpha_composite(canvas)
    credit = "" if credit_on_end_card else photo_credit(meta)
    overlay = render_editorial_overlay(headline, label, credit,
                                        destination.with_suffix(".overlay.png"), cover=True, story_layout=story_layout, profile_title=profile_title, subtitle=subtitle, factual_title=factual_title)
    with Image.open(overlay) as layer:
        full.alpha_composite(layer.convert("RGBA"))
    full.convert("RGB").save(destination, "JPEG", quality=95)
    return destination


def visual_credits(output_dir: Path) -> list[str]:
    credits, licenses, seen = [], {}, set()
    def add(provider, author, title, url, remote_id, context, license_name, license_url):
        if url in seen:
            return
        seen.add(url)
        if provider == "Wikimedia Commons" and str(remote_id).isdigit():
            url = "https://commons.wikimedia.org/?curid=" + str(remote_id)
        credits.append(f"{context}: {author} / {provider}. {title}. {url} ({license_name})")
        licenses[license_name] = license_url
    for path in sorted((output_dir / "visuals").glob("*/source.json")):
        m = json.loads(path.read_text())
        add(m["provider"], m["author"], m.get("title", ""), m["source_url"], m.get("remote_id"),
            m["context"], m["license"], m["license_url"])
    video_sources = output_dir / "video_sources.json"
    if video_sources.exists():
        for m in json.loads(video_sources.read_text()):
            if m.get("stock_license_url"):
                add(m.get("stock_provider", ""), m.get("stock_author", ""), m.get("stock_title", ""),
                    m.get("stock_url", ""), m.get("stock_remote_id"), m.get("stock_context", "Footage"),
                    m.get("stock_license", ""), m["stock_license_url"])
    if credits:
        credits.extend(f"{name}: {url}" for name, url in licenses.items())
        credits.append("Edits: footage excerpted; original audio replaced; photos cropped; narration and text added.")
    return credits
