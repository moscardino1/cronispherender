"""Moving White presentation for the three scheduled news and explainer Reels."""
from __future__ import annotations

from functools import lru_cache, partial
import os
from pathlib import Path
import re
import shutil

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from tools import brand, hot_editorial, white_spoken, white_story_meme
from tools.news_card_render import encoder
from tools.reel_credits import decoded_frame, decoded_final_frame

FORMAT = "white_story_v1"
HOT_MEME = "white_meme_hot_v1"
ROOT = Path(__file__).resolve().parents[1]
SIZE = (1080, 1920)
HEADLINE_BOX = (72, 875, 1000, 1180)
FOOTAGE_BADGE_BOX = (72, 1330, 500, 1402)
HOLD = 2.5
BLUE, INK, CREAM, PINK, YELLOW = "#2346db", "#101d30", "#fff5db", "#ff9ecc", "#fae261"
EDITIONS_BY_SLOT = {"tech_files": {"tech_files"}, "hot": {"daily_news"},
                    "news": {"daily_news", "after_close"}, "origins": {"tech_backup"}}
HISTORY_SERIES = {"Tech Origins", "Tech Scandals"}
MEME_FRAMES = 81
EXTENDED_MEME_FRAMES = 141
EXTENDED_MEME_HOLD = "4p7s_v1"
MEME_LABEL_BOX = (75, 566, 340, 642)
MEME_ART_BOX = (75, 651, 961, 1175)
MEME_COPY_BOX = (75, 1187, 961, 1367)
UNITS = r"seconds?|minutes?|hours?|days?|million|billion|points?|Gamerscore"
NUMBER_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty")
FIGURE = re.compile(rf"\b(?:\d+(?:[.,]\d+)*|{'|'.join(NUMBER_WORDS)})(?:\s*%|\s+(?:{UNITS})\b)", re.I)


def eligible(slot, edition):
    return edition in EDITIONS_BY_SLOT.get(slot, ())


def scheduled(slot, edition, *, publish, override):
    return (os.getenv("SCHEDULED_WHITE_STORY") == "1" and publish and not override
            and eligible(slot, edition))


def historical(script):
    return ("sources" not in script and bool(script.get("id")) and isinstance(script.get("source"), dict)
            and script.get("series", "Tech Origins") in HISTORY_SERIES)


def story_series(script):
    from tools.reel_formats import series_for

    return script.get("series", "Tech Origins") if historical(script) else series_for(script)


def story_sources(script):
    from tools.evening_render import source_credits

    if script.get("edition") == "tech_drawn":
        sources = script["sources"]
        return list(dict.fromkeys(s["publisher"] for s in sources)), [
            f"Illustration source: {s['publisher']}\n{s['url']}" for s in sources
        ]
    if historical(script):
        source = script["source"]
        return [source["name"]], [f"Historical source: {source['name']}\n{source['url']}"]
    return list(dict.fromkeys(s["newsroom"] for s in script["sources"])), source_credits(script["sources"])


@lru_cache(maxsize=192)
def font(size, *, cover=False, bold=True, role=None):
    file = "assets/white-story/BricolageGrotesque.ttf" if cover else (
        "assets/white-story/IBMPlexMono-Bold.ttf" if bold else "assets/brand-v4/mono.ttf")
    roles = {
        "display": "assets/brand-v4/condensed.ttf",
        "headline": "assets/white-story/BricolageGrotesque.ttf",
        "punchline": "assets/white-story/InstrumentSerif-Italic.ttf",
        "mono": "assets/white-story/IBMPlexMono-Bold.ttf",
        "subtitles": "assets/Roboto-Bold.ttf",
    }
    face = ImageFont.truetype(str(ROOT / (roles[role] if role else file)), size)
    if role == "headline" or cover and role is None:
        face.set_variation_by_name("ExtraBold")
    return face


HYPHENS = str.maketrans({chr(codepoint): "-" for codepoint in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)})


@lru_cache(maxsize=2048)
def has_glyph(char, *, cover=False, bold=True, role=None):
    face = font(48, cover=cover, bold=bold, role=role)
    glyph = face.getmask(char)
    missing = face.getmask(chr(0x10FFFF))
    return glyph.size != missing.size or bytes(glyph) != bytes(missing)


