"""The only selectable Cronisphere visual template and its measured contract.

No provider, scheduling or editorial decisions live here. Both renderers use
these primitives; publication checks the contract against the actual pixels.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

VERSION = "cronisphere_amber_v1"
BACKGROUND = "#0B0B10"
ACCENT = "#FFB020"  # Change the accent here only.
FOREGROUND = "#FFFFFF"
FONT_FILE = Path(__file__).resolve().parents[1] / "assets/Roboto-Bold.ttf"
HEADLINE_WEIGHT, BODY_WEIGHT = 900, 300
CHIP_POSITION = (64, 72)
CHIP_SQUARE = (64, 76, 84, 96)
CHIP_FONT_SIZE = 28
MIN_CONTRAST = 4.5
TEMPLATE = "cronisphere"
LANES = ("TECH ORIGINS", "TECH FILES", "TECH SCANDALS", "DAILY BRIEF")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tokens():
    return dict(version=VERSION, background=BACKGROUND, accent=ACCENT,
                foreground=FOREGROUND, font_sha256=sha(FONT_FILE),
                headline_weight=HEADLINE_WEIGHT, body_weight=BODY_WEIGHT,
                chip_position=list(CHIP_POSITION), chip_square=list(CHIP_SQUARE), chip_font_size=CHIP_FONT_SIZE)


def font(size, *, heavy=False):
    face = ImageFont.truetype(str(FONT_FILE), size)
    face.set_variation_by_axes([HEADLINE_WEIGHT if heavy else BODY_WEIGHT, 100])
    return face


def contrast(a, b):
    def luminance(color):
        rgb = Image.new("RGB", (1, 1), color).getpixel((0, 0))
        values = [v / 255 for v in rgb]
        values = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
        return sum(v * w for v, w in zip(values, (.2126, .7152, .0722)))
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + .05) / (dark + .05)


def first_sentence(text):
    from tools.spoken_text import complete_sentences
    sentences = complete_sentences(text)
    if not sentences:
        raise ValueError("A factual, complete headline sentence is required")
    return sentences[0]


def slide_copy(text):
    """Parse existing title/body records without dropping sentence punctuation."""
    text = str(text).replace("**", "").strip()
    if "\n" in text:
        title, body = text.split("\n", 1)
    elif ":" in text and text.index(":") < 100:
        title, body = text.split(":", 1)
    else:
        title, body = "", text
    body = re.sub(r"\s+", " ", body).strip()
    if body and body[-1] not in ".?!":
        body += "."
    return title.strip(), body


def wrap(draw, text, face, width):
    lines, line = [], ""
    for word in str(text).split():
        if draw.textlength(word, font=face) > width:
            raise ValueError("Text contains a word wider than its box")
        trial = (line + " " + word).strip()
        if line and draw.textlength(trial, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return [*lines, line] if line else lines


class Card:
    def __init__(self, size, kind):
        self.image = Image.new("RGB", size, BACKGROUND)
        self.draw = ImageDraw.Draw(self.image)
        self.report = {"tokens": tokens(), "kind": kind, "size": list(size), "text": [], "photo": None}
        self.draw.rectangle(CHIP_SQUARE, fill=ACCENT)
        self.text("CRONISPHERE", (98, 68, 440, 115), size=CHIP_FONT_SIZE, minimum=CHIP_FONT_SIZE, heavy=True)

    def text(self, text, box, *, size=80, minimum=32, heavy=False, highlight=False, fill=FOREGROUND):
        x, y, right, bottom = box
        pad = 14 if highlight else 0
        for point in range(size, minimum - 1, -2):
            face = font(point, heavy=heavy)
            lines = wrap(self.draw, text, face, right - x - 2 * pad)
            height = (point + 16) * len(lines)
            if lines and y + height <= bottom:
                break
        else:
            raise ValueError(f"Text overflows its box: {str(text)[:90]}")
        color, back = (BACKGROUND, ACCENT) if highlight else (fill, BACKGROUND)
        if contrast(color, back) < MIN_CONTRAST:
            raise ValueError("Headline/text contrast is below the brand threshold")
        for line in lines:
            width = self.draw.textlength(line, font=face)
            if highlight:
                self.draw.rectangle((x, y, x + width + 2 * pad, y + point + 10), fill=ACCENT)
            self.draw.text((x + pad, y), line, font=face, fill=color, anchor="lt")
            bounds = self.draw.textbbox((x + pad, y), line, font=face, anchor="lt")
            if not (x <= bounds[0] <= bounds[2] <= right and box[1] <= bounds[1] <= bounds[3] <= bottom):
                raise ValueError("Rendered glyphs clip their text box")
            self.report["text"].append(dict(text=line, box=list(box), bounds=list(bounds),
                size=point, weight=HEADLINE_WEIGHT if heavy else BODY_WEIGHT,
                foreground=color, background=back, contrast=contrast(color, back), highlight=highlight))
            y += point + 16
        return y

    def photo(self, photo, box, subject_box=None):
        photo = Path(photo)
        with Image.open(photo) as source:
            source.verify()
        with Image.open(photo) as source:
            source = source.convert("RGB")
            if subject_box is not None:
                left, top, right, bottom = subject_box
                if not 0 <= left < right <= 1 or not 0 <= top < bottom <= 1:
                    raise ValueError("Invalid verified photo subject bounds")
                pad = .09
                source = source.crop((int(max(0,left-pad)*source.width), int(max(0,top-pad)*source.height),
                                      int(min(1,right+pad)*source.width), int(min(1,bottom+pad)*source.height)))
            image = ImageOps.contain(source, (box[2] - box[0], box[3] - box[1]))
        self.image.paste(image, (box[0] + (box[2] - box[0] - image.width) // 2,
                                 box[1] + (box[3] - box[1] - image.height) // 2))
        self.report["photo"] = {"sha256": sha(photo), "box": list(box), "kind": "real_topic_photo", "subject_box": subject_box}

    def save(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        self.image.save(destination, **({"quality": 96, "subsampling": 0} if destination.suffix.lower() in {".jpg", ".jpeg"} else {}))
        self.report["sha256"] = sha(destination)
        destination.with_suffix(".brand.json").write_text(json.dumps(self.report, indent=2))
        validate_card(destination, self.report)
        return destination


def render_cover(photo, title, destination, *, lane="TECH ORIGINS", size=(1080, 1920), date_label="", subject_box=None):
    title = re.sub(r"\s+", " ", title).strip()
    if not 3 <= len(title.split()) <= 24 or not title.endswith((".", "!")):
        raise ValueError("Cover requires a factual full-sentence headline")
    card = Card(size, "cover")
    portrait = size[1] == 1920
    card.text(lane.upper() + (" / " + date_label if date_label else ""),
              (64, 300 if portrait else 160, 1016, 380 if portrait else 220), size=28, minimum=24)
    card.text(title, (64, 420 if portrait else 255, 1016, 900 if portrait else 610),
              size=106 if portrait else 88, minimum=52, heavy=True, highlight=True)
    card.photo(photo, (64, 970 if portrait else 660, 1016, 1570 if portrait else 1190), subject_box)
    return card.save(destination)


def render_slide(title, body, destination, *, photo=None, number=1, total=3):
    card = Card((1080, 1350), "slide")
    card.text(title, (64, 200, 1016, 540), size=78, minimum=48, heavy=True, highlight=True)
    card.text(body, (64, 595, 1016, 1110), size=46, minimum=34)
    card.text(f"{number:02d} / {total:02d}", (64, 1210, 1016, 1280), size=26, minimum=26, fill=ACCENT)
    return card.save(destination)


def render_end(destination, lane, footer):
    lane = "DAILY BRIEF" if lane.upper() == "AFTER THE CLOSE" else lane.upper()
    if lane not in LANES:
        raise ValueError("Unknown series lane")
    card = Card((1080, 1920), "series_end")
    card.text(lane, (64, 560, 1016, 940), size=136, minimum=96, heavy=True, highlight=True)
    card.text("new story every day", (64, 1030, 1016, 1140), size=58, minimum=54)
    card.text("follow @cronispherenews", (64, 1180, 1016, 1280), size=54, minimum=46, fill=ACCENT)
    card.text(footer, (64, 1640, 1016, 1690), size=24, minimum=18)
    card.report.update(lane=lane, footer=footer)
    return card.save(destination)


def validate_card(path, report):
    if report.get("tokens") != tokens() or report.get("sha256") != sha(path):
        raise ValueError("Missing/stale shared-brand tokens or changed rendered pixels")
    with Image.open(path) as source:
        if list(source.size) != report.get("size") or source.width != 1080:
            raise ValueError("Wrong branded canvas dimensions")
        pixel = source.convert("RGB").getpixel((70, 82))
        expected = Image.new("RGB", (1, 1), ACCENT).getpixel((0, 0))
        if max(abs(a - b) for a, b in zip(pixel, expected)) > 12:
            raise ValueError("Missing or changed fixed brand chip")
        for text in report.get("text", []):
            if text.get("highlight"):
                x, y = text["box"][0] + 2, text["bounds"][1] + 2
                actual = source.convert("RGB").getpixel((x, y))
                if max(abs(a - b) for a, b in zip(actual, expected)) > 12:
                    raise ValueError("Headline does not use the shared accent strip")
    if not report.get("text"):
        raise ValueError("Missing measured text layout")
    for text in report["text"]:
        x, y, right, bottom = text["box"]
        left, top, r, b = text["bounds"]
        if not (0 <= x <= left <= r <= right <= 1080 and 0 <= y <= top <= b <= bottom <= report["size"][1]):
            raise ValueError("Text overflows or clips its box")
        if contrast(text["foreground"], text["background"]) < MIN_CONTRAST:
            raise ValueError("Headline contrast is below threshold")
    if report["kind"] == "cover" and not report.get("photo"):
        raise ValueError("Cover photo missing")
    return report


def manifest(path):
    return json.loads(Path(path).with_suffix(".brand.json").read_text())
