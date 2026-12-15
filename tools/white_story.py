"""Moving White presentation for the three scheduled news and explainer Reels."""
from __future__ import annotations

import hashlib
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from tools import brand, white_spoken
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
ANGLE_DECK = (
    (r"\beavesdropp\w*|\balways[- ]listening\b", "privacy", "SHHH. I’M TAKING MINUTES."),
    (r"\bantitrust\b|\bmonopol\w*", "empire", "THE EMPIRE WOULD LIKE A WORD."),
    (r"\boutage\b|\bdowntime\b", "cope", "THE STATUS PAGE IS DOING GREAT."),
    (r"\bsuspension\b|\bsuspensions\b", "detention", "ACHIEVEMENT UNLOCKED: DETENTION."),
)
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


def meme_for(script):
    from tools.brand_current import library
    from tools.reel_formats import series_for

    additions = {
        "privacy": {"kind": "art", "path": "assets/white-story/eavesdropper.jpg", "focal_point": [.42, .45],
                    "credit": "Nicolaes Maes, Eavesdropper with a Scolding Woman (1655), public domain",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Nicolaes_Maes_-_Eavesdropper_with_a_Scolding_Woman_-_WGA13817.jpg"},
        "detention": {"kind": "art", "path": "assets/white-story/village-school.jpg", "focal_point": [.45, .51],
                      "credit": "Jan Steen, The Village School, National Gallery of Ireland, public domain",
                      "source_url": "https://commons.wikimedia.org/wiki/File:Jan_Steen_-_The_Village_School_(National_Gallery_of_Ireland).jpg"},
    }
    quotes = [ref["quote"] for scene in script["scenes"] for ref in scene.get("evidence", [])]
    for pattern, tag, punchline in ANGLE_DECK:
        if not any(re.search(pattern, quote, re.I) for quote in quotes):
            continue
        choices = [additions[tag]] if tag in additions else [
            item for item in library().values() if item["kind"] == "art" and tag in item["tags"]]
        if choices:
            identity = script["date"] + series_for(script)
            i = int(hashlib.sha256(identity.encode()).hexdigest(), 16) % len(choices)
            return choices[i], punchline
    return None


def story_panels(script, duration):
    panels = [(0.0, 3.0, headline_plate(script["headline_claim"]["text"]))]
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
    meme = meme_for(script)
    if meme and duration - max(3, script["scene_timing"][-1]["start"]) >= 2.6:
        asset, punchline = meme
        image = Image.new("RGBA", SIZE)
        art = Image.open(ROOT / asset["path"]).convert("RGB")
        image.paste(ImageOps.fit(art, (886, 625), centering=tuple(asset["focal_point"])), (75, 520))
        card(image, "PARODY", (75, 428, 340, 510), background=PINK, ink=INK, size=36)
        card(image, punchline, (75, 1150, 961, 1377), background=YELLOW, ink=INK, size=66)
        panels.append((max(duration - 3.0, script["scene_timing"][-1]["start"]), duration, image))
    elif meme:
        meme = None
    return panels, meme


def required_text_pixels(frame, plate, box):
    frame = frame.crop(box).convert("RGB")
    expected = plate.crop(box)
    mask = expected.getchannel("A").point(lambda alpha: 255 if alpha == 255 else 0)
    delta = ImageChops.difference(frame, expected.convert("RGB"))
    if not mask.getbbox() or max(ImageStat.Stat(delta, mask).mean) > 15:
        raise ValueError("White Story text or card pixels differ from the approved layout")



def visual_credits(meme, footage):
    credits = [meme[0]["credit"] + " / " + meme[0]["source_url"]] if meme else []
    credits.extend("Footage: " + record["stock_author"] + " / " + record["stock_license_url"]
                   for record in footage)
    return list(dict.fromkeys(credits))


def finish(video, folder, script, cover_photo, words, duration, ffmpeg, *, footage=()):
    from tools.evening_render import source_credits
    from tools.reel_credits import VERSION
    from tools.reel_formats import series_for

    series = series_for(script)
    publishers = list(dict.fromkeys(s["newsroom"] for s in script["sources"]))
    panels, meme = story_panels(script, duration)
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
        filters.append(f"[{label}][{i}:v]overlay=eof_action=pass:enable='gte(t,{start:.5f})*lt(t,{stop:.5f})'[v{i}];")
        label = f"v{i}"
    output = folder / "white-finished.mp4"
    encoder(ffmpeg, *args, "-filter_complex_threads", 1, "-filter_complex", "".join(filters).rstrip(";"),
            "-map", f"[{label}]", "-map", "0:a", "-af", "apad=pad_dur=2.5", "-r", 30,
            "-c:v", "libx264", "-crf", 17, "-preset", "veryfast", "-threads", 2, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-t", round(duration * 30) / 30 + HOLD, "-movflags", "+faststart", output)
    output.replace(video)
    clean_body.unlink()
    credits = source_credits(script["sources"])
    media_credits = visual_credits(meme, footage)
    print(f"WHITE_STORY meme={'shown' if meme else 'no_matching_art'}", flush=True)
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
    panels, meme = story_panels(script, duration)
    credits = visual_credits(meme, quality.get("scene_visuals", ()))
    if script.get("visual_credits") != credits or end.get("caption_credits") != credits:
        raise ValueError("White Story art credits do not match the selected asset")
    cover = Image.open(folder / "reel_cover.jpg")
    required_text_pixels(cover, headline_plate(script["headline_claim"]["text"], cover=True), HEADLINE_BOX)
    for start, stop, plate in panels:
        frame = decoded_frame(video, ffmpeg, (start + stop) / 2)
        required_text_pixels(frame, plate, (64, 245, 1010, 1390))
    follow = follow_plate(series, list(dict.fromkeys(s["newsroom"] for s in script["sources"])))
    for name in ("source_end_card.png", "series_end_card.png"):
        if ImageChops.difference(Image.open(folder / name).convert("RGBA"), follow).getbbox(alpha_only=False):
            raise ValueError("White Story follow overlay differs from the deterministic layout")
    required_text_pixels(decoded_final_frame(video, ffmpeg), follow, (64, 540, 1010, 1460))
    return white_spoken.verify(video, script, quality["white_words"], quality, ffmpeg,
                               plate_renderer=caption_plate, transparent_gaps=True, measure=True)
