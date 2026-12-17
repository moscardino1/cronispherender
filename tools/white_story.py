"""Moving White presentation for the three scheduled news and explainer Reels."""
from __future__ import annotations

from functools import lru_cache
import math
import os
from pathlib import Path
import re
import shutil
import subprocess

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from tools import brand, white_spoken, white_story_meme
from tools.news_card_render import encoder
from tools.reel_credits import decoded_frame, decoded_final_frame

FORMAT = "white_story_v1"
ROOT = Path(__file__).resolve().parents[1]
SIZE = (1080, 1920)
HEADLINE_BOX = (72, 875, 1000, 1180)
HOLD = 2.5
BLUE, INK, CREAM, PINK, YELLOW = "#2346db", "#101d30", "#fff5db", "#ff9ecc", "#fae261"
EDITIONS_BY_SLOT = {"tech_files": {"tech_files"}, "hot": {"daily_news"},
                    "news": {"daily_news", "after_close"}}
MEME_FRAMES = 81
MEME_LABEL_BOX = (75, 566, 340, 642)
MEME_ART_BOX = (75, 651, 961, 1175)
MEME_COPY_BOX = (75, 1187, 961, 1367)
NARRATED_LABEL_BOX = (75, 490, 340, 566)
NARRATED_ART_BOX = (75, 580, 896, 1220)
NARRATED_COPY_BOX = (75, 1232, 896, 1392)
MEME_PAUSE_FRAMES = 21
UNITS = r"seconds?|minutes?|hours?|days?|million|billion|points?|Gamerscore"
NUMBER_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty")
FIGURE = re.compile(rf"\b(?:\d+(?:[.,]\d+)*|{'|'.join(NUMBER_WORDS)})(?:\s*%|\s+(?:{UNITS})\b)", re.I)


def eligible(slot, edition):
    return edition in EDITIONS_BY_SLOT.get(slot, ())


def scheduled(slot, edition, *, publish, override):
    return (os.getenv("SCHEDULED_WHITE_STORY") == "1" and publish and not override
            and eligible(slot, edition))


@lru_cache(maxsize=192)
def font(size, *, cover=False, bold=True):
    file = "assets/white-story/BricolageGrotesque.ttf" if cover else (
        "assets/white-story/IBMPlexMono-Bold.ttf" if bold else "assets/brand-v4/mono.ttf")
    face = ImageFont.truetype(str(ROOT / file), size)
    if cover:
        face.set_variation_by_name("ExtraBold")
    return face


HYPHENS = str.maketrans({chr(codepoint): "-" for codepoint in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)})


@lru_cache(maxsize=2048)
def has_glyph(char, *, cover=False, bold=True):
    face = font(48, cover=cover, bold=bold)
    glyph = face.getmask(char)
    missing = face.getmask(chr(0x10FFFF))
    return glyph.size != missing.size or bytes(glyph) != bytes(missing)


def display_text(text, *, cover=False, bold=True):
    text = text.translate(HYPHENS)
    for char in set(text):
        if not char.isspace() and not has_glyph(char, cover=cover, bold=bold):
            raise ValueError(f"White Story font cannot render U+{ord(char):04X}")
    return text


def card(image, text, box, *, background=INK, ink=CREAM, size=75, cover=False):
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = box
    text = display_text(text, cover=cover)
    for point in range(size, 21, -2):
        face = font(point, cover=cover)
        try:
            lines = brand.wrap(draw, text, face, right - x - 48)
        except ValueError:
            continue
        line_height = point + 14
        if len(lines) * line_height <= bottom - y - 24:
            break
    else:
        raise ValueError("White Story copy cannot fit its panel")
    draw.rounded_rectangle(box, 10, fill=background)
    top = y + (bottom - y - len(lines) * line_height) // 2
    for line in lines:
        draw.text((x + 24, top), line, font=face, fill=ink, anchor="lt")
        top += line_height


def headline_plate(headline, *, cover=False):
    image = Image.new("RGBA", SIZE)
    card(image, "CRONISPHERE", (72, 255, 505, 330), background=BLUE, size=40)
    card(image, headline, HEADLINE_BOX, cover=cover, size=96)
    card(image, "ILLUSTRATIVE FOOTAGE", (72, 1330, 500, 1402), background=YELLOW, ink=INK, size=28)
    return image