def display_text(text, *, cover=False, bold=True, role=None):
    text = text.translate(HYPHENS)
    for char in set(text):
        if not char.isspace() and not has_glyph(char, cover=cover, bold=bold, role=role):
            raise ValueError(f"White Story font cannot render U+{ord(char):04X}")
    return text


def card(image, text, box, *, background=INK, ink=CREAM, size=75, cover=False, role=None):
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = box
    text = display_text(text, cover=cover, role=role)
    for point in range(size, 21, -2):
        face = font(point, cover=cover, role=role)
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


def headline_plate(headline, *, cover=False, drawn=False, footage_badge=True, hot_meme=False):
    image = Image.new("RGBA", SIZE)
    if hot_meme:
        card(image, "CRONISPHERE", (72, 255, 401, 329), background="white", ink="#141414",
             size=49, role="display")
        card(image, "HOT NEWS", (72, 343, 309, 415), background=BLUE, ink="white", size=31, role="mono")
        card(image, headline, HEADLINE_BOX, background="#141414", ink="white", size=96, role="headline")
    else:
        card(image, "CRONISPHERE", (72, 255, 505, 330), background=BLUE, size=40)
        card(image, headline, HEADLINE_BOX, cover=cover, size=96)
    if drawn or (not cover and footage_badge and not hot_meme):
        card(image, "ANIMATED DIAGRAM" if drawn else "ILLUSTRATIVE FOOTAGE",
             FOOTAGE_BADGE_BOX, background=YELLOW, ink=INK, size=28)
    return image


def caption_plate(text=None, *, hot_meme=False):
    if not text:
        return Image.new("RGBA", white_spoken.SIZE)
    role = "subtitles" if hot_meme else None
    text = display_text(text, bold=False, role=role)
    width, height = white_spoken.SIZE
    image = Image.new("RGB", (width, height), INK)
    draw = ImageDraw.Draw(image)
    for point in (44, 41, 38, 35):
        face = font(point, bold=False, role=role)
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


def follow_plate(series, publishers, *, hot_meme=False):
    image = Image.new("RGBA", SIZE, (21, 45, 199, 151))
    draw = ImageDraw.Draw(image)
    for radius in (410, 480, 550):
        draw.ellipse((790 - radius, 770 - radius, 790 + radius, 770 + radius),
                     outline=(255, 156, 209, 165), width=3)
    display = "display" if hot_meme else None
    mono = "mono" if hot_meme else None
    card(image, series.upper(), (72, 545, 983, 663), background=BLUE, size=49, role=mono)
    card(image, "CRONISPHERE", (72, 695, 1002, 930), size=119, role=display)
    card(image, "FOLLOW", (72, 988, 300, 1066), background=PINK, ink=INK, size=37, role=mono)
    card(image, "@cronispherenews", (72, 1075, 1002, 1220), background=YELLOW, ink=INK, size=77, role=display)
    card(image, " / ".join(publishers), (72, 1340, 998, 1455), size=28, role=mono)
    return image


