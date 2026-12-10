"""Render sentence-timed Tech Files cards from licensed, selected inputs."""
import hashlib
import math
from pathlib import Path
import random
import subprocess

from PIL import Image, ImageDraw, ImageOps

from tools import brand, brand_current

SIZE = (1080, 1920)
FPS = 30
STRIP = (64, 756, 1016, 1372)
FOOTAGE_LABEL = "ILLUSTRATIVE FOOTAGE"
PAINTING_LABEL = "PUBLIC-DOMAIN PAINTING · DECORATION"
# The curated art catalogue also contains prints, photos and sculptures.
PAINTING_IDS = {"met_11334", "met_856163"}
ALLOWED_LICENSES = {"pexels": ("www.pexels.com", "pexels.com"),
                    "pixabay": ("pixabay.com", "www.pixabay.com"),
                    "commons": ("commons.wikimedia.org",), "wikimedia commons": ("commons.wikimedia.org",)}


def encoder(*args):
    program, *options = args
    subprocess.run([program, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, options)],
                   check=True, capture_output=True)


def require_stock(path, meta):
    from urllib.parse import urlsplit

    from tools.reel_visuals import reusable_license

    provider = str(meta.get("stock_provider", "")).casefold()
    url = urlsplit(meta.get("stock_url") or "")
    licence = urlsplit(meta.get("stock_license_url") or "")
    if (path.is_symlink() or not path.is_file() or provider not in ALLOWED_LICENSES
            or url.scheme != "https" or url.hostname not in ALLOWED_LICENSES[provider]
            or not meta.get("stock_author")
            or not meta.get("stock_license")):
        raise ValueError("Card media must be licensed stock with source and author")
    if provider == "pexels":
        allowed = licence.scheme == "https" and licence.hostname in ALLOWED_LICENSES[provider] and licence.path.rstrip("/") == "/license"
    elif provider == "pixabay":
        allowed = licence.scheme == "https" and licence.hostname in ALLOWED_LICENSES[provider] and licence.path.rstrip("/") == "/service/license-summary"
    else:
        allowed = reusable_license(meta["stock_license_url"])
    if not allowed:
        raise ValueError("Card media uses an unknown stock licence URL")


def _fit_headline(canvas, copy, style):
    draw = ImageDraw.Draw(canvas)
    for point in range(74 if style == "tabloid" else 70, 41, -2):
        font = brand.current_font("condensed", point) if style == "tabloid" else brand.font(point)
        lines = []
        for row in copy.splitlines():
            if row.strip():
                try:
                    lines.extend(brand.wrap(draw, row.strip(), font, 944))
                except ValueError:
                    break
        else:
            if 1 <= len(lines) <= 3:
                break
    else:
        raise ValueError("Card text exceeds its three-line display area")
    for index, line in enumerate(lines):
        draw.text((68, 313 + index * (point + 12)), line, font=font, fill="#111111", anchor="lt")


