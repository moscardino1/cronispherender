"""The only selectable Cronisphere visual template and its measured contract.

No provider, scheduling or editorial decisions live here. Both renderers use
these primitives; publication checks the contract against the actual pixels.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

VERSION = "cronisphere_white_on_black_v3"
LEGACY_VERSION = "cronisphere_blue_glass_v2"
CURRENT_THING = "cronisphere_current_thing_v4"
CURRENT_MASTHEAD = "CRONISPHERE"
SUPPORTED_VERSIONS = (VERSION, LEGACY_VERSION, CURRENT_THING)
CURRENT_PALETTE = {
    "newsprint": "#F2EAD8", "black": "#050505", "ink": "#111111", "white": "#FFFFFF",
    "red": "#D92B20", "blue": "#174EA6", "yellow": "#F4C20D",
}
CURRENT_FONTS = Path(__file__).resolve().parents[1] / "assets/brand-v4"
REEL_VOICE = {"id": "en-US-AndrewNeural", "rate": "+0%", "pitch": "+0Hz"}
HEADLINE_SURFACE = "#000000"
BACKGROUND = "#07090D"
ACCENT = "#65A9FF"  # Change the accent here only.
FOREGROUND = "#FFFFFF"
MUTED = "#B8C6D9"
HIGHLIGHT_OPACITY = 56
CAPTION_OPACITY = 225
FONT_FILE = Path(__file__).resolve().parents[1] / "assets/Roboto-Bold.ttf"
HEADLINE_WEIGHT, BODY_WEIGHT = 400, 300
CHIP_POSITION = (64, 72)
CHIP_SQUARE = (64, 76, 84, 96)
CHIP_FONT_SIZE = 28
MIN_CONTRAST = 4.5
TEMPLATE = "cronisphere"
LANES = ("TECH ORIGINS", "TECH FILES", "TECH SCANDALS", "DAILY BRIEF", "TECH, DRAWN")
# The centered square is more restrictive than a centered 4:5 feed crop.
# Keep editorial copy inside it so it also survives common profile crops.
REEL_CROP_SAFE = (64, 420, 1016, 1500)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tokens():
    return dict(version=VERSION, background=BACKGROUND, accent=ACCENT,
                foreground=FOREGROUND, muted=MUTED, highlight_opacity=HIGHLIGHT_OPACITY,
                headline_surface=HEADLINE_SURFACE,
                caption_opacity=CAPTION_OPACITY, font_sha256=sha(FONT_FILE),
                headline_weight=HEADLINE_WEIGHT, body_weight=BODY_WEIGHT,
                chip_position=list(CHIP_POSITION), chip_square=list(CHIP_SQUARE), chip_font_size=CHIP_FONT_SIZE)



def reel_voice(override=None):
    import os

    choices = (override, os.getenv("REEL_VOICE_ID"), os.getenv("YOUTUBE_TTS_VOICE"))
    if any(value and (not value.startswith("en-US-") or value != REEL_VOICE["id"]) for value in choices):
        raise ValueError("Reel voice must match the pinned en-US voice")
    return REEL_VOICE.copy()


def current_tokens():
    return {
        "version": CURRENT_THING, "masthead": CURRENT_MASTHEAD, "palette": CURRENT_PALETTE.copy(), "voice": REEL_VOICE.copy(),
        "fonts": {name: sha(CURRENT_FONTS / f"{name}.ttf") for name in ("news-serif", "condensed", "mono")},
        "caption_style": caption_style(CURRENT_THING), "caption_font_sha256": sha(FONT_FILE),
        "crop_safe": list(REEL_CROP_SAFE),
    }


def current_font(role, size):
    face = ImageFont.truetype(str(CURRENT_FONTS / f"{role}.ttf"), size, layout_engine=ImageFont.Layout.BASIC)
    if role == "news-serif":
        face.set_variation_by_axes([700])
    return face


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


def rgb(color):
    return Image.new("RGB", (1, 1), color).getpixel((0, 0))


def supported_tokens(value):
    # An exact previous contract is allowed for immutable approved queued media.
    # Arbitrary old versions or changed colors/font hashes still fail closed.
    legacy = {**tokens(), "version": LEGACY_VERSION, "headline_weight": 900}
    legacy.pop("headline_surface")
    return value == tokens() or value == legacy or (
        isinstance(value, dict) and value.get("version") == CURRENT_THING
        and value in (current_tokens(), {key: token for key, token in current_tokens().items() if key != "masthead"}))


def highlight_surface(version=VERSION):
    if version == VERSION:
        return HEADLINE_SURFACE
    pixel = Image.alpha_composite(Image.new("RGBA", (1, 1), BACKGROUND),
                                   Image.new("RGBA", (1, 1), (*rgb(ACCENT), HIGHLIGHT_OPACITY)))
    return "#" + "".join(f"{v:02X}" for v in pixel.getpixel((0, 0))[:3])


def caption_style(version=VERSION):
    """White captions on a dark black backing, readable over bright footage."""
    surface = CURRENT_PALETTE["black"] if version == CURRENT_THING else highlight_surface()
    brightest = Image.alpha_composite(Image.new("RGBA", (1, 1), FOREGROUND),
                Image.new("RGBA", (1, 1), (*rgb(surface), CAPTION_OPACITY)))
    worst = "#" + "".join(f"{v:02X}" for v in brightest.getpixel((0, 0))[:3])
    if contrast(FOREGROUND, worst) < MIN_CONTRAST:
        raise ValueError("Translucent captions fail contrast over bright footage")
    def ass(color, opacity=255):
        r, g, b = rgb(color)
        return f"&H{255-opacity:02X}{b:02X}{g:02X}{r:02X}"
    ink, plate = ass(FOREGROUND), ass(surface, CAPTION_OPACITY)
    margin = 275 if version == CURRENT_THING else 490
    return f"Style: Speech,Roboto,58,{ink},{ink},{plate},{plate},0,0,0,0,100,100,0,0,3,9,0,2,82,140,{margin},1"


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
    def __init__(self, size, kind, *, background=None):
        self.image = background if background is not None else Image.new("RGB", size, BACKGROUND)
        self.draw = ImageDraw.Draw(self.image)
        self.report = {"tokens": tokens(), "kind": kind, "size": list(size), "text": [], "photo": None}
        self.draw.rectangle((56, 61, 110 + self.draw.textlength("CRONISPHERE", font=font(CHIP_FONT_SIZE, heavy=True)), 117), fill=HEADLINE_SURFACE)
        self.draw.rectangle(CHIP_SQUARE, fill=ACCENT)
        self.text("CRONISPHERE", (98, 68, 440, 115), size=CHIP_FONT_SIZE, minimum=CHIP_FONT_SIZE, heavy=True)

    def text(self, text, box, *, size=80, minimum=32, heavy=False, highlight=False, fill=FOREGROUND, align="left"):
        x, y, right, bottom = box
        pad = 14 if highlight else 0
        for point in range(size, minimum - 1, -2):
            face = font(point, heavy=heavy)
            try:
                lines = wrap(self.draw, text, face, right - x - 2 * pad)
            except ValueError:
                continue
            height = (point + 16) * len(lines)
            if lines and y + height <= bottom:
                break
        else:
            raise ValueError(f"Text overflows its box: {str(text)[:90]}")
        color, back = (FOREGROUND, highlight_surface()) if highlight else (fill, BACKGROUND)
        if contrast(color, back) < MIN_CONTRAST:
            raise ValueError("Headline/text contrast is below the brand threshold")
        for line in lines:
            width = self.draw.textlength(line, font=face)
            line_x = x + pad + ((right - x - 2 * pad - width) / 2 if align == "center" else 0)
            strip = None
            if highlight:
                strip = [line_x - pad, y, line_x + width + pad, y + point + 10]
                self.draw.rectangle(strip, fill=back)
            else:
                # Check the brightest background under the glyphs, including
                # the closing card's translucent surface and soft blue light.
                region = self.image.crop((int(line_x), int(y), int(line_x + width + 1), int(y + point + 10)))
                back = "#" + "".join(f"{maximum:02X}" for _, maximum in region.getextrema())
                if contrast(color, back) < MIN_CONTRAST:
                    raise ValueError("Text contrast against its rendered surface is below threshold")
            text_y = y
            if highlight:
                glyph = self.draw.textbbox((0, 0), line, font=face, anchor="lt")
                text_y += (point + 10 - (glyph[3] - glyph[1])) / 2
            self.draw.text((line_x, text_y), line, font=face, fill=color, anchor="lt")
            bounds = self.draw.textbbox((line_x, text_y), line, font=face, anchor="lt")
            if not (x <= bounds[0] <= bounds[2] <= right and box[1] <= bounds[1] <= bounds[3] <= bottom):
                raise ValueError("Rendered glyphs clip their text box")
            self.report["text"].append(dict(text=line, box=list(box), bounds=list(bounds),
                size=point, weight=HEADLINE_WEIGHT if heavy else BODY_WEIGHT,
                foreground=color, background=back, contrast=contrast(color, back), highlight=highlight,
                highlight_box=strip, align=align))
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


def photo_layout(photo, *, subject_box=None, placement=None):
    """One real-photo composition shared by the opening and closing cards."""
    placement = placement or ("top" if int(sha(photo)[-2:], 16) % 2 == 0 else "bottom")
    if placement not in {"top", "bottom"}:
        raise ValueError("Cover text position must be top or bottom")
    center = (.5, .5)
    if subject_box is not None:
        left, top, right, bottom = subject_box
        if not 0 <= left < right <= 1 or not 0 <= top < bottom <= 1:
            raise ValueError("Invalid verified photo subject bounds")
        center = ((left + right) / 2, (top + bottom) / 2)
    with Image.open(photo) as source:
        source = source.convert("RGB")
        blurred = ImageOps.fit(source, (1080, 1920), centering=center).filter(ImageFilter.GaussianBlur(34))
        photo_height = 860
        sharp = ImageOps.fit(source, (1080, photo_height), centering=center, method=Image.Resampling.LANCZOS)
    # Preserve the real photo's colour; the black strips carry text contrast.
    wash = Image.new("RGBA", (1080, 1920), (0, 0, 0, 28))
    canvas = Image.alpha_composite(blurred.convert("RGBA"), wash).convert("RGB")
    top = 1060 if placement == "top" else 0
    canvas.paste(sharp, (0, top))
    return canvas, placement, [0, top, 1080, top + photo_height]


def render_cover(photo, title, destination, *, lane="TECH ORIGINS", size=(1080, 1920), date_label="", subject_box=None, placement=None):
    title = re.sub(r"\s+", " ", title).strip()
    if not 3 <= len(title.split()) <= 24 or not title.endswith((".", "!")):
        raise ValueError("Cover requires a factual full-sentence headline")
    if size[1] == 1920:
        background, placement, photo_box = photo_layout(photo, subject_box=subject_box, placement=placement)
        card = Card(size, "cover", background=background)
        label = "DAILY BRIEF" if lane.upper() == "AFTER THE CLOSE" else lane.upper()
        label_y = 460 if placement == "top" else 926
        title_y = 528 if placement == "top" else 994
        title_bottom = 1034 if placement == "top" else 1460
        label_text = label + (" / " + date_label if date_label else "")
        label_width = card.draw.textlength(label_text, font=font(28, heavy=True))
        card.draw.rectangle((64, label_y, min(1016, 92 + label_width), label_y + 44), fill=HEADLINE_SURFACE)
        card.text(label_text, (78, label_y + 5, 1002, label_y + 50), size=28, minimum=24, heavy=True)
        card.text(title, (64, title_y, 1016, title_bottom), size=106, minimum=52, heavy=True, highlight=True)
        card.report.update(layout="split_photo_cover_v2", placement=placement, crop_safe=list(REEL_CROP_SAFE))
        card.report["photo"] = {"sha256": sha(photo), "box": photo_box,
                                "kind": "real_topic_photo", "subject_box": subject_box}
        return card.save(destination)
    card = Card(size, "cover")
    card.text(lane.upper() + (" / " + date_label if date_label else ""),
              (64, 160, 1016, 220), size=28, minimum=24)
    card.text(title, (64, 255, 1016, 610), size=88, minimum=52, heavy=True, highlight=True)
    card.photo(photo, (64, 660, 1016, 1190), subject_box)
    return card.save(destination)


def render_slide(title, body, destination, *, photo=None, number=1, total=3):
    card = Card((1080, 1350), "slide")
    card.text(title, (64, 200, 1016, 540), size=78, minimum=48, heavy=True, highlight=True)
    card.text(body, (64, 595, 1016, 1110), size=46, minimum=34)
    card.text(f"{number:02d} / {total:02d}", (64, 1210, 1016, 1280), size=26, minimum=26, fill=ACCENT)
    return card.save(destination)


def drawn_background():
    """Use the renderer's phone artwork as a quiet, crop-safe brand backdrop."""
    from tools.tech_drawn_render import draw_frame
    scene={'id':1,'base_state':{'persistent_id':'phone','label':'none','heat':'low','game':'smooth',
                                'cross_section':False,'protection':False,'chip_activity':'low'},
           'events':[],'phrase_anchor':''}
    frame=draw_frame(scene,{'start':0,'end':1},[],0)
    art=frame.crop((240,450,840,1150)).resize((390,455),Image.Resampling.LANCZOS)
    canvas=Image.new('RGB',(1080,1920),BACKGROUND)
    canvas.paste(art,(345,1030))
    return canvas