def plan_meme(script, duration, *, words=None):
    angle, asset_id, punchline = white_story_meme.select(script)
    hot_meme = script.get("one_button_hot") == HOT_MEME
    if hot_meme:
        asset_id, punchline = white_story_meme.hot_selection(script, angle, punchline)
    if script.get("manual_reel"):
        from tools.white_story_meme import MemeMissing

        try:
            asset, _, digest = white_story_meme.asset_for(asset_id, ROOT)
        except MemeMissing:
            unavailable = {*script.get("previous_meme_art", ()), asset_id}
            alternatives = (white_story_meme.PAINTING_ROTATION if script.get("hot_meme_picker") == white_story_meme.HOT_PICKER
                            else white_story_meme.LEGACY_PAINTING_ROTATION) if hot_meme else white_story_meme.DECK["fallback"][1]
            asset_id = next((name for name in alternatives if name not in unavailable), None)
            if asset_id is None:
                white_story_meme.fail("no_unused_paintings")
            asset, _, digest = white_story_meme.asset_for(asset_id, ROOT)
    else:
        asset, _, digest = white_story_meme.asset_for(asset_id, ROOT)
    end = round(duration * white_spoken.FPS)
    hold = script.get("white_story_meme_hold")
    if hold not in (None, EXTENDED_MEME_HOLD):
        white_story_meme.fail("unknown_meme_hold")
    start = end - (EXTENDED_MEME_FRAMES if hold else MEME_FRAMES)
    # New episodes keep all three seconds of the opening title. Old
    # artifacts keep their original geometry and validation unchanged.
    if hot_editorial.active(script):
        if words is None:
            raise ValueError("White Meme editorial layout requires timed narration")
        start, end = hot_editorial.meme_window(hot_editorial.roles(script, words, duration), script, words, duration)
        if hot_editorial.nvidia_gaming_pivot(script):
            punchline = "The gaming PC has homework."
        elif hot_editorial.v2(script):
            punchline = hot_editorial.story_punchline(script, angle, punchline)
    if start < (3 * white_spoken.FPS if hold else 1):
        white_story_meme.fail("insufficient_body_for_opening_and_meme")
    return {"version": white_story_meme.VERSION, "angle": angle, "art": asset_id, "art_sha256": digest,
            "punchline": punchline, "focal_point": asset["focal_point"], "start_frame": start, "end_frame": end,
            **({"style": HOT_MEME} if hot_meme else {})}