def caption_plate(text=None):
    if not text:
        return Image.new("RGBA", white_spoken.SIZE)
    text = display_text(text, bold=False)
    width, height = white_spoken.SIZE
    image = Image.new("RGB", (width, height), INK)
    draw = ImageDraw.Draw(image)
    for point in (44, 41, 38, 35):
        face = font(point, bold=False)
        try:
            lines = brand.wrap(draw, text, face, width - 32)
        except ValueError:
            continue
        if len(lines) <= 2:
            break
    else:
        raise ValueError("White Story caption cannot fit two lines")
    spacing = point + 9
    top = (height - spacing * len(lines)) // 2
    for line in lines:
        draw.text((width // 2, top), line, font=face, fill="white", anchor="mt")
        top += spacing
    return image.convert("RGBA")


def follow_plate(series, publishers):
    image = Image.new("RGBA", SIZE, (21, 45, 199, 151))
    draw = ImageDraw.Draw(image)
    for radius in (410, 480, 550):
        draw.ellipse((790 - radius, 770 - radius, 790 + radius, 770 + radius),
                     outline=(255, 156, 209, 165), width=3)
    card(image, series.upper(), (72, 545, 983, 663), background=BLUE, size=49)
    card(image, "CRONISPHERE", (72, 695, 1002, 930), size=119)
    card(image, "FOLLOW", (72, 988, 300, 1066), background=PINK, ink=INK, size=37)
    card(image, "@cronispherenews", (72, 1075, 1002, 1220), background=YELLOW, ink=INK, size=77)
    card(image, " / ".join(publishers), (72, 1340, 998, 1455), size=28)
    return image


def plan_meme(script, duration):
    angle, asset_id, punchline = white_story_meme.select(script)
    asset, _, digest = white_story_meme.asset_for(asset_id, ROOT)
    end = round(duration * white_spoken.FPS)
    start = end - MEME_FRAMES
    if start < 1:
        white_story_meme.fail("insufficient_body_for_opening_and_meme")
    return {"version": white_story_meme.VERSION, "angle": angle, "art": asset_id, "art_sha256": digest,
            "punchline": punchline, "focal_point": asset["focal_point"], "start_frame": start, "end_frame": end}


def narrated_plan(script, words):
    from tools.tech_video_editor import digest
    from tools.video_briefing import normalized

    bundle = white_story_meme.narrated_bundle(script, ROOT)
    body = white_story_meme.body_script(script, bundle)
    body_length = len(normalized(body["narration"]))
    consumed = 0
    for split, word in enumerate(words, 1):
        consumed += len(normalized(word["text"]))
        if consumed >= body_length:
            break
    if (not words or consumed != body_length or split == len(words)
            or normalized("".join(w["text"] for w in words[split:])) != normalized(bundle["spoken_text"])):
        white_story_meme.fail("invalid_spoken_parody_boundary")
    body_end = math.ceil(words[split - 1]["end"] * white_spoken.FPS - 1e-7)
    spoken_start = math.floor(words[split]["start"] * white_spoken.FPS + 1e-7)
    spoken_end = math.ceil(words[-1]["end"] * white_spoken.FPS - 1e-7)
    if spoken_start < body_end or body_end < white_spoken.FPS or spoken_end <= spoken_start:
        white_story_meme.fail("overlapping_body_and_parody_speech")
    start = max(body_end, spoken_start - 6)
    plan = {**bundle, "start_frame": start, "end_frame": spoken_end + MEME_PAUSE_FRAMES,
            "spoken_start_frame": spoken_start, "spoken_end_frame": spoken_end, "body_word_count": split,
            "word_sha256": digest(words)}
    _, path, _ = white_story_meme.asset_for(plan["art"], ROOT)
    with Image.open(path) as art:
        _, fit = contain_meme_art(art)
        plan["art_fit"] = list(fit)
    cues = white_spoken.transcript({**script, "white_story_meme": plan}, words, plan["end_frame"] / white_spoken.FPS)
    plan["caption_sha256"] = white_spoken.cue_digest(cues)
    return plan


def contain_meme_art(art):
    x, y, right, bottom = NARRATED_ART_BOX
    contained = ImageOps.contain(ImageOps.exif_transpose(art).convert("RGB"), (right - x, bottom - y), Image.Resampling.LANCZOS)
    left = x + (right - x - contained.width) // 2
    top = y + (bottom - y - contained.height) // 2
    return contained, (left, top, left + contained.width, top + contained.height)


def meme_plate(plan):
    asset, path, digest = white_story_meme.asset_for(plan["art"], ROOT)
    narrated = plan["version"] == white_story_meme.NARRATED
    if digest != plan["art_sha256"] or not narrated and asset["focal_point"] != plan["focal_point"]:
        white_story_meme.fail("planned_art_changed")
    image = Image.new("RGBA", SIZE)
    label_box, art_box, copy_box = ((NARRATED_LABEL_BOX, NARRATED_ART_BOX, NARRATED_COPY_BOX) if narrated
                                    else (MEME_LABEL_BOX, MEME_ART_BOX, MEME_COPY_BOX))
    x, y, right, bottom = art_box
    try:
        with Image.open(path) as art:
            if narrated:
                contained, fit = contain_meme_art(art)
                if list(fit) != list(plan["art_fit"]):
                    white_story_meme.fail("art_containment_changed")
                ImageDraw.Draw(image).rectangle(art_box, fill=CREAM)
                image.paste(contained, fit[:2])
            else:
                image.paste(ImageOps.fit(art.convert("RGB"), (right-x, bottom-y),
                                         centering=tuple(asset["focal_point"])), (x, y))
    except (OSError, ValueError) as exc:
        white_story_meme.fail(f"art_decode:{plan['art']}:{type(exc).__name__}")
    card(image, "PARODY", label_box, background=PINK, ink=INK, size=37)
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = copy_box
    try:
        text = display_text(plan["punchline"], cover=True)
    except ValueError:
        white_story_meme.fail("punchline_has_unsupported_glyph")
    for point in range(60, 41, -1):
        face = font(point, cover=True)
        if draw.textlength(text, font=face) <= right - x - 48:
            break
    else:
        white_story_meme.fail("punchline_cannot_fit_one_line")
    draw.rounded_rectangle(copy_box, 10, fill=YELLOW)
    draw.text(((x + right) // 2, (y + bottom) // 2), text, anchor="mm", font=face, fill=INK)
    return image, asset



def story_panels(script, plan):
    start, stop = (plan[key] / white_spoken.FPS for key in ("start_frame", "end_frame"))
    panels = [(0.0, min(3.0, start), headline_plate(script["headline_claim"]["text"]))]
    figures = set()
    for i, scene in enumerate(script["scenes"][1:3], 1):
        timings = script["scene_timing"][i]
        match = FIGURE.search(scene["narration"])
        if not match or timings["end"] - timings["start"] < 2 or match[0].casefold() in figures:
            continue
        figures.add(match[0].casefold())
        image = Image.new("RGBA", SIZE)
        background = YELLOW if len(figures) == 1 else PINK
        amount, space, unit = match[0].partition(" ")
        number = str(NUMBER_WORDS.index(amount.lower()) + 1) if amount.lower() in NUMBER_WORDS else amount
        card(image, (number + space + unit).upper(), (72, 390, 870, 548), background=background, ink=INK)
        panels.append((max(3.0, timings["start"]), min(timings["end"], timings["start"] + 3), image))
    image, asset = meme_plate(plan)
    panels.append((start, stop, image))
    return panels, asset


def required_text_pixels(frame, plate, box):
    frame = frame.crop(box).convert("RGB")
    expected = plate.crop(box)
    mask = expected.getchannel("A").point(lambda alpha: 255 if alpha == 255 else 0)
    delta = ImageChops.difference(frame, expected.convert("RGB"))
    if not mask.getbbox() or max(ImageStat.Stat(delta, mask).mean) > 15:
        raise ValueError("White Story text or card pixels differ from the approved layout")



def visual_credits(art, footage):
    credits = [art["credit"] + " / " + art["source_url"]]
    credits.extend("Footage: " + record["stock_author"] + " / " + record["stock_license_url"]
                   for record in footage)
    return list(dict.fromkeys(credits))


def finish(video, folder, script, cover_photo, words, duration, ffmpeg, *, footage=()):
    from tools.evening_render import source_credits
    from tools.reel_credits import VERSION
    from tools.reel_formats import series_for

    series = series_for(script)
    publishers = list(dict.fromkeys(s["newsroom"] for s in script["sources"]))
    plan = script.get("white_story_meme")
    if not plan:
        white_story_meme.fail("missing_render_plan")
    panels, art = story_panels(script, plan)
    title = headline_plate(script["headline_claim"]["text"], cover=True)
    with Image.open(cover_photo) as original:
        clean_cover = ImageOps.fit(original.convert("RGBA"), SIZE)
    Image.alpha_composite(clean_cover, title).convert("RGB").save(folder / "reel_cover.jpg", quality=95)
    # A real moving shot continues behind the outgoing follow overlay.
    follow = follow_plate(series, publishers)
    follow_path = folder / "source_end_card.png"
    follow.save(follow_path)
    shutil.copyfile(follow_path, folder / "series_end_card.png")
    clean_body = folder / "white-unsubtitled.mp4"
    shutil.copyfile(video, clean_body)
    white_spoken.burn(video, script, words, duration, ffmpeg, plate_renderer=caption_plate)
    args = ["-threads", 2, "-i", video, "-threads", 2, "-i", clean_body,
            "-loop", 1, "-framerate", 30, "-i", follow_path]
    filters = [
        f"[0:v]trim=end_frame={round(duration * 30)},setpts=PTS-STARTPTS,setsar=1[story];",
        "[1:v]fps=30,trim=start_frame=5:end_frame=80,setpts=PTS-STARTPTS,setsar=1[tail];",
        "[tail][2:v]overlay=shortest=1[f];[story][f]concat=n=2:v=1:a=0[v0];",
    ]
    label = "v0"
    for i, (start, stop, plate) in enumerate(panels, 3):
        path = folder / f"white-overlay-{i}.png"
        plate.save(path)
        args.extend(["-loop", 1, "-framerate", 30, "-i", path])
        if i == len(panels) + 2:
            enable = f"gte(t,{plan['start_frame']}/{white_spoken.FPS})*lt(t,{plan['end_frame']}/{white_spoken.FPS})"
        else:
            enable = f"gte(t,{start:.5f})*lt(t,{stop:.5f})"
        filters.append(f"[{label}][{i}:v]overlay=eof_action=pass:enable='{enable}'[v{i}];")
        label = f"v{i}"
    output = folder / "white-finished.mp4"
    encoder(ffmpeg, *args, "-filter_complex_threads", 1, "-filter_complex", "".join(filters).rstrip(";"),
            "-map", f"[{label}]", "-map", "0:a", "-af", "apad=pad_dur=2.5", "-r", 30,
            "-c:v", "libx264", "-crf", 17, "-preset", "veryfast", "-threads", 2, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-t", round(duration * 30) / 30 + HOLD, "-movflags", "+faststart", output)
    output.replace(video)
    clean_body.unlink()
    credits = source_credits(script["sources"])
    media_credits = visual_credits(art, footage)
    print(f"WHITE_STORY meme={plan['angle']} art={plan['art']} punchline={plan['punchline']}", flush=True)
    return {"version": VERSION, "white_follow": {"version": FORMAT, "series": series},
            "placement": "after_narration", "narration_duration": duration, "start_seconds": duration,
            "duration_seconds": HOLD, "video_sha256": brand.sha(video), "card_sha256": brand.sha(follow_path),
            "font_size": 25, "sources": credits, "entries": credits, "caption_credits": media_credits}


def validate_presentation(video, folder, script, quality, ffmpeg):
    from tools.evening_render import source_credits
    from tools.reel_formats import series_for

    end = quality["source_end_card"]
    series = series_for(script)
    duration = end["narration_duration"]
    if end.get("white_follow") != {"version": FORMAT, "series": series} or end["sources"] != source_credits(script["sources"]):
        raise ValueError("White Story follow card has the wrong lane or sources")
    version = script.get("white_meme_version", white_story_meme.VERSION)
    if version == white_story_meme.NARRATED:
        plan = narrated_plan(script, quality["white_words"])
        if round(duration * white_spoken.FPS) != plan["end_frame"] or abs(end["start_seconds"] - duration) > .001:
            white_story_meme.fail("outro_does_not_follow_spoken_parody")
        require_parody_audio(video, ffmpeg, plan, quality["white_words"])
    elif version == white_story_meme.VERSION:
        plan = plan_meme(script, duration)
    else:
        white_story_meme.fail("unsupported_parody_version")
    if script.get("white_story_meme") != plan:
        white_story_meme.fail("missing_or_changed_bound_meme_plan")
    panels, art = story_panels(script, plan)
    credits = visual_credits(art, quality.get("scene_visuals", ()))
    if script.get("visual_credits") != credits or end.get("caption_credits") != credits:
        white_story_meme.fail("art_credit_does_not_match")
    cover = Image.open(folder / "reel_cover.jpg")
    required_text_pixels(cover, headline_plate(script["headline_claim"]["text"], cover=True), HEADLINE_BOX)
    for start, stop, plate in panels[:-1]:
        frame = decoded_frame(video, ffmpeg, (start + stop) / 2)
        required_text_pixels(frame, plate, (64, 245, 1010, 1390))
    start, stop, plate = panels[-1]
    label_box, art_box, copy_box = ((NARRATED_LABEL_BOX, NARRATED_ART_BOX, NARRATED_COPY_BOX)
        if version == white_story_meme.NARRATED else (MEME_LABEL_BOX, MEME_ART_BOX, MEME_COPY_BOX))
    inset = .04 if version == white_story_meme.NARRATED else .08
    for instant in (start + inset, (start + stop) / 2, stop - inset):
        try:
            frame = decoded_frame(video, ffmpeg, instant)
            # Check the ink separately so a sound yellow box cannot mask a
            # missing or altered line in an average of the whole card.
            x, y, right, bottom = copy_box
            text_box = (x + 18, y + 18, right - 18, bottom - 18)
            expected = plate.crop(text_box).convert("RGB")
            ink = expected.convert("L").point(lambda shade: 255 if shade < 85 else 0)
            actual = frame.crop(text_box).convert("RGB")
            if not ink.getbbox() or max(ImageStat.Stat(ImageChops.difference(actual, expected), ink).mean) > 22:
                white_story_meme.fail("punchline_pixels_differ")
            for box in (label_box, art_box, copy_box):
                required_text_pixels(frame, plate, box)
        except white_story_meme.MemeMissing:
            raise
        except (ValueError, OSError):
            white_story_meme.fail("meme_panel_pixels_differ")
    follow = follow_plate(series, list(dict.fromkeys(s["newsroom"] for s in script["sources"])))
    for name in ("source_end_card.png", "series_end_card.png"):
        if ImageChops.difference(Image.open(folder / name).convert("RGBA"), follow).getbbox(alpha_only=False):
            raise ValueError("White Story follow overlay differs from the deterministic layout")
    if version == white_story_meme.NARRATED:
        required_text_pixels(decoded_frame(video, ffmpeg, duration + .06), follow, (64, 540, 1010, 1460))
    required_text_pixels(decoded_final_frame(video, ffmpeg), follow, (64, 540, 1010, 1460))
    return white_spoken.verify(video, script, quality["white_words"], quality, ffmpeg,
                               plate_renderer=caption_plate, transparent_gaps=True, measure=True)


def require_parody_audio(video, ffmpeg, plan, words):
    fps = white_spoken.FPS

    def peak(start, stop):
        result = subprocess.run([ffmpeg, "-hide_banner", "-ss", str(start), "-i", str(video),
            "-t", str(stop - start), "-vn", "-af", "volumedetect", "-f", "null", "-"],
            text=True, capture_output=True, check=True, timeout=15)
        match = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", result.stderr)
        if not match:
            white_story_meme.fail("missing_parody_audio")
        return float(match[1])

    first, last = words[plan["body_word_count"]], words[-1]
    lead_start = plan["start_frame"] / fps + .05
    lead_stop = first["start"] - .05
    if lead_stop - lead_start > .06 and peak(lead_start, lead_stop) > -45:
        white_story_meme.fail("body_audio_overlaps_parody_panel")
    if peak(first["start"], min(first["end"] + .04, last["end"])) < -45 or peak(last["start"], last["end"] + .04) < -45:
        white_story_meme.fail("clipped_or_silent_parody_words")
    if peak(plan["spoken_end_frame"] / fps + .12, plan["end_frame"] / fps) > -45:
        white_story_meme.fail("missing_intentional_parody_pause")