def render_drawn_cover(destination, title, *, size=(1080,1920), date_label=''):
    if size != (1080,1920): raise ValueError('Drawn cover requires 1080x1920')
    title=re.sub(r'\s+',' ',str(title)).strip()
    if not 3<=len(title.split())<=24 or not title.endswith(('.', '!', '?')):
        raise ValueError('Drawn cover requires a complete factual title')
    card=Card(size,'cover',background=drawn_background())
    card.text('TECH, DRAWN' + (' / '+date_label if date_label else ''),
              (64,460,1016,520),size=28,minimum=24,heavy=True)
    card.text(title,(64,535,1016,1000),size=100,minimum=52,heavy=True,highlight=True)
    card.report.update(layout='drawn_cover_v1',lane='TECH, DRAWN',crop_safe=list(REEL_CROP_SAFE))
    return card.save(destination)


def render_drawn_end(destination, footer):
    card=Card((1080,1920),'series_end',background=drawn_background())
    card.text('TECH, DRAWN',(64,460,1016,640),size=96,minimum=60,heavy=True,highlight=True)
    card.text('new story every week',(64,660,1016,735),size=50,minimum=42,heavy=True,highlight=True)
    card.text('follow @cronispherenews',(64,765,1016,845),size=68,minimum=42,heavy=True,highlight=True)
    card.text(footer,(64,880,1016,940),size=22,minimum=18,heavy=True,highlight=True)
    card.report.update(lane='TECH, DRAWN',footer=footer,layout='drawn_series_v1',crop_safe=list(REEL_CROP_SAFE))
    return card.save(destination)