def meme_plate(plan):
    asset, path, digest = white_story_meme.asset_for(plan["art"], ROOT)
    if digest != plan["art_sha256"] or asset["focal_point"] != plan["focal_point"]:
        white_story_meme.fail("planned_art_changed")
    image = Image.new("RGBA", SIZE)
    x, y, right, bottom = MEME_ART_BOX
    try:
        with Image.open(path) as art:
            image.paste(ImageOps.fit(art.convert("RGB"), (right-x, bottom-y),
                                     centering=tuple(asset["focal_point"])), (x, y))
    except (OSError, ValueError) as exc:
        white_story_meme.fail(f"art_decode:{plan['art']}:{type(exc).__name__}")
    hot_meme = plan.get("style") == HOT_MEME
    card(image, "MEME TIME" if hot_meme else "PARODY", MEME_LABEL_BOX, background=PINK, ink=INK,
         size=34 if hot_meme else 37, role="mono" if hot_meme else None)
    draw = ImageDraw.Draw(image)
    x, y, right, bottom = MEME_COPY_BOX
    role = "punchline" if hot_meme else None
    try:
        text = display_text(plan["punchline"], cover=not hot_meme, role=role)
    except ValueError:
        white_story_meme.fail("punchline_has_unsupported_glyph")
    for point in range(69 if hot_meme else 60, 32 if hot_meme else 41, -1):
        face = font(point, cover=not hot_meme, role=role)
        if draw.textlength(text, font=face) <= right - x - 48:
            break
    else:
        white_story_meme.fail("punchline_cannot_fit_one_line")
    draw.rounded_rectangle(MEME_COPY_BOX, 10, fill="white" if hot_meme else YELLOW)
    draw.text(((x + right) // 2, (y + bottom) // 2), text, anchor="mm", font=face, fill=INK)
    return image, asset



def story_panels(script, plan, *, still_opening=False):
    start, stop = (plan[key] / white_spoken.FPS for key in ("start_frame", "end_frame"))
    drawn = script.get("edition") == "tech_drawn"
    hot_meme = script.get("one_button_hot") == HOT_MEME
    panels = [(0.0, min(3.0, start), headline_plate(script["headline_claim"]["text"], drawn=drawn,
                                                   footage_badge=not still_opening, hot_meme=hot_meme))]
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
        if script.get("manual_reel") and len(scene["narration"].split()) <= 12:
            card(image, scene["narration"], (72, 548, 870, 665), background="white" if hot_meme else CREAM, ink=INK, size=38,
                 role="headline" if hot_meme else None)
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
    from tools.manual_reel_still import KIND
    from tools.source_explainer_card import KIND as EXPLAINER_CARD_KIND
    for record in footage:
        if record.get("kind") == EXPLAINER_CARD_KIND:
            continue
        if record.get("locked_archive"):
            kind = "Archive photo" if record.get("kind") == KIND else "Archive footage"
            label = (kind + ": " + record["stock_author"] + " / " + record["stock_capture_date"]
                     + " / " + record["stock_url"] + " (cropped and labeled for the preview)")
        elif record.get("kind") == KIND:
            label = "Photo: " + record["stock_author"] + " / " + record["stock_url"]
        else:
            label = "Footage: " + record["stock_author"]
        credits.append(label + " / " + record["stock_license_url"])
    return list(dict.fromkeys(credits))


def labeled_stills(script, footage):
    """Keep archive disclosures, but do not paint generic stock badges on Hot."""
    from tools.manual_reel_still import KIND

    hot_meme = script.get("one_button_hot") == HOT_MEME
    return (record for record in footage if record.get("kind") == KIND
            and (not hot_meme or record["stock_context"] == "Archive photo" or record.get("locked_archive")))


def cover_image(original, script):
    title = headline_plate(script["headline_claim"]["text"], cover=True, drawn=script.get("edition") == "tech_drawn")
    return Image.alpha_composite(ImageOps.fit(original.convert("RGBA"), SIZE), title).convert("RGB")


def finish(video, folder, script, cover_photo, words, duration, ffmpeg, *, footage=()):
    from tools.reel_credits import VERSION

    series = story_series(script)
    publishers, credits = story_sources(script)
    plan = script.get("white_story_meme")
    if not plan:
        white_story_meme.fail("missing_render_plan")
    from tools import manual_reel_still
    still_opening = bool(footage) and footage[0].get("kind") == manual_reel_still.KIND
    editorial = hot_editorial.active(script)
    panels, art = story_panels(script, plan, still_opening=still_opening) if not editorial else (None, None)

    for record in (() if editorial else labeled_stills(script, footage)):
        timing = script["scene_timing"][record["scene"]]
        panels.insert(1, (timing["start"], timing["end"], manual_reel_still.label(record)))
    if script.get("rotating_photo_card") is not None:
        from tools.scheduled_photo_card import render as render_photo_card
        render_photo_card(cover_photo, script, script.get("hot_cover_photo") or footage[0]).save(folder / "reel_cover.jpg", quality=95)
    else:
        with Image.open(cover_photo) as original:
            cover_image(original, script).save(folder / "reel_cover.jpg", quality=95)
    hot_meme = script.get("one_button_hot") == HOT_MEME
    if editorial:
        editorial_panels, follow, art = hot_editorial.visuals(script, plan, words, duration, publishers, footage)
    else:
        follow = follow_plate(series, publishers, hot_meme=hot_meme)
    follow_path = folder / "source_end_card.png"
    follow.save(follow_path)
    shutil.copyfile(follow_path, folder / "series_end_card.png")
    if editorial:
        hot_editorial.render(video, folder, script, words, duration, ffmpeg, editorial_panels, follow, footage)
    else:
        _finish_legacy(video, folder, script, words, duration, ffmpeg, panels, plan, follow_path, hot_meme)
    media_credits = visual_credits(art, (*footage, script["hot_cover_photo"]) if hot_meme and "hot_cover_photo" in script else footage)
    print(f"WHITE_STORY meme={plan['angle']} art={plan['art']} punchline={plan['punchline']}", flush=True)
    return {"version": VERSION, "white_follow": {"version": FORMAT, "series": series},
            **({"ending": hot_editorial.ENDING} if hot_editorial.new_ending(script) else {}),
            "placement": "after_narration", "narration_duration": duration, "start_seconds": duration,
            "duration_seconds": hot_editorial.ENDING_SECONDS * 2 if hot_editorial.new_ending(script) else HOLD,
            "video_sha256": brand.sha(video), "card_sha256": brand.sha(follow_path),
            "font_size": 25, "sources": credits, "entries": credits, "caption_credits": media_credits}


def _finish_legacy(video, folder, script, words, duration, ffmpeg, panels, plan, follow_path, hot_meme):
    if hot_meme:
        tail_input = ["-f", "lavfi", "-i", "color=c=0x243bcc:s=1200x1920:r=30"]
        tail_filter = ("[1:v]drawgrid=w=80:h=96:t=2:c=0x8298ff@0.7,"
                       "crop=w=1080:h=1920:x='mod(t*38,80)':y=0,trim=end_frame=75,setsar=1[tail];")
    else:
        clean_body = folder / "white-unsubtitled.mp4"
        shutil.copyfile(video, clean_body)
        tail_input = ["-threads", 2, "-i", clean_body]
        tail_filter = "[1:v]fps=30,trim=start_frame=5:end_frame=80,setpts=PTS-STARTPTS,setsar=1[tail];"
    captions = partial(caption_plate, hot_meme=hot_meme)
    white_spoken.burn(video, script, words, duration, ffmpeg, plate_renderer=captions)
    args = ["-threads", 2, "-i", video, *tail_input,
            "-loop", 1, "-framerate", 30, "-i", follow_path]
    filters = [
        f"[0:v]trim=end_frame={round(duration * 30)},setpts=PTS-STARTPTS,setsar=1[story];",
        tail_filter,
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
        slide = ""
        if script.get("manual_reel") and plate.getbbox() and plate.getbbox()[1] == 390:
            slide = f"y='48*max(0,1-(t-{start:.5f})/0.18)':"
        filters.append(f"[{label}][{i}:v]overlay={slide}eof_action=pass:enable='{enable}'[v{i}];")
        label = f"v{i}"
    output = folder / "white-finished.mp4"
    encoder(ffmpeg, *args, "-filter_complex_threads", 1, "-filter_complex", "".join(filters).rstrip(";"),
            "-map", f"[{label}]", "-map", "0:a", "-af", "apad=pad_dur=2.5", "-r", 30,
            "-c:v", "libx264", "-crf", 17, "-preset", "veryfast", "-threads", 2, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-t", round(duration * 30) / 30 + HOLD, "-movflags", "+faststart", output)
    output.replace(video)
    if not hot_meme:
        clean_body.unlink()


def validate_presentation(video, folder, script, quality, ffmpeg):
    end = quality["source_end_card"]
    series = story_series(script)
    publishers, source_lines = story_sources(script)
    duration = end["narration_duration"]
    if end.get("white_follow") != {"version": FORMAT, "series": series} or end["sources"] != source_lines:
        raise ValueError("White Story follow card has the wrong lane or sources")
    if (end.get("ending") != (hot_editorial.ENDING if hot_editorial.new_ending(script) else None)
            or end.get("duration_seconds") != (hot_editorial.ENDING_SECONDS * 2
                                                 if hot_editorial.new_ending(script) else HOLD)):
        raise ValueError("White Story ending timing differs from the saved script")
    editorial = hot_editorial.active(script)
    words = quality["white_words"]
    plan = plan_meme(script, duration, words=words)
    if script.get("white_story_meme") != plan:
        white_story_meme.fail("missing_or_changed_bound_meme_plan")
    from tools import manual_reel_still
    footage = quality.get("scene_visuals", ())
    still_opening = bool(footage) and footage[0].get("kind") == manual_reel_still.KIND
    if editorial:
        panels, follow, art = hot_editorial.visuals(script, plan, words, duration, publishers, footage)
    else:
        panels, art = story_panels(script, plan, still_opening=still_opening)
    hot_meme = script.get("one_button_hot") == HOT_MEME
    credits = visual_credits(art, (*footage, script["hot_cover_photo"]) if hot_meme and "hot_cover_photo" in script else footage)
    if script.get("visual_credits") != credits or end.get("caption_credits") != credits:
        white_story_meme.fail("art_credit_does_not_match")
    if script.get("rotating_photo_card") is not None:
        from tools.scheduled_photo_card import validate as validate_photo_card
        validate_photo_card(folder, script, quality, script.get("hot_cover_photo") or quality["scene_visuals"][0])
    else:
        drawn = script.get("edition") == "tech_drawn"
        with Image.open(folder / "reel_cover.jpg") as cover:
            required_text_pixels(cover, headline_plate(script["headline_claim"]["text"], cover=True, drawn=drawn), HEADLINE_BOX)
    if editorial:
        hot_editorial.require_complete_video(video, duration, script)
        rate = white_spoken.FPS
        for start, stop, kind, img in panels:
            times = ((start+stop)/2,) if kind != "meme" else (start+3,(start+stop)/2,stop-3)
            for instant in times:
                frame = decoded_frame(video, ffmpeg, instant/rate)
                # Keep captions and archive labels out of the plate comparison.
                required_text_pixels(frame, img, (45, 98, 1035, 1370))
                if kind == "meme":
                    required_text_pixels(frame, img, hot_editorial.ART_BOX)
            if img.crop((45, 1700, 1035, 1865)).getchannel("A").getbbox():
                required_text_pixels(frame, img, (45, 1700, 1035, 1865))
        for record in labeled_stills(script, footage):
            timing = script["scene_timing"][record["scene"]]
            frame = decoded_frame(video, ffmpeg, (timing["start"] + timing["end"])/2)
            required_text_pixels(frame, manual_reel_still.label(record), manual_reel_still.LABEL_BOX)
        for name in ("source_end_card.png", "series_end_card.png"):
            if ImageChops.difference(Image.open(folder / name).convert("RGBA"), follow).getbbox(alpha_only=False):
                raise ValueError("Editorial close differs from the bound layout")
        required_text_pixels(decoded_final_frame(video, ffmpeg), follow, (45, 98, 1035, 1370))
        if hot_editorial.v2(script):
            for instant in (plan["start_frame"] + 3, (plan["start_frame"] + plan["end_frame"]) // 2):
                frame = decoded_frame(video, ffmpeg, instant / rate)
                expected = (hot_editorial.meme_plate(plan, on_screen_credit=False)[0]
                            if hot_editorial.new_ending(script) else follow)
                required_text_pixels(frame, expected, hot_editorial.ART_BOX)
                required_text_pixels(frame, expected, (45, 990, 1035, 1515))
        return white_spoken.verify(video, script, words, end, ffmpeg, plate_renderer=hot_editorial.caption_plate,
                                  transparent_gaps=True, measure=True, mask_transparent=True)
    for start, stop, plate in panels[:-1]:
        frame = decoded_frame(video, ffmpeg, (start + stop) / 2)
        required_text_pixels(frame, plate, (64, 245, 1010, 1390))
    for record in labeled_stills(script, footage):
        timing = script["scene_timing"][record["scene"]]
        frame = decoded_frame(video, ffmpeg, (timing["start"] + timing["end"]) / 2)
        required_text_pixels(frame, manual_reel_still.label(record), manual_reel_still.LABEL_BOX)
    start, stop, plate = panels[-1]
    for instant in (start + .08, (start + stop) / 2, stop - .08):
        try:
            frame = decoded_frame(video, ffmpeg, instant)
            # Check the ink separately so a sound yellow box cannot mask a
            # missing or altered line in an average of the whole card.
            x, y, right, bottom = MEME_COPY_BOX
            text_box = (x + 18, y + 18, right - 18, bottom - 18)
            expected = plate.crop(text_box).convert("RGB")
            ink = expected.convert("L").point(lambda shade: 255 if shade < 85 else 0)
            actual = frame.crop(text_box).convert("RGB")
            if not ink.getbbox() or max(ImageStat.Stat(ImageChops.difference(actual, expected), ink).mean) > 22:
                white_story_meme.fail("punchline_pixels_differ")
            for box in (MEME_LABEL_BOX, MEME_ART_BOX, MEME_COPY_BOX):
                required_text_pixels(frame, plate, box)
        except white_story_meme.MemeMissing:
            raise
        except (ValueError, OSError):
            white_story_meme.fail("meme_panel_pixels_differ")
    follow = follow_plate(series, publishers, hot_meme=hot_meme)
    for name in ("source_end_card.png", "series_end_card.png"):
        if ImageChops.difference(Image.open(folder / name).convert("RGBA"), follow).getbbox(alpha_only=False):
            raise ValueError("White Story follow overlay differs from the deterministic layout")
    required_text_pixels(decoded_final_frame(video, ffmpeg), follow, (64, 540, 1010, 1460))
    return white_spoken.verify(video, script, quality["white_words"], quality, ffmpeg,
                               plate_renderer=partial(caption_plate, hot_meme=hot_meme),
                               transparent_gaps=True, measure=True)
