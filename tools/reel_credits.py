"""Readable, pauseable end-card attribution without a caption bibliography.

Four silent seconds of credits follow the complete narration.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat
from tools.reel_runtime import CREDITS_SECONDS

VERSION = "series_end_card_v2"
HOLD_SECONDS = CREDITS_SECONDS
MIN_FONT_SIZE = 18
WHITE_FOLLOW_SECONDS = 2.5
WHITE_FOLLOW_VERSION = "white_full_screen_v1"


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




def require_white_follow_capability(capabilities):
    if capabilities.get("white_follow_version") != WHITE_FOLLOW_VERSION:
        raise ValueError("Receiver does not support the full-screen White follow card")

def white_follow_frame(series, sources):
    """One portrait frame with the follow prompt and compact source credits."""
    from tools import brand
    from tools.tech_history_branding import HANDLE

    if series not in {"Daily Brief", "Tech Files"}:
        raise ValueError("Unknown White reel series")
    image = Image.new("RGB", (1080, 1920), "#f8faff")
    draw = ImageDraw.Draw(image)
    ink, accent = "#101D30", "#174ADC"
    draw.rounded_rectangle((448, 623, 632, 630), radius=3, fill=accent)
    draw.text((540, 682), "CRONISPHERE", font=brand.font(39, heavy=True), fill=accent, anchor="mt")
    draw.text((540, 782), series.upper(), font=brand.font(113, heavy=True), fill=ink, anchor="mt")
    draw.rounded_rectangle((132, 979, 948, 1104), radius=62, fill=ink)
    draw.text((540, 1042), f"follow {HANDLE}", font=brand.font(53), fill="white", anchor="mm")
    draw.text((540, 1160), "New story every day", font=brand.font(37), fill=ink, anchor="mt")
    publishers = list(dict.fromkeys(source.split(" / ", 1)[0] for source in sources))
    credit = "Sources: " + " · ".join(publishers)
    font = brand.font(25)
    if font.getlength(credit) > 920:
        credit = f"Sources: {len(publishers)} verified publishers"
    draw.text((540, 1515), credit, font=font, fill=ink, anchor="mt")
    draw.text((540, 1560), "Reporting and footage credits in caption", font=font, fill=ink, anchor="mt")
    return image


def require_white_follow(video, end, series, ffmpeg):
    """Check both artifact fields and the final decoded frame against the actual series design."""
    expected = white_follow_frame(series, end["sources"])
    if end.get("white_follow") != {"version": WHITE_FOLLOW_VERSION, "series": series}:
        raise ValueError("White follow card names the wrong series")
    for name in ("source_end_card.png", "series_end_card.png"):
        path = video.parent / name
        with Image.open(path) as rendered:
            title = (100, 755, 980, 938)
            if rendered.size != expected.size:
                raise ValueError("White follow card must fill the portrait frame")
            delta = ImageChops.difference(rendered.convert("RGB"), expected)
            if max(ImageStat.Stat(delta).mean) > .8 or max(ImageStat.Stat(delta.crop(title)).mean) > 2:
                raise ValueError("White follow card pixels differ from the expected series")
        if _digest(path) != end["card_sha256"]:
            raise ValueError("White follow card changed")
    frame = video.parent / "series_end_card.png"
    verify_card_frame(video, frame, ffmpeg, at_seconds=end["start_seconds"] + .12,
                      filename="follow_rendered_frame.png")
    verify_card_frame(video, frame, ffmpeg)

def render_end_card(folder: Path, sources: list[str], *, background_photo=None, series="Daily Brief", subject_box=None, placement=None, private_archive_credits=()) -> tuple[Path, dict]:
    from tools import brand
    entries = list(dict.fromkeys(str(s).strip() for s in sources if str(s).strip()))
    if not entries:
        raise ValueError("An end card needs a verified editorial source")
    media = visual_credit_lines(folder)
    media.extend(private_archive_credits)
    if sum(len(line) for line in media if not line.startswith(("Pexels", "Pixabay", "Edits:"))) > 1500:
        raise ValueError("Required attribution is too long for the complete caption; revise media selection")
    publishers = [re.sub(r"^Historical source: ", "", entry.split("\n")[0]).split(" / ")[0] for entry in entries]
    providers = {"Pexels" if "Pexels" in line else "Pixabay" if "Pixabay" in line else "CC footage"
                 for line in media if line not in private_archive_credits and not line.startswith("Edits:")}
    if private_archive_credits:
        # The first bound credit names footage; the second names the still.
        # Do not silently credit every archive to TIROS's NOAA source.
        footage_credit = private_archive_credits[0].partition(": ")[2].split("\n", 1)[0]
        if not footage_credit:
            raise ValueError("A private archive needs a verified footage credit")
        providers.add(footage_credit)
    providers = sorted(providers)
    footer = "Source: " + "; ".join(publishers) + (" · Footage: " + ", ".join(providers) if providers else "")
    # One footer line; full publisher names and required licence credits remain
    # in the caption/record even when several long newsroom names are involved.
    if brand.font(18, heavy=True).getlength(footer) > 924:
        footer = f"Sources: {len(publishers)} verified publishers · Footage: licensed video · Details in caption"
    archive_style = {"private_archive": True} if private_archive_credits else {}
    card = brand.render_end(folder / "source_end_card.png", series, footer, photo=background_photo,
                            subject_box=subject_box, placement=placement, **archive_style)
    return card, {"version": VERSION, "sources": entries, "entries": entries + media,
        "caption_credits": [line for line in media if not line.startswith(("Pexels", "Pixabay", "Edits:"))],
        "font_size": 18, "body_bottom": 1690, "card_sha256": _digest(card),
        "style": brand.VERSION, "brand": brand.manifest(card),
        "background_sha256": _digest(background_photo) if background_photo else ""}


def apply_end_card(video: Path, folder: Path, sources: list[str], ffmpeg: str, ffprobe: str,
                   *, outro=None, background_photo=None, opening_cover=None, series=None, current_layout=None,
                   white_follow=None, private_archive_credits=()) -> dict:
    from tools.youtube_daily import _media_duration
    from tools import brand
    from tools import brand_current as current
    from tools.reel_opening import VIDEO_ENCODE
    if private_archive_credits and (series != "Tech Origins" or white_follow or current_layout or not opening_cover):
        raise ValueError("Private archive credits require the scoped Origins preview")
    if white_follow and (series or outro is not None or opening_cover is not None or current_layout):
        raise ValueError("White follow is the single full-screen closing card")
    if series and outro is not None:
        raise ValueError("Choose the series follow card or a legacy outro, not both")
    subject_box, placement = None, None
    if not current_layout and opening_cover is not None and Path(opening_cover).with_suffix(".brand.json").exists():
        opening_brand = brand.manifest(opening_cover)
        subject_box = (opening_brand.get("photo") or {}).get("subject_box")
        placement = opening_brand.get("placement")
    if current_layout:
        from tools.tech_history_branding import outro_copy
        card = folder / "source_end_card.png"
        receipts, rows = current.render_receipts(current_layout)
        current.save_card(receipts, card, current_layout, rows, kind="series_end")
        series_path = folder / "series_end_card.png"
        shutil.copyfile(card, series_path)
        entries = list(dict.fromkeys(sources))
        media = visual_credit_lines(folder)
        hold_seconds = current.RECEIPTS_SECONDS
        report = {"version": VERSION, "sources": entries, "entries": entries + media, "style": brand.CURRENT_THING,
                  "caption_credits": [line for line in media if not line.startswith(("Pexels", "Pixabay", "Edits:"))],
                  "font_size": min(row["size"] for row in rows), "card_sha256": _digest(card),
                  "background_sha256": _digest(background_photo),
                  "brand": brand.manifest(card)}
        series_report = {**outro_copy(series), "style": brand.CURRENT_THING, "duration_seconds": hold_seconds,
                         "card_sha256": _digest(card), "background_sha256": _digest(background_photo)}
    elif white_follow:
        entries = list(dict.fromkeys(sources))
        card = folder / "source_end_card.png"
        white_follow_frame(white_follow, entries).save(card)
        shutil.copyfile(card, folder / "series_end_card.png")
        hold_seconds = WHITE_FOLLOW_SECONDS
        report = {"version": VERSION, "sources": entries, "entries": entries, "caption_credits": [],
                  "font_size": 25, "card_sha256": _digest(card),
                  "white_follow": {"version": WHITE_FOLLOW_VERSION, "series": white_follow}}
    else:
        card, report = render_end_card(folder, sources, background_photo=background_photo,
                                       series=series or "Daily Brief", subject_box=subject_box, placement=placement,
                                       private_archive_credits=private_archive_credits)
        if series:
            from tools.tech_history_branding import render_series_outro
            if background_photo is None or opening_cover is None:
                raise ValueError("Tech Files requires the opening cover and matching card background")
            archive_style = {"private_archive": True} if private_archive_credits else {}
            series_path, series_report = render_series_outro(folder, series, background_photo,
                footer=report["brand"]["footer"], subject_box=subject_box, placement=placement, **archive_style)
            shutil.copyfile(card, series_path)
            series_report["card_sha256"] = _digest(card)
        hold_seconds = HOLD_SECONDS
    duration = _media_duration(video, ffprobe)
    minimum_content = 3.0 if series else hold_seconds
    if duration < minimum_content:
        raise ValueError("Video is too short for its source end card")
    from tools.reel_runtime import OPENING_SECONDS
    intro_seconds = OPENING_SECONDS if opening_cover is not None else 0.0
    body_end = duration + intro_seconds
    start = body_end
    extra_inputs, extra_seconds, outro_report = [], 0.0, None
    if series:
        report["series_card"] = {**series_report, "start_seconds": body_end}
        if not current_layout:
            extra_seconds = series_report["duration_seconds"]
            start = body_end + extra_seconds
            extra_inputs = ["-loop", "1", "-i", str(series_path)]
    if outro is not None:
        from tools.tech_history_branding import require_series_outro
        outro_path, metadata = outro
        require_series_outro(metadata)
        if metadata["card_sha256"] != _digest(outro_path):
            raise ValueError("Series ending image does not match its report")
        extra_seconds = metadata["duration_seconds"]
        outro_report = {**metadata, "start_seconds": body_end + HOLD_SECONDS}
        extra_inputs = ["-loop", "1", "-i", str(outro_path)]
    tail_seconds = hold_seconds + extra_seconds
    # Keep a defined frame rate after setpts: tpad needs it to convert seconds to frames.
    filters = (f"[0:v]setpts=PTS-STARTPTS,fps=30,tpad=start_mode=clone:start_duration={intro_seconds}:"
               f"stop_mode=clone:stop_duration={tail_seconds}[padded];")
    if current_layout:
        from tools.reel_opening import current_motion, current_overlay
        title_track, hud, report["opening_title"] = current_motion(current_layout, folder, ffmpeg)
        extra_inputs += ["-i", str(title_track), "-loop", "1", "-i", str(hud)]
        filters += current_overlay("padded", "2:v", "intro")
        filters += "[3:v]setsar=1[hud];[intro][hud]overlay=0:0:enable='gte(t,3)'[base];"
    elif opening_cover is not None:
        from tools.tech_history_branding import opening_cover_report
        from tools.reel_opening import render_title, DURATION
        report["opening_cover"] = opening_cover_report(opening_cover)
        index = 3 if outro_report or series else 2
        title = " ".join(t["text"] for t in opening_brand["text"] if t.get("highlight"))
        title_path = render_title(title, folder / "opening_title.png")
        report["opening_title"] = {"text": title, "duration_seconds": DURATION, "sha256": _digest(title_path)}
        extra_inputs += ["-loop", "1", "-i", str(title_path)]
        hold = DURATION
        # The separate cover remains unchanged; only the title strip overlays
        # the first moving footage. Narration starts with the body.
        filters += (f"[{index}:v]setsar=1[opening];[padded][opening]overlay=0:0:"
                    f"enable='lt(t,{hold:.6f})':shortest=1[base];")
    else:
        filters += "[padded]null[base];"
    if series and not current_layout:
        filters += (f"[2:v]setsar=1[follow];[base][follow]overlay=0:0:"
                    f"enable='gte(t,{body_end:.6f})*lt(t,{start:.6f})':shortest=1[following];")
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
    filters += (f"[0:a]asetpts=PTS-STARTPTS,adelay={round(intro_seconds * 1000)}:all=1,"
                f"apad=pad_dur={tail_seconds}[a]")
    revised = video.with_name(video.stem + ".credited.mp4")
    # The body has fixed portrait geometry, but concatenated stock scenes can
    # change colour metadata. Reinitializing here resets STARTPTS and tpad at
    # each boundary, shortening the story and reapplying its opening/ending.
    # Preserve the filter timeline across those frame-property changes.
    subprocess.run([ffmpeg, "-y", "-reinit_filter:v", "0", "-i", str(video), "-loop", "1", "-i", str(card),
        *extra_inputs, "-filter_complex", filters,
        "-map", "[v]", "-map", "[a]", "-t", str(body_end + tail_seconds),
        *VIDEO_ENCODE,
        "-threads", os.getenv("YOUTUBE_FFMPEG_THREADS", "1"), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        str(revised)], check=True, capture_output=True)
    final_duration = _media_duration(revised, ffprobe)
    if abs(final_duration - body_end - tail_seconds) > 0.1:
        raise RuntimeError("End-card export failed to preserve the complete credits and closing duration: "
                           f"expected {body_end + tail_seconds:.3f}s, measured {final_duration:.3f}s "
                           f"(body {duration:.3f}s, opening {intro_seconds:.3f}s, ending {tail_seconds:.3f}s)")
    revised.replace(video)
    if current_layout:
        from tools.tech_history_branding import opening_cover_report
        from tools.reel_opening import save_current_cover
        save_current_cover(current_layout, folder, video, opening_cover, ffmpeg)
        report["opening_cover"] = opening_cover_report(opening_cover)
    report.update(placement="after_narration", narration_duration=duration, start_seconds=start, duration_seconds=hold_seconds, video_sha256=_digest(video))
    if series:
        from tools.tech_history_branding import opening_frame_time
        report["opening_frame"] = {"version": "motion_title_v1"}
        report["series_frame"] = verify_card_frame(video, series_path, ffmpeg,
            at_seconds=body_end + series_report["duration_seconds"] / 2, filename="follow_rendered_frame.png")
        report["final_frame"] = verify_final_frame(video, card, ffmpeg)
    if outro_report:
        report["outro"] = outro_report
    (folder / "source_end_card.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def require_end_card(video: Path, report: dict, *, allow_white=False) -> None:
    from tools.brand import CURRENT_THING
    from tools.brand_current import RECEIPTS_SECONDS
    current = isinstance(report, dict) and report.get("style") == CURRENT_THING
    white = report.get("white_follow") if isinstance(report, dict) else None
    if white is not None:
        from tools.white_story import FORMAT, HISTORY_SERIES
        valid = isinstance(white, dict) and (
            white.get("version") == WHITE_FOLLOW_VERSION and white.get("series") in {"Daily Brief", "Tech Files"}
            or white.get("version") == FORMAT and white.get("series") in {"Daily Brief", "Tech Files", "After the Close", "Tech, Drawn"} | HISTORY_SERIES)
        if (not allow_white or not valid
                or report.get("duration_seconds") != WHITE_FOLLOW_SECONDS
                or any(report.get(key) for key in ("series_card", "outro", "opening_cover", "style"))):
            raise ValueError("Invalid full-screen White follow timing or layout")
    if (not isinstance(report, dict) or report.get("version") != VERSION
            or report.get("video_sha256") != _digest(video)
            or not report.get("sources") or not report.get("entries")
            or report.get("font_size", 0) < MIN_FONT_SIZE
            or (report.get("duration_seconds") != RECEIPTS_SECONDS if current
                else white is None and report.get("duration_seconds", 0) < HOLD_SECONDS)):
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