def render_end(destination, lane, footer, *, photo=None, subject_box=None, placement=None, private_archive=False):
    lane = "DAILY BRIEF" if lane.upper() == "AFTER THE CLOSE" else lane.upper()
    if lane not in LANES:
        raise ValueError("Unknown series lane")
    if photo is None:
        # Non-Reel callers can still produce a standalone identity card.
        background, placement, photo_box = Image.new("RGB", (1080, 1920), BACKGROUND), "top", None
    else:
        background, placement, photo_box = photo_layout(photo, subject_box=subject_box, placement=placement)
    card = Card((1080, 1920), "series_end", background=background)
    y = 460 if placement == "top" else 895
    card.text(lane, (64, y, 1016, y + 180), size=96, minimum=60, heavy=True, highlight=True)
    tagline = "new story every day"
    if private_archive:
        if lane != "TECH ORIGINS":
            raise ValueError("Private archive ending is restricted to Tech Origins")
        from tools.origins_archive_preview import PREVIEW_TAGLINE
        tagline = PREVIEW_TAGLINE
    card.text(tagline, (64, y + 200, 1016, y + 275), size=50, minimum=42, heavy=True, highlight=True)
    card.text("follow @cronispherenews", (64, y + 305, 1016, y + 385), size=68, minimum=42, heavy=True, highlight=True)
    card.text(footer, (64, y + 420, 1016, y + 480), size=22, minimum=18, heavy=True, highlight=True)
    card.report.update(lane=lane, footer=footer, layout="split_photo_series_v2", placement=placement,
                       crop_safe=list(REEL_CROP_SAFE))
    if photo is not None:
        card.report["photo"] = {"sha256": sha(photo), "box": photo_box,
                                "kind": "real_topic_photo", "subject_box": subject_box}
    return card.save(destination)