def _panel_record(box, id_, rng, angle=0):
    x, y, r, b = box
    return {"id": id_, "box": list(box), "angle": angle, "border": rng.randint(8, 16),
            "tape": [rng.choice(("tl", "tr", "bl", "br"))], "crop": [50, 50],
            "pin": [(x + r) // 2, (y + b) // 2]}


def _painting(script, index):
    art = [asset for asset in brand_current.library().values()
           if asset["kind"] == "art" and asset["id"] in PAINTING_IDS]
    tags = set(brand_current.editorial_tags(script["title"], script["narration"]))
    matches = sorted([asset for asset in art if tags.intersection(asset["tags"])], key=lambda a: a["id"])
    pool = matches or sorted(art, key=lambda a: a["id"])
    seed = int(hashlib.sha256(script["title"].encode()).hexdigest(), 16)
    return pool[(seed + index) % len(pool)]


def _frame(ffmpeg, path, stamp, output):
    encoder(ffmpeg, "-ss", stamp, "-i", path, "-map", "0:v:0", "-frames:v", 1, "-threads", 1, output)


def _boxes(count):
    x, y, r, b = STRIP
    gap = 12
    width = r - x
    widths = [int(width * .58), width - int(width * .58) - gap] if count == 2 else (
        [int(width * .50), int(width * .25) - gap, width - int(width * .50) - int(width * .25) - gap])
    boxes = []
    for w in widths:
        boxes.append((x, y, x + w, b))
        x += w + gap
    return boxes


def _layout(script, card, media, frames, style, folder, index, source_line):
    canvas = Image.new("RGBA", SIZE, "#ffffff" if style == "plain" else brand_current.PALETTE["newsprint"])
    draw = ImageDraw.Draw(canvas)
    mini = brand.font(29)
    label = brand.font(22)
    draw.text((68, 175), "CRONISPHERE", font=mini, fill="#4A4A4A", anchor="lt")
    draw.text((1012, 175), "TECH FILES", font=mini, fill="#4A4A4A", anchor="rt")
    if card["kind"] == "meme":
        draw.text((68, 265), "PARODY · FICTIONAL DIALOGUE", font=label, fill="#444444", anchor="lt")
    _fit_headline(canvas, card["text"], style)
    draw.text((68, 1810), source_line, font=label, fill="#4A4A4A", anchor="lt")
    draw.text((68, 1844), "PRIVATE PREVIEW", font=label, fill="#4A4A4A", anchor="lt")
    boxes = _boxes(len(media))
    seed = int(hashlib.sha256(f"{script['title']}|{script['date']}|{index}".encode()).hexdigest(), 16)
    rng = random.Random(seed)
    motion_box, painting = None, None
    if style == "tabloid":
        panels = []
        assets = {}
        for i, (box, (_, meta), photo) in enumerate(zip(boxes, media, frames)):
            asset = brand_current.photo_asset(photo, meta, i)
            assets[asset["id"]] = asset
            panel = _panel_record(box, asset["id"], rng, 0 if i == 0 else rng.choice((-3, 0, 3)))
            panels.append(panel)
            brand_current._panel(canvas, panel, assets, folder, "combine_collage", i)
        brand_current.draw_string(canvas, panels, brand_current._string(rng, panels, None))
        inset = 15 + panels[0]["border"] + 6
        x, y, r, b = boxes[0]
        motion_box = (x + inset, y + inset, r - inset, b - inset)
        art = _painting(script, index)
        art_file = folder / f"card-{index:02d}-painting.png"
        decorative = Image.new("RGBA", (384, 276))
        art_panel = _panel_record((0, 0, 384, 276), art["id"], rng, rng.choice((-3, 0, 3)))
        art_panel["palette"] = "original"
        brand_current._panel(decorative, art_panel, {art["id"]: art}, folder, "combine_collage", 0)
        decorative.save(art_file)
        draw.text((490, 1510), PAINTING_LABEL, font=label, fill="#623226", anchor="lt")
        draw.text((490, 1546), art["artist"][:40], font=label, fill="#623226", anchor="lt")
        painting = {"path": art_file, "id": art["id"], "artist": art["artist"], "title": art["title"],
                    "license": art["license"], "source_url": art["source_url"], "role": "decoration"}
    else:
        for box, photo in zip(boxes, frames):
            with Image.open(photo) as pic:
                canvas.paste(ImageOps.fit(pic.convert("RGB"), (box[2]-box[0], box[3]-box[1])), box[:2])
        motion_box = boxes[0]
    for x, _, r, bottom in boxes:
        tag = label if r - x >= 330 else brand.font(14)
        draw.text((x + 3, bottom + 10), FOOTAGE_LABEL, font=tag, fill="#4A4A4A", anchor="lt")
    # The label is outside the motion box. Keep the center pin and white frame
    # on the stationary panels without covering the footage in the motion pane.
    return canvas, motion_box, painting


def render_card_segments(script, scenes, words, plans, folder, ffmpeg, ffprobe):
    """Encode a muted segment for every card. The caller muxes one voice track."""
    from tools.evening_render import source_credits
    from tools.news_card_plan import style_name
    from tools.youtube_daily import _media_duration

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cards = script["cards"]
    if len(cards) != len(scenes) or len(plans) != len(cards) or not words:
        raise ValueError("Every card needs a timed interval and media plan")
    style = style_name(script.get("card_style"))
    source_line = "Sources · " + "  /  ".join(dict.fromkeys(line.split(" / ", 1)[0] for line in source_credits(script["sources"])))
    parts, report = [], []
    for index, (card, timing, media) in enumerate(zip(cards, scenes, plans)):
        seconds = timing["end"] - timing["start"]
        if not math.isfinite(seconds) or seconds <= 0 or not 2 <= len(media) <= 3:
            raise ValueError("Every card needs positive duration and two or three licensed panels")
        frames = []
        for panel, (path, meta) in enumerate(media):
            require_stock(path, meta)
            duration = _media_duration(path, ffprobe)
            if duration < .2:
                raise ValueError("Card footage is too short")
            frame = folder / f"card-{index:02d}-panel-{panel}.jpg"
            reference = meta.get("reference_still") if panel > 0 or card["kind"] == "meme" else None
            if reference:
                with Image.open(reference) as photo:
                    photo.convert("RGB").save(frame, "JPEG", quality=96)
            else:
                _frame(ffmpeg, path, min(1.0, duration / 2), frame)
            frames.append(frame)
        plate, motion, painting = _layout(script, card, media, frames, style, folder, index, source_line)
        plate_path = folder / f"card-{index:02d}.png"
        plate.save(plate_path)
        part = folder / f"card-{index:02d}.mp4"
        inputs = ["-loop", "1", "-framerate", FPS, "-i", plate_path]
        filters = []
        base = "0:v"
        if card["kind"] != "meme":
            x, y, r, b = motion
            width, height = (r - x) // 2 * 2, (b - y) // 2 * 2
            inputs += ["-stream_loop", "-1", "-i", media[0][0]]
            filters += [f"[1:v]fps={FPS},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1[panel]",
                        f"[0:v][panel]overlay={x}:{y}[strip]"]
            base = "strip"
        if painting:
            art_index = inputs.count("-i")
            inputs += ["-loop", "1", "-framerate", FPS, "-i", painting["path"]]
            filters.append(f"[{base}][{art_index}:v]overlay=x='76+12*sin(t*2)':y=1433[collage]")
            base = "collage"
        if filters:
            inputs += ["-filter_complex_threads", "1", "-filter_complex", ";".join(filters), "-map", f"[{base}]"]
        else:
            inputs += ["-map", "0:v:0"]
        frames_count = round(timing["end"] * FPS) - round(timing["start"] * FPS)
        if frames_count < 1:
            raise ValueError("A card is shorter than one encoded frame")
        encoder(ffmpeg, *inputs, "-an", "-frames:v", frames_count, "-r", FPS, "-c:v", "libx264",
                "-preset", "ultrafast", "-threads", "2", "-crf", "19", "-pix_fmt", "yuv420p", part)
        report.append({"kind": card["kind"], "text": card["text"], "start": timing["start"], "end": timing["end"],
                       "frames": frames_count, "motion": card["kind"] != "meme",
                       "motion_box": motion if card["kind"] != "meme" else None,
                       "media": [{"url": meta["stock_url"], "label": FOOTAGE_LABEL} for _, meta in media],
                       "painting": {key: value for key, value in painting.items() if key != "path"} if painting else None})
        parts.append(part)
    from tools.evening_render import dump
    dump(folder / "card_plan.json", report)
    return parts
