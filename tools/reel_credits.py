"""Readable, pauseable end-card attribution without a caption bibliography.

Four silent seconds of credits follow the complete narration.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw
from tools.reel_runtime import CREDITS_SECONDS

VERSION = "source_end_card_v1"
HOLD_SECONDS = CREDITS_SECONDS
MIN_FONT_SIZE = 32


def _digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(262144), b""):
            digest.update(chunk)
    return digest.hexdigest()


def visual_credit_lines(folder: Path) -> list[str]:
    """Retain CC attribution; group optional stock credits for a readable card.

    Full stock asset URLs remain in source.json/video_sources.json and YouTube's
    description. Pexels/Pixabay licences do not require individual asset credits.
    """
    records = [json.loads(p.read_text()) for p in sorted((folder / "visuals").glob("*/source.json"))]
    video_sources = folder / "video_sources.json"
    if video_sources.exists():
        for meta in json.loads(video_sources.read_text()):
            if meta.get("stock_license_url"):
                records.append({key: meta.get("stock_" + key, "") for key in
                                ("provider", "author", "title", "license", "license_url", "remote_id")}
                               | {"source_url": meta.get("stock_url", "")})
    credits, stock, licenses, seen = [], {}, {}, set()
    for meta in records:
        url = meta.get("source_url", "")
        if not url or not meta.get("license_url"):
            raise ValueError("A visual is missing its source or licence")
        if url in seen:
            continue
        seen.add(url)
        provider = str(meta.get("provider", ""))
        licence_url = meta["license_url"]
        optional_stock = (provider.lower(), licence_url.rstrip("/")) in {
            ("pexels", "https://www.pexels.com/license"),
            ("pixabay", "https://pixabay.com/service/license-summary"),
        }
        if optional_stock:
            stock.setdefault(provider.title(), set()).add(meta.get("author") or provider.title())
        else:
            if not meta.get("author") or not meta.get("license"):
                raise ValueError("A licensed visual is missing its creator or licence name")
            if provider == "Wikimedia Commons" and str(meta.get("remote_id", "")).isdigit():
                url = "https://commons.wikimedia.org/?curid=" + str(meta["remote_id"])
            credits.append(f"{meta.get('title', '')} — {meta['author']} / {provider}\n{url} · {meta['license']}")
        licenses[meta.get("license") or provider] = licence_url
    credits.extend(f"{provider}: {', '.join(sorted(authors))}" for provider, authors in sorted(stock.items()))
    credits.extend(f"{name}: {url}" for name, url in licenses.items())
    if records:
        credits.append("Edits: excerpts/crops; original audio replaced; narration and text added.")
    return credits


def _wrap(draw, text, font, width):
    # Split even long URLs without dropping characters or adding ellipses.
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if draw.textlength(candidate, font=font) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
                line = ""
            for char in word:
                if draw.textlength(line + char, font=font) > width:
                    # Prefer a URL boundary to an orphaned last character.
                    cut = max(line.rfind(sep) for sep in "/?&") + 1
                    if cut > len(line) // 2:
                        lines.append(line[:cut])
                        line = line[cut:]
                    else:
                        lines.append(line)
                        line = ""
                line += char
        if line:
            lines.append(line)
    return lines


def render_end_card(folder: Path, sources: list[str], *, background_photo=None) -> tuple[Path, dict]:
    from tools.compositor import FONT_BODY, _load_font
    source_lines = list(dict.fromkeys(str(s).strip() for s in sources if str(s).strip()))
    if not source_lines:
        raise ValueError("An end card needs an editorial source")
    media_lines = visual_credit_lines(folder)
    entries = source_lines + media_lines
    style_report = {}
    if background_photo is not None:
        from tools.reel_visuals import cover_photo_canvas
        from tools.tech_history_branding import CARD_STYLE
        canvas = cover_photo_canvas(background_photo).convert("RGB")
        style_report = {"style": CARD_STYLE, "background_sha256": _digest(background_photo)}
    else:
        canvas = Image.new("RGB", (1080, 1920), "#f7f5ef")
    draw = ImageDraw.Draw(canvas)
    # Keep clear of the right-hand controls and lower caption overlay.
    width, top, bottom = 860, 420, 1510
    for size in range(40, MIN_FONT_SIZE - 1, -2):
        font = _load_font(FONT_BODY, size)
        if getattr(font, "size", 0) != size:
            raise RuntimeError("Post font unavailable; refusing an unreadably small credits card")
        rows = [_wrap(draw, entry, font, width) for entry in entries]
        height = sum(len(row) * (size + 8) + 16 for row in rows)
        if top + height <= bottom:
            break
    else:
        raise ValueError("Credits do not fit a readable end card; reduce media sources, never omit required attribution")
    def line_text(text, x, y, font, fill):
        if background_photo is not None:
            box = draw.textbbox((x, y), text, font=font)
            draw.rectangle((x - 12, y - 3, box[2] + 12, box[3] + 5), fill="black")
            fill = "white"
        draw.text((x, y), text, font=font, fill=fill)

    line_text("CRONISPHERE / SOURCE NOTES", 72, 195, _load_font(FONT_BODY, 26), "#242424")
    draw.rectangle((60, 255, 955, 345), fill="#111111")
    draw.text((78, 266), "Sources & credits", font=_load_font(FONT_BODY, 58), fill="white")
    y = top
    for row in rows:
        for line in row:
            line_text(line, 72, y, font, "#171717")
            y += size + 8
        y += 16
    draw.line((72, 1548, 932, 1548), fill="white" if background_photo is not None else "#171717", width=2)
    line_text("Visuals illustrative unless labelled archival.", 72, 1570, _load_font(FONT_BODY, 28), "#333333")
    line_text("PAUSE TO READ", 72, 1620, _load_font(FONT_BODY, 28), "#333333")
    path = folder / "source_end_card.png"
    canvas.save(path)
    return path, {"version": VERSION, "sources": source_lines, "entries": entries,
                  "font_size": size, "body_bottom": y, "card_sha256": _digest(path), **style_report}


def apply_end_card(video: Path, folder: Path, sources: list[str], ffmpeg: str, ffprobe: str,
                   *, outro=None, background_photo=None, opening_cover=None, series=None) -> dict:
    from tools.youtube_daily import _media_duration
    if series and outro is not None:
        raise ValueError("Choose the series follow card or a legacy outro, not both")
    card, report = render_end_card(folder, sources, background_photo=background_photo)
    if series:
        from tools.tech_history_branding import render_series_outro
        if background_photo is None or opening_cover is None:
            raise ValueError("Tech Files requires the three-second cover and matching card background")
        series_path, series_report = render_series_outro(folder, series, background_photo)
    hold_seconds = HOLD_SECONDS
    duration = _media_duration(video, ffprobe)
    minimum_content = 3.0 if series else hold_seconds
    if duration < minimum_content:
        raise ValueError("Video is too short for its source end card")
    start = duration
    extra_inputs, extra_seconds, outro_report = [], 0.0, None
    if series:
        extra_seconds = series_report["duration_seconds"]
        report["series_card"] = {**series_report, "start_seconds": duration}
        start = duration + extra_seconds
        extra_inputs = ["-loop", "1", "-i", str(series_path)]
    if outro is not None:
        from tools.tech_history_branding import require_series_outro
        outro_path, metadata = outro
        require_series_outro(metadata)
        if metadata["card_sha256"] != _digest(outro_path):
            raise ValueError("Series ending image does not match its report")
        extra_seconds = metadata["duration_seconds"]
        outro_report = {**metadata, "start_seconds": duration + HOLD_SECONDS}
        extra_inputs = ["-loop", "1", "-i", str(outro_path)]
    tail_seconds = hold_seconds + extra_seconds
    filters = f"[0:v]tpad=stop_mode=clone:stop_duration={tail_seconds}[padded];"
    if opening_cover is not None:
        from tools.tech_history_branding import opening_cover_report
        report["opening_cover"] = opening_cover_report(opening_cover)
        index = 3 if outro_report or series else 2
        extra_inputs += ["-loop", "1", "-i", str(opening_cover)]
        hold = report["opening_cover"]["duration_seconds"]
        # Show the uploaded cover over the first spoken seconds, not a silent
        # pre-roll. Audio and story duration remain unchanged.
        filters += (f"[{index}:v]setsar=1[opening];[padded][opening]overlay=0:0:"
                    f"enable='lt(t,{hold:.6f})':shortest=1[base];")
    else:
        filters += "[padded]null[base];"
    if series:
        filters += (f"[2:v]setsar=1[follow];[base][follow]overlay=0:0:"
                    f"enable='gte(t,{duration:.6f})*lt(t,{start:.6f})':shortest=1[following];")
        base = "following"
    else:
        base = "base"
    filters += (
        f"[1:v]setsar=1[card];[{base}][card]overlay=0:0:enable='gte(t,{start:.6f})':shortest=1[credited];")
    if outro_report:
        filters += ("[2:v]setsar=1[outro];[credited][outro]overlay=0:0:"
                    f"enable='gte(t,{outro_report['start_seconds']:.6f})':shortest=1[finished];"
                    "[finished]format=yuv420p[v];")
    else:
        filters += "[credited]format=yuv420p[v];"
    filters += f"[0:a]apad=pad_dur={tail_seconds}[a]"
    revised = video.with_name(video.stem + ".credited.mp4")
    subprocess.run([ffmpeg, "-y", "-i", str(video), "-loop", "1", "-i", str(card),
        *extra_inputs, "-filter_complex", filters,
        "-map", "[v]", "-map", "[a]", "-t", str(duration + tail_seconds),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
        "-threads", os.getenv("YOUTUBE_FFMPEG_THREADS", "1"), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        str(revised)], check=True, capture_output=True)
    final_duration = _media_duration(revised, ffprobe)
    if abs(final_duration - duration - tail_seconds) > 0.1:
        raise RuntimeError("End-card export failed to preserve the complete credits and closing duration")
    revised.replace(video)
    report.update(placement="after_narration", narration_duration=duration, start_seconds=start, duration_seconds=hold_seconds, video_sha256=_digest(video))
    if series:
        report["opening_frame"] = verify_card_frame(video, opening_cover, ffmpeg, at_seconds=2.9,
            filename="opening_rendered_frame.png")
        report["series_frame"] = verify_card_frame(video, series_path, ffmpeg,
            at_seconds=duration + extra_seconds / 2, filename="follow_rendered_frame.png")
        report["final_frame"] = verify_final_frame(video, card, ffmpeg)
    if outro_report:
        report["outro"] = outro_report
    (folder / "source_end_card.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def require_end_card(video: Path, report: dict) -> None:
    if (not isinstance(report, dict) or report.get("version") != VERSION
            or report.get("video_sha256") != _digest(video)
            or not report.get("sources") or not report.get("entries")
            or report.get("font_size", 0) < MIN_FONT_SIZE
            or report.get("duration_seconds", 0) < HOLD_SECONDS):
        raise ValueError("Missing or stale source end card; regenerate before removing caption credits")


def decoded_final_frame(video: Path, ffmpeg: str) -> Image.Image:
    from io import BytesIO
    # Decode to EOF and overwrite one image: this is the actual last frame,
    # including clips whose last displayed timestamp precedes container duration.
    result = subprocess.run([ffmpeg, "-v", "error", "-threads", "1", "-sseof", "-0.5", "-i", str(video),
        "-an", "-update", "1", "-f", "image2", "-c:v", "png", "-threads", "1", "pipe:1"],
        check=True, capture_output=True)
    # image2 over a pipe emits consecutive PNGs; select the last complete PNG.
    payload = result.stdout
    start = payload.rfind(b"\x89PNG\r\n\x1a\n")
    return Image.open(BytesIO(payload[start:])).convert("RGB")


def decoded_frame(video: Path, ffmpeg: str, at_seconds: float) -> Image.Image:
    from io import BytesIO
    result = subprocess.run([ffmpeg, "-v", "error", "-threads", "1", "-ss", str(at_seconds), "-i", str(video),
        "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-threads", "1", "pipe:1"],
        check=True, capture_output=True)
    return Image.open(BytesIO(result.stdout)).convert("RGB")


def verify_card_frame(video: Path, expected: Path, ffmpeg: str, *, at_seconds=None,
                      filename="final_rendered_frame.png") -> dict:
    from PIL import ImageChops, ImageStat
    actual = decoded_final_frame(video, ffmpeg) if at_seconds is None else decoded_frame(video, ffmpeg, at_seconds)
    with Image.open(expected) as reference:
        if actual.size != reference.size:
            raise RuntimeError("Rendered card frame has the wrong dimensions")
        difference = sum(ImageStat.Stat(ImageChops.difference(actual, reference.convert("RGB"))).mean) / 3
    if difference > 8:
        raise RuntimeError("Rendered frame does not match the expected card")
    actual.save(video.parent / filename)
    return {"passed": True, "mean_pixel_error": difference, "at_seconds": at_seconds,
            "card_sha256": _digest(expected),
            "pixel_sha256": hashlib.sha256(actual.tobytes()).hexdigest(), "video_sha256": _digest(video)}


def verify_final_frame(video: Path, expected: Path, ffmpeg: str) -> dict:
    return verify_card_frame(video, expected, ffmpeg)


def require_card_frame(video: Path, frame: dict, ffmpeg: str, *, at_seconds, expected: Path):
    if (frame.get("passed") is not True or frame.get("video_sha256") != _digest(video)
            or frame.get("at_seconds") != at_seconds
            or not isinstance(frame.get("mean_pixel_error"), (int, float))
            or not 0 <= frame["mean_pixel_error"] <= 8
            or frame.get("card_sha256") != _digest(expected)):
        raise ValueError("Missing or stale rendered cover/follow-card verification")
    from PIL import ImageChops, ImageStat
    actual = decoded_final_frame(video, ffmpeg) if at_seconds is None else decoded_frame(video, ffmpeg, at_seconds)
    with Image.open(expected) as reference:
        if actual.size != reference.size:
            raise ValueError("Rendered card dimensions do not match")
        difference = sum(ImageStat.Stat(ImageChops.difference(actual, reference.convert("RGB"))).mean) / 3
    if difference > 8:
        raise ValueError("Rendered frame does not match the uploaded card")


def require_final_frame(video: Path, report: dict, ffmpeg: str):
    try:
        require_card_frame(video, report.get("final_frame", {}), ffmpeg, at_seconds=None,
                           expected=video.parent / "source_end_card.png")
    except ValueError as exc:
        raise ValueError("Missing or stale final rendered credits-frame verification") from exc