def require_matching_photo_layout(cover, ending):
    """The new closing card must use the opening's original photo and layout."""
    layouts = {"split_photo_cover_v1": "split_photo_series_v1", "split_photo_cover_v2": "split_photo_series_v2"}
    if cover.get("tokens", {}).get("version") == CURRENT_THING:
        if ending.get("layout") != "current_receipts" or cover.get("plan_sha256") != ending.get("plan_sha256"):
            raise ValueError("The cover and receipts must bind to the same collage plan")
        return
    if cover.get("layout") not in layouts:
        return  # Previously approved queued designs remain valid.
    if (ending.get("layout") != layouts[cover["layout"]]
            or cover.get("placement") != ending.get("placement")
            or not cover.get("photo") or cover.get("photo") != ending.get("photo")):
        raise ValueError("Closing card must use the opening cover's photo and placement")

def validate_card(path, report):
    if not supported_tokens(report.get("tokens")) or report.get("sha256") != sha(path):
        raise ValueError("Missing/stale shared-brand tokens or changed rendered pixels")
    if report["tokens"]["version"] == CURRENT_THING:
        from tools.brand_current import validate_card as validate_current_card
        return validate_current_card(path, report)
    surface = highlight_surface(report["tokens"]["version"])
    with Image.open(path) as source:
        if list(source.size) != report.get("size") or source.width != 1080:
            raise ValueError("Wrong branded canvas dimensions")
        pixel = source.convert("RGB").getpixel((70, 82))
        expected = Image.new("RGB", (1, 1), ACCENT).getpixel((0, 0))
        if max(abs(a - b) for a, b in zip(pixel, expected)) > 12:
            raise ValueError("Missing or changed fixed brand chip")
        for text in report.get("text", []):
            if text.get("highlight"):
                x, y = int(text["highlight_box"][0]) + 2, int(text["highlight_box"][1]) + 2
                actual = source.convert("RGB").getpixel((x, y))
                if text["background"] != surface or max(abs(a - b) for a, b in zip(actual, rgb(surface))) > 12:
                    raise ValueError("Headline does not use the shared highlight strip")
    if not report.get("text"):
        raise ValueError("Missing measured text layout")
    for text in report["text"]:
        x, y, right, bottom = text["box"]
        left, top, r, b = text["bounds"]
        if not (0 <= x <= left <= r <= right <= 1080 and 0 <= y <= top <= b <= bottom <= report["size"][1]):
            raise ValueError("Text overflows or clips its box")
        if contrast(text["foreground"], text["background"]) < MIN_CONTRAST:
            raise ValueError("Headline contrast is below threshold")
        if report.get("layout") in {"split_photo_cover_v2", "split_photo_series_v2", "drawn_cover_v1", "drawn_series_v1"} and text["text"] != "CRONISPHERE":
            if report.get("crop_safe") != list(REEL_CROP_SAFE):
                raise ValueError("Missing feed crop-safe layout")
            sx, sy, sr, sb = REEL_CROP_SAFE
            rect = text.get("highlight_box") or text["bounds"]
            if not (sx <= rect[0] <= rect[2] <= sr and sy <= rect[1] <= rect[3] <= sb):
                raise ValueError("Editorial text is clipped by the centered feed crop")
    if report["kind"] == "cover" and report.get('layout') != 'drawn_cover_v1' and not report.get("photo"):
        raise ValueError("Cover photo missing")
    return report


def manifest(path):
    return json.loads(Path(path).with_suffix(".brand.json").read_text())
