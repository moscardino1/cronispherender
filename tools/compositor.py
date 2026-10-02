"""
tools/compositor.py
High-end editorial compositor for Cronisphere.
Dynamic Luxury Conspiracy aesthetic — "The Intelligence Dossier".
"""

from __future__ import annotations
import os
import hashlib
import re
import random
import unicodedata
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFont
from tools.editorial_config import slot_label, style_metadata, style_palette
from tools.title_quality import terminal_fragment_error

# ── Design Tokens ─────────────────────────────────────────────────────────────
CANVAS_SIZE = (1080, 1350) # 4:5 Portrait format
GRID_SAFE_SIZE = (1080, 1080) # The central square visible in the profile grid

# Palettes: (Background, Accent/Text, Secondary)
PALETTES = [
    # 0: Deep Charcoal / Cream
    ((22, 20, 18), (250, 245, 235), (250, 245, 235, 120)),
    # 1: Midnight Intelligence / Gold Dust
    ((10, 18, 28), (225, 200, 160), (225, 200, 160, 120)),
    # 2: Blood Red Dossier / Vanilla
    ((30, 8, 10), (250, 235, 225), (250, 235, 225, 120)),
    # 3: Dark Olive / Sand (Military)
    ((16, 22, 16), (230, 225, 210), (230, 225, 210, 120)),
    # 4: Deep Purple / Lavender
    ((20, 10, 25), (230, 210, 250), (230, 210, 250, 120)),
    # 5: Industrial Blue / Cyan
    ((15, 25, 35), (200, 240, 250), (200, 240, 250, 120)),
]

STYLE_PALETTES = {
    "market_open": ((6, 18, 22), (104, 242, 198), (104, 242, 198, 135)),
    "ai_brief": ((235, 238, 232), (18, 22, 24), (210, 48, 52, 150)),
    "tech_signal": ((7, 22, 27), (112, 232, 255), (255, 210, 74, 150)),
    "hipster_tabloid": ((236, 230, 210), (231, 255, 68), (8, 8, 8, 220)),
    "hipster_field_report": ((214, 206, 186), (248, 64, 53), (22, 22, 22, 220)),
    "news_cut": ((246, 246, 241), (18, 22, 24), (204, 25, 34, 150)),
    "dossier": ((222, 217, 204), (16, 20, 22), (171, 40, 36, 150)),
    "signal": ((8, 14, 18), (120, 242, 220), (245, 245, 238, 150)),
    "studio_magazine": ((0, 0, 0), (255, 255, 255), (25, 28, 31, 170)),
    "data_pulse": ((5, 11, 13), (32, 230, 139), (245, 186, 56, 150)),
    "power_cover": ((4, 4, 5), (255, 255, 255), (255, 73, 73, 180)),
    "prediction_board": ((7, 12, 10), (32, 230, 139), (245, 245, 238, 160)),
    "market_meme": ((248, 248, 246), (18, 22, 24), (45, 62, 242, 190)),
    "power_shift": ((34, 8, 12), (255, 236, 214), (238, 65, 54, 160)),
    "night_dossier": ((9, 13, 24), (223, 198, 143), (116, 156, 214, 135)),
    "clean_editorial": ((255, 255, 255), (25, 28, 31), (127, 132, 246, 170)),
}

STYLE_METADATA = {
    "market_open": ("MARKET OPEN", "LIVE SIGNAL"),
    "ai_brief": ("AI LUNCH BRIEF", "ONE IDEA"),
    "tech_signal": ("TECH SIGNAL", "WHAT CHANGED"),
    "hipster_tabloid": ("TECH SIGNAL", "TABLOID CUT"),
    "hipster_field_report": ("FIELD REPORT", "SOURCE TAPE"),
    "news_cut": ("NEWS CUT", "FRONT PAGE"),
    "dossier": ("DOSSIER", "ANALYSIS FILE"),
    "signal": ("SIGNAL", "WHAT CHANGED"),
    "studio_magazine": ("TECH SIGNAL", "STUDIO CUT"),
    "data_pulse": ("DATA PULSE", "TODAY'S NUMBER"),
    "power_cover": ("POWER COVER", "FACE / CAPITAL"),
    "prediction_board": ("PREDICTION BOARD", "MARKET ODDS"),
    "market_meme": ("MARKET MEME", "SOCIAL ALPHA"),
    "power_shift": ("CAPITAL & POWER", "WHO WINS"),
    "night_dossier": ("NIGHT DOSSIER", "SECOND ORDER"),
    "clean_editorial": ("CRONISPHERE", "EDITORIAL"),
}

SCHEDULE_LABELS = {
    "market_open": "Market Open / 08:45",
    "ai_lunch": "AI Lunch / 12:45",
    "tech_signal": "Tech Signal / 14:15 ET",
    "power_close": "Power Close / 17:45",
    "night_dossier": "Night Dossier / 21:45",
    "daily_editorial": "Daily Editorial / 22:30",
    "schedule_announcement": "SCHEDULE / UPDATED",
}

# Paths
ASSETS_DIR = Path(__file__).parent.parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.png"
FONT_HEADLINE = ASSETS_DIR / "PlayfairDisplay.ttf"
FONT_BODY = ASSETS_DIR / "Roboto-Bold.ttf"

def _load_font(font_path: Path, size: int):
    try:
        return ImageFont.truetype(str(font_path), size)
    except Exception:
        return ImageFont.load_default()

def _get_random_palette():
    """Generate a random dark, premium palette."""
    # Background: very dark, low saturation
    h = random.random()
    s = random.uniform(0.1, 0.3)
    v = random.uniform(0.05, 0.1)
    
    # Simple HSL to RGB conversion for the very specific dark range
    import colorsys
    bg_rgb = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, s, v))
    
    # Accent: high brightness, low-ish saturation
    acc_rgb = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, 0.2, 0.95))
    sec_rgba = (acc_rgb[0], acc_rgb[1], acc_rgb[2], 120)
    
    return bg_rgb, acc_rgb, sec_rgba

def _get_palette_for_run(output_path: str, randomized: bool = True, visual_style: str = ""):
    """
    Pick a palette for the run. 
    If randomized=True, it generates a unique one for this specific run.
    """
    configured_palette = style_palette(visual_style)
    if configured_palette:
        return configured_palette

    if visual_style in STYLE_PALETTES:
        return STYLE_PALETTES[visual_style]

    if randomized:
        # We seed the random with the parent directory name (the run timestamp)
        # so all slides in the same run get the same random color.
        run_id = Path(output_path).parent.name
        random.seed(run_id)
        palette = _get_random_palette()
        # Reset seed for other parts of the app
        random.seed()
        return palette

    # Fallback to deterministic palette from predefined list
    try:
        run_id = Path(output_path).parent.name
        h = int(hashlib.md5(run_id.encode()).hexdigest(), 16)
        return PALETTES[h % len(PALETTES)]
    except Exception:
        return PALETTES[0]


_DISPLAY_TEXT_REPLACEMENTS = str.maketrans({
    "\u00a0": " ",   # no-break space
    "\u2007": " ",   # figure space
    "\u202f": " ",   # narrow no-break space
    "\u200b": " ",   # zero-width space
    "\u200c": " ",
    "\u200d": " ",
    "\ufeff": " ",
    "\u00ad": "",    # soft hyphen
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u02bc": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u2044": "/",
    "\ufffd": " ",
    "\u25a1": " ",
})


def _normalize_display_text(text: str) -> str:
    """Keep readable Italian text, remove hidden glyphs that render as tofu boxes."""
    text = unicodedata.normalize("NFKC", str(text)).translate(_DISPLAY_TEXT_REPLACEMENTS)
    text = "".join(" " if unicodedata.category(ch).startswith("C") else ch for ch in text)
    text = re.sub(r"cronosphere", "Cronisphere", text, flags=re.IGNORECASE)
    text = re.sub(r"([?!])\s*\.+", r"\1", text)
    text = re.sub(r"\.{2,}", ".", text)
    text = re.sub(r"([?!]){2,}", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_slide_text(text: str) -> str:
    """Rimuove prefissi inutili come 'SLIDE 1 (GANCIO):' o 'SLIDE 1:' ecc."""
    text = _normalize_display_text(text)
    text = re.sub(r'^SLIDE\s*\d+\s*(?:\([^)]*\))?\s*:\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'^Slide\s*\d+\s*-\s*', '', text, flags=re.IGNORECASE)
    text = _normalize_display_text(text)
    return re.sub(r"\.(?=(?:[\"')\]]*)$)", "", text).rstrip()


def _wrap_text_to_pixels(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> str:
    """Wrap text using the rendered font width instead of character estimates."""
    lines: list[str] = []
    current = ""

    for word in text.split():
        if draw.textlength(word, font=font) > max_width:
            if current:
                lines.append(current)
                current = ""
            lines.extend(_split_long_word_to_pixels(draw, word, font, max_width))
            continue

        candidate = f"{current} {word}".strip()
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue

        lines.append(current)
        current = word

    if current:
        lines.append(current)

    return "\n".join(lines)


def _split_long_word_to_pixels(
    draw: ImageDraw.ImageDraw,
    word: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    chunks: list[str] = []
    current = ""
    for char in word:
        candidate = current + char
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        chunks.append(current)
        current = char
    if current:
        chunks.append(current)
    return chunks or [word]


def composite_slide(
    slide_text: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None = None,
    total_slides: int = 3,
    bg_opacity: float = 0.4, # 0.0 to 1.0
    source_label: str = "",
) -> str:
    """
    Creates a premium editorial slide. Dynamic colors for grid aesthetics.
    """
    visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")
    bg_color, accent, secondary = _get_palette_for_run(
        output_path,
        randomized=True,
        visual_style=visual_style,
    )
    if visual_style in {
        "hipster_tabloid",
        "hipster_field_report",
        "news_cut",
        "dossier",
        "signal",
        "studio_magazine",
        "data_pulse",
        "power_cover",
        "prediction_board",
        "market_meme",
        "clean_editorial",
    }:
        return _composite_hipster_slide(
            slide_text=slide_text,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
            variant=visual_style,
        )

    # 1. Create Base Canvas
    img = Image.new("RGB", CANVAS_SIZE, color=bg_color)
    draw = ImageDraw.Draw(img, "RGBA")

    # 2. Add Background Image (optional) with Heavy Dossier Overlay
    if base_image_path and os.path.exists(base_image_path):
        try:
            bg = Image.open(base_image_path).convert("RGBA")
            w, h = bg.size
            target_aspect = 1080 / 1350
            current_aspect = w / h
            
            if current_aspect > target_aspect: # Image is wider than 4:5
                new_w = int(1350 * current_aspect)
                bg = bg.resize((new_w, 1350), Image.Resampling.LANCZOS)
                bg = bg.crop(((new_w - 1080) // 2, 0, (new_w + 1080) // 2, 1350))
            else: # Image is taller than 4:5
                new_h = int(1080 / current_aspect)
                bg = bg.resize((1080, new_h), Image.Resampling.LANCZOS)
                bg = bg.crop((0, (new_h - 1350) // 2, 1080, (new_h + 1350) // 2))
            
            # Apply transparency to the background image
            if bg_opacity < 1.0:
                alpha = bg.getchannel('A')
                alpha = alpha.point(lambda i: int(i * bg_opacity))
                bg.putalpha(alpha)

            # The lunch brief uses photography as a strong right-hand rail,
            # leaving the editorial copy on a clean paper-like field.
            if visual_style == "ai_brief":
                alpha = bg.getchannel("A")
                rail_mask = Image.new("L", CANVAS_SIZE, 0)
                rail_draw = ImageDraw.Draw(rail_mask)
                rail_draw.rectangle((760, 0, 1080, 1350), fill=255)
                alpha = Image.composite(alpha, Image.new("L", CANVAS_SIZE, 0), rail_mask)
                bg.putalpha(alpha)
            
            # Create a black background base for the transparency to layer onto
            base = Image.new("RGBA", CANVAS_SIZE, (bg_color[0], bg_color[1], bg_color[2], 255))
            base.paste(bg, (0, 0), bg)
            img = base.convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
            
            # Overall darkening for better contrast
            if visual_style == "ai_brief":
                darken_color = (245, 246, 240, 18)
            elif visual_style == "market_open":
                darken_color = (0, 12, 14, 82)
            elif visual_style == "power_shift":
                darken_color = (38, 0, 3, 88)
            elif visual_style == "night_dossier":
                darken_color = (2, 7, 18, 118)
            else:
                darken_color = (0, 0, 0, 120)
            darken = Image.new("RGBA", CANVAS_SIZE, darken_color)
            
            # Central and Bottom vignette - adjusted for 1350 height
            overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
            over_draw = ImageDraw.Draw(overlay)
            for y in range(1350):
                if visual_style == "ai_brief":
                    alpha = 0
                elif y > 675: # Bottom half
                    alpha = int(max(20, min(175, (y - 500) / 600 * 210)))
                else: # Top half
                    alpha = int(max(20, min(135, (500 - y) / 600 * 180)))
                
                over_draw.line([(0, y), (1080, y)], fill=(bg_color[0], bg_color[1], bg_color[2], alpha))
            
            temp_img = img.convert("RGBA")
            temp_img.alpha_composite(darken)
            temp_img.alpha_composite(overlay)
            img = temp_img.convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
        except Exception as e:
            print(f"Error in background processing: {e}")
            pass
    else:
        # Grid lines for 1350 height
        for x in range(0, 1080, 120):
            draw.line([(x, 0), (x, 1350)], fill=(accent[0], accent[1], accent[2], 8), width=1)
        for y in range(0, 1350, 120):
            draw.line([(0, y), (1080, y)], fill=(accent[0], accent[1], accent[2], 8), width=1)

    # 3. Conspiracy / Dossier Grid Elements (Adjusted for 1350)
    margin = 80
    frame_top = 180
    frame_bottom = 1250
    
    # Keep the AI brief's editorial furniture out of the photography rail.
    frame_right = 720 if visual_style == "ai_brief" else 1000
    draw.line([(margin, frame_top), (frame_right, frame_top)], fill=secondary, width=1)
    draw.line([(margin, frame_bottom), (frame_right, frame_bottom)], fill=secondary, width=1)
    
    if visual_style == "market_open":
        draw.rectangle((80, 205, 94, 1165), fill=accent)
        for y in range(240, 1160, 92):
            draw.line((120, y, 980, y), fill=(accent[0], accent[1], accent[2], 24), width=1)
    elif visual_style == "ai_brief":
        draw.rectangle((760, 0, 1080, 1350), fill=(210, 48, 52, 28))
        draw.ellipse((790, 205, 1010, 425), outline=(210, 48, 52, 180), width=8)
        draw.text(
            (900, 312),
            "AI",
            font=_load_font(FONT_HEADLINE, 150),
            fill=(210, 48, 52, 235),
            anchor="mm",
        )
    elif visual_style == "power_shift":
        draw.polygon([(0, 0), (330, 0), (0, 330)], fill=(238, 65, 54, 155))
        draw.rectangle((80, 1185, 1000, 1194), fill=accent)
    elif visual_style == "tech_signal":
        draw.rectangle((80, 1180, 1000, 1190), fill=(255, 210, 74, 210))
    else:
        cross_size = 15
        draw.line([(margin-cross_size, frame_top), (margin+cross_size, frame_top)], fill=accent, width=2)
        draw.line([(margin, frame_top-cross_size), (margin, frame_top+cross_size)], fill=accent, width=2)
        draw.line([(1000-cross_size, frame_top), (1000+cross_size, frame_top)], fill=accent, width=2)
        draw.line([(1000, frame_top-cross_size), (1000, frame_top+cross_size)], fill=accent, width=2)

    # 4. Brand Logo
    if LOGO_PATH.exists():
        try:
            logo = Image.open(LOGO_PATH).convert("RGBA")
            logo.thumbnail((90, 90), Image.Resampling.LANCZOS)
            
            logo_overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
            logo_overlay.paste(logo, (margin, 70), logo)
            
            temp_img = img.convert("RGBA")
            temp_img.alpha_composite(logo_overlay)
            img = temp_img.convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
        except Exception:
            pass

    # 5. Header / Intelligence Metadata
    meta_font = _load_font(FONT_BODY, 18)
    label_font = _load_font(FONT_BODY, 24)
    
    style_label, style_signal = STYLE_METADATA.get(
        visual_style,
        ("CLASSIFIED", "DATA STREAM"),
    )
    configured_metadata = style_metadata(visual_style)
    if configured_metadata:
        style_label, style_signal = configured_metadata
    if visual_style == "ai_brief":
        meta_font = _load_font(FONT_BODY, 16)
        label_font = _load_font(FONT_BODY, 21)
        draw.text((720, 75), "[ AI BRIEF // CRONISPHERE ]", font=meta_font, fill=secondary, anchor="ra")
        draw.text(
            (720, 100),
            f"{style_signal} // {slide_number}.{total_slides}",
            font=label_font,
            fill=accent,
            anchor="ra",
        )
    else:
        draw.text((1000, 75), f"[ {style_label} // CRONISPHERE ]", font=meta_font, fill=secondary, anchor="ra")
        draw.text((1000, 100), f"{style_signal} // {slide_number}.0{total_slides}", font=label_font, fill=accent, anchor="ra")

    # 6. Content Rendering with Dynamic Layout
    is_cover = (slide_number == 1)
    slide_text = _clean_slide_text(slide_text)
    
    if ":" in slide_text and slide_text.find(":") < 80:
        parts = slide_text.split(":", 1)
        title = parts[0].strip()
        body = parts[1].strip()
    else:
        parts = re.split(r"(?<=[.!?])\s+", slide_text.replace("\n", " "), maxsplit=1)
        title = parts[0] if parts else slide_text
        body = parts[1] if len(parts) > 1 else ""

    # --- Smart Font Scaling Logic ---
    # Cover geometry changes by editorial format to keep the grid varied.
    text_margin = 120 if is_cover else 100
    if visual_style == "market_open":
        text_margin = 145
    elif visual_style == "ai_brief":
        text_margin = 90
    elif visual_style == "power_shift":
        text_margin = 105
    elif visual_style == "tech_signal":
        text_margin = 105

    max_text_width = 1080 - (text_margin * 2)
    if visual_style == "ai_brief":
        max_text_width = 650
    
    # Grid safety for cover (1:1 center square is y=135 to 1215)
    if is_cover:
        safe_top = 135 + 120
        safe_bottom = 1215 - 120
    else:
        safe_top = 225
        safe_bottom = 1180
    
    safe_height = safe_bottom - safe_top
    
    # Starting Sizes
    t_size = 72 if is_cover else 65
    b_size = 48 if is_cover else 44
    align_mode = "center" if is_cover and visual_style == "night_dossier" else "left"
    if is_cover and visual_style == "market_open":
        t_size, b_size = 82, 44
    elif is_cover and visual_style == "ai_brief":
        t_size, b_size = 76, 38
    elif is_cover and visual_style == "power_shift":
        t_size, b_size = 88, 42
    elif is_cover and visual_style == "tech_signal":
        t_size, b_size = 78, 42
    
    # Iterative fit loop. Dense analysis slides may need substantially smaller
    # body text than covers; never stop shrinking while content still overflows.
    min_title_size = 32 if not is_cover else 38
    min_body_size = 20 if not is_cover else 26
    title_spacing = 15
    body_spacing = 12
    while True:
        title_font = _load_font(FONT_HEADLINE, t_size)
        body_font = _load_font(FONT_HEADLINE, b_size)
        
        # Wrap against the actual font metrics. Character-count estimates can
        # overflow badly with wide uppercase display type.
        title_wrapped = _wrap_text_to_pixels(draw, title, title_font, max_text_width)
        body_wrapped = (
            _wrap_text_to_pixels(draw, body, body_font, max_text_width)
            if body
            else ""
        )
        
        # Measure
        title_bbox = draw.multiline_textbbox(
            (0, 0), title_wrapped, font=title_font, spacing=title_spacing, align=align_mode
        )
        title_h = title_bbox[3] - title_bbox[1]
        
        body_h = 0
        if body_wrapped:
            body_bbox = draw.multiline_textbbox(
                (0, 0), body_wrapped, font=body_font, spacing=body_spacing, align=align_mode
            )
            body_h = body_bbox[3] - body_bbox[1] + 50
            
        total_h = title_h + body_h
        
        if total_h <= safe_height:
            break
        if t_size > min_title_size:
            t_size -= 2
        if b_size > min_body_size:
            b_size -= 2
        if t_size <= min_title_size and b_size <= min_body_size:
            # Last resort for unusually verbose model output: tighten leading.
            if body_spacing > 4:
                title_spacing = max(6, title_spacing - 2)
                body_spacing = max(4, body_spacing - 2)
                continue
            break

    # Vertical position
    if is_cover and visual_style == "night_dossier":
        # Perfectly centered in the 1080x1080 square
        y_cursor = 135 + (1080 - total_h) // 2
    elif is_cover and visual_style == "market_open":
        y_cursor = max(310, safe_top)
    elif is_cover and visual_style == "ai_brief":
        y_cursor = max(430, safe_top)
    elif is_cover and visual_style == "power_shift":
        y_cursor = max(360, safe_top)
    elif is_cover and visual_style == "tech_signal":
        y_cursor = max(320, safe_top)
    else:
        # Centered in the full 1350 height but clamped for safety
        y_cursor = (1350 - total_h) // 2
        y_cursor = max(safe_top, min(y_cursor, safe_bottom - total_h))

    # Helper for shadow (Supports both align modes)
    def draw_text_with_shadow(
        draw,
        x,
        y,
        text,
        font,
        fill,
        align="left",
        shadow_color=None,
        offset=None,
        spacing=12,
    ):
        if shadow_color is None:
            shadow_color = (255, 255, 255, 0) if visual_style == "ai_brief" else (0, 0, 0, 220)
        if offset is None:
            offset = (0, 0) if visual_style == "ai_brief" else (3, 3)
        anchor = "ma" if align == "center" else None
        # Shadow
        draw.multiline_text((x+offset[0], y+offset[1]), text, font=font, fill=shadow_color, 
                            spacing=spacing, align=align, anchor=anchor)
        # Main text
        draw.multiline_text((x, y), text, font=font, fill=fill, 
                            spacing=spacing, align=align, anchor=anchor)

    # Final Draw
    draw_x = 540 if is_cover and align_mode == "center" else text_margin
    if is_cover and visual_style == "tech_signal":
        box_top = y_cursor - 30
        box_bottom = y_cursor + title_h + 30
        draw.rectangle(
            (80, box_top, 1000, box_bottom),
            fill=(7, 22, 27, 150),
            outline=(112, 232, 255, 190),
            width=3,
        )
        for x in range(110, 1000, 145):
            draw.line(
                (x, box_top + 10, x, box_bottom - 10),
                fill=(112, 232, 255, 22),
                width=1,
            )

    draw_text_with_shadow(
        draw,
        draw_x,
        y_cursor,
        title_wrapped,
        font=title_font,
        fill=accent,
        align=align_mode,
        spacing=title_spacing,
    )
    if body_wrapped:
        y_cursor += title_h + (60 if is_cover else 50)
        draw_text_with_shadow(
            draw,
            draw_x,
            y_cursor,
            body_wrapped,
            font=body_font,
            fill=accent,
            align=align_mode,
            spacing=body_spacing,
        )

    # 7. Final Polish (Footer at 1350)
    handle_font = _load_font(FONT_BODY, 24)
    source_font = _load_font(FONT_BODY, 18)
    footer_y = 1350 - margin - 15
    source_text = _clean_source_label(source_label)
    if visual_style == "ai_brief":
        handle_font = _load_font(FONT_BODY, 20)
        draw.text((margin, footer_y), "@cronispherenews", font=handle_font, fill=secondary)
        draw.text(
            (720, footer_y),
            "AI / BUSINESS / POWER",
            font=handle_font,
            fill=secondary,
            anchor="ra",
        )
    else:
        draw.text((margin, footer_y), "SOURCE_ID: @cronispherenews", font=handle_font, fill=secondary)

        h_coord = hashlib.md5(output_path.encode()).hexdigest()
        coord = f"LAT: {int(h_coord[:2], 16)}.X // LNG: -{int(h_coord[2:4], 16)}.Y"
        draw.text((1000, footer_y), coord, font=handle_font, fill=secondary, anchor="ra")

    if source_text and slide_number == total_slides:
        source_max_width = 860 if visual_style == "ai_brief" else 920
        source_x = margin
        source_y = 1188
        source_wrapped = _wrap_text_to_pixels(draw, source_text, source_font, source_max_width)
        source_box = draw.multiline_textbbox((0, 0), source_wrapped, font=source_font, spacing=5)
        source_height = source_box[3] - source_box[1]
        draw.rounded_rectangle(
            (
                source_x - 14,
                source_y - 10,
                source_x + source_max_width + 14,
                source_y + source_height + 14,
            ),
            radius=8,
            fill=(0, 0, 0, 88) if visual_style != "ai_brief" else (255, 255, 255, 165),
        )
        draw.multiline_text(
            (source_x, source_y),
            source_wrapped,
            font=source_font,
            fill=secondary,
            spacing=5,
        )

    # Save
    img.save(output_path, "PNG")
    return output_path


def _clean_source_label(text: str) -> str:
    text = _clean_slide_text(text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    return text[:180].rstrip(" ,;:-")


def _schedule_header_label(default: str = "") -> str:
    slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "").strip()
    configured_label = slot_label(slot, "")
    if configured_label:
        return configured_label
    if slot in SCHEDULE_LABELS:
        return SCHEDULE_LABELS[slot]
    return default


def _composite_hipster_slide(
    slide_text: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
    variant: str,
) -> str:
    title, body = _split_slide_title_body(slide_text)
    display_title = title if variant in {"clean_editorial", "studio_magazine"} else _hipster_display_title(title, body)
    has_real_cover_image = bool(base_image_path and os.path.exists(base_image_path))
    if (
        slide_number == 1
        and os.getenv("CRONISPHERE_COVER_TREATMENT", "").strip() == "full_image"
        and has_real_cover_image
        and variant in {"hipster_tabloid", "hipster_field_report", "signal"}
    ):
        image = _render_full_image_cover(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
            variant=variant,
        )
        image.save(output_path, "PNG")
        return output_path

    if variant == "news_cut":
        image = _render_news_cut(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "dossier":
        image = _render_dossier(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "signal":
        image = _render_signal(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "studio_magazine":
        image = _render_studio_magazine(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "data_pulse":
        image = _render_data_pulse(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "power_cover":
        image = _render_power_cover(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "prediction_board":
        image = _render_prediction_board(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "market_meme":
        image = _render_market_meme(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "clean_editorial":
        image = _render_clean_editorial(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    elif variant == "hipster_field_report":
        image = _render_hipster_field_report(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    else:
        image = _render_hipster_tabloid(
            title=display_title,
            body=body,
            slide_number=slide_number,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    image.save(output_path, "PNG")
    return output_path


def _format_source_for_footer(draw: ImageDraw.ImageDraw, source_label: str, max_width: int) -> str:
    source = _clean_source_label(source_label)
    if not source:
        return ""
    return _shorten_for_width(draw, source, _load_font(FONT_BODY, 19), max_width)


def _clean_editorial_internal_layout() -> dict[str, tuple[int, int, int, int]]:
    return {
        "top_bar": (0, 0, 1080, 162),
        "top_rule": (66, 162, 1080, 186),
        "page_tag": (910, 50, 1006, 104),
        "content": (108, 226, 1006, 1190),
        "title": (108, 244, 1006, 410),
        "source": (108, 1184, 724, 1230),
        "footer": (66, 1252, 1080, 1350),
    }


def _clean_editorial_cover_layout() -> dict[str, tuple[int, int, int, int]]:
    return {
        "top_bar": (0, 0, 1080, 204),
        "page_tag": (936, 48, 1022, 118),
        "content": (74, 220, 1022, 914),
        "bottom_panel": (0, 936, 1080, 1350),
        "deck": (74, 1018, 1022, 1216),
        "footer": (74, 1248, 1022, 1300),
    }


def _render_clean_editorial(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    variant = _clean_editorial_variant()
    paper = variant["pastel"] if slide_number > 1 else variant["paper"]
    ink = variant["ink"]
    accent = variant["accent"]
    bar = variant["bar"]
    soft = variant["muted"]
    label = _schedule_header_label("CRONISPHERE").upper()
    clean_title_font = FONT_BODY

    if slide_number == 1:
        return _render_clean_editorial_cover(
            title=title,
            body=body,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
            label=label,
            variant=variant,
        )

    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")
    layout = _clean_editorial_internal_layout()
    margin = layout["content"][0]
    content_right = layout["content"][2]
    content_width = content_right - margin

    draw.rectangle(layout["top_bar"], fill=bar)
    draw.rectangle((0, 0, 52, 1350), fill=accent)
    draw.rectangle((52, 0, 66, 1350), fill=(25, 28, 31, 235))
    draw.rectangle(layout["top_rule"], fill=(25, 28, 31, 235))

    label_font = _load_font(FONT_BODY, 24)
    page_box = layout["page_tag"]
    max_tag_w = page_box[0] - margin - 24
    tag_w = min(max_tag_w, int(draw.textlength(label, font=label_font)) + 58)
    draw.rectangle((margin, 50, margin + tag_w, 104), fill=ink)
    draw.rectangle((margin + 18, 66, margin + 30, 88), fill=bar)
    draw.text((margin + 44, 63), label, font=label_font, fill=paper)
    draw.rectangle(page_box, fill=ink)
    draw.text(((page_box[0] + page_box[2]) // 2, 65), f"{slide_number}/{total_slides}", font=_load_font(FONT_BODY, 20), fill=paper, anchor="ma")
    draw.line((margin, 126, content_right, 126), fill=(25, 28, 31, 185), width=4)

    y = layout["title"][1]
    if title:
        title_text = title.upper()
        title_wrap_width = content_width - 44
        title_font = _fit_highlight_font_for_box(
            draw,
            title_text,
            clean_title_font,
            48,
            28,
            title_wrap_width,
            150,
            spacing=7,
            pad_y=8,
        )
        title_wrapped = _wrap_text_to_pixels(draw, title_text, title_font, title_wrap_width)
        draw.rectangle((margin - 14, y - 18, min(content_right, margin + 680), y - 6), fill=accent)
        y = _draw_highlighted_lines(
            draw,
            title_wrapped,
            title_font,
            x=margin,
            y=y,
            max_width=content_width,
            text_fill=paper,
            highlight_fill=ink,
            spacing=7,
            pad_x=18,
            pad_y=8,
        ) + 44

    body_text = body.strip() or title.strip()
    reserve_bottom = layout["source"][1] - 22 if source_label and slide_number == total_slides else layout["footer"][1] - 40
    body_height = max(200, reserve_bottom - y)
    body_font = _fit_font_for_box(draw, body_text, FONT_BODY, 40, 22, content_width, body_height, spacing=11)
    body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, content_width)
    draw.multiline_text((margin, y), body_wrapped, font=body_font, fill=ink, spacing=11)

    if source_label and slide_number == total_slides:
        source = _format_source_for_footer(draw, source_label, 850)
        source_box = layout["source"]
        draw.rectangle(source_box, fill=(25, 28, 31, 235))
        draw.text((source_box[0] + 18, source_box[1] + 13), source, font=_load_font(FONT_BODY, 18), fill=paper)

    draw.rectangle(layout["footer"], fill=(25, 28, 31, 244))
    draw.rectangle((66, layout["footer"][1], 258, layout["footer"][3]), fill=accent)
    draw.text((108, 1282), "CRONISPHERE", font=_load_font(FONT_BODY, 19), fill=ink)
    draw.text((content_right, 1282), "READ THE MECHANISM", font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 210), anchor="ra")
    return _add_print_noise(canvas.convert("RGB"), 3)


def _render_clean_editorial_cover(
    title: str,
    body: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
    label: str,
    variant: dict,
) -> Image.Image:
    ink = variant["ink"]
    cream = variant["paper"]
    accent = variant["accent"]
    bar = variant["bar"]
    title_x = variant["title_x"]
    title_y = variant["title_y"]
    layout = _clean_editorial_cover_layout()
    title_width = max(560, layout["content"][2] - title_x)

    canvas = _clean_cover_photo(base_image_path)
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle(layout["top_bar"], fill=bar)
    draw.rectangle((0, 0, 44, 1350), fill=accent)
    draw.rectangle((44, 0, 58, 1350), fill=(25, 28, 31, 238))
    draw.rectangle(layout["bottom_panel"], fill=(25, 28, 31, 238))
    draw.rectangle((0, layout["bottom_panel"][1], 1080, layout["bottom_panel"][1] + 18), fill=accent)

    label_font = _load_font(FONT_BODY, 24)
    tag_w = min(760, int(draw.textlength(label, font=label_font)) + 132)
    draw.rectangle((74, 48, 74 + tag_w, 118), fill=ink)
    _paste_logo(canvas, (94, 62), max_size=(40, 40), invert=True)
    draw.text((152, 66), label, font=label_font, fill=cream)
    page_box = layout["page_tag"]
    draw.rectangle(page_box, fill=ink)
    draw.text(((page_box[0] + page_box[2]) // 2, page_box[1] + 19), "01", font=_load_font(FONT_BODY, 28), fill=cream, anchor="ma")
    draw.rectangle((74, 144, 1022, 150), fill=(25, 28, 31, 150))
    draw.rectangle((74, 164, 288, 172), fill=ink)

    title_text = title.upper()
    title_wrap_width = max(420, title_width - 48)
    title_font = _fit_highlight_font_for_box(
        draw,
        title_text,
        FONT_BODY,
        58,
        32,
        title_wrap_width,
        280,
        spacing=9,
        pad_y=8,
    )
    title_wrapped = _wrap_text_to_pixels(draw, title_text, title_font, title_wrap_width)
    _title_bottom = _draw_highlighted_lines(
        draw,
        title_wrapped,
        title_font,
        x=title_x,
        y=title_y,
        max_width=title_width + 44,
        text_fill=cream,
        highlight_fill=ink,
        spacing=9,
        pad_x=20,
        pad_y=8,
    )

    body_text = _clean_cover_deck_text(body)
    if body_text:
        deck_x = variant["deck_x"]
        deck_text_x = deck_x + 24
        deck_width = min(856 if deck_x < 120 else 756, layout["content"][2] - deck_text_x)
        body_font = _fit_font_for_box(draw, body_text, FONT_BODY, 39, 27, deck_width, 168, spacing=10)
        body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, deck_width)
        deck_y = layout["deck"][1]
        draw.rectangle((deck_x - 34, deck_y - 12, deck_x - 20, min(layout["deck"][3], deck_y + 172)), fill=accent)
        draw.multiline_text((deck_text_x, deck_y), body_wrapped, font=body_font, fill=(255, 255, 255, 238), spacing=10)

    draw.text((74, 1260), "CRONISPHERE", font=_load_font(FONT_BODY, 19), fill=(255, 255, 255, 205))
    source = _clean_source_label(source_label)
    if source:
        draw.text(
            (1022, 1262),
            _shorten_for_width(draw, source, _load_font(FONT_BODY, 17), 560),
            font=_load_font(FONT_BODY, 17),
            fill=(255, 255, 255, 170),
            anchor="ra",
        )
    return _add_print_noise(canvas.convert("RGB"), 4)


def _clean_cover_deck_text(text: str, max_words: int = 16) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip(" .,:;")
    if not cleaned:
        return ""
    cleaned = re.sub(
        r"\s*[-–—]\s*(?:Reuters|Bloomberg(?:\.com)?|Financial Times|FT|WSJ|The Wall Street Journal|"
        r"The New York Times|NYT|The Washington Post|TechCrunch|The Verge|Wired|MIT Technology Review|"
        r"The Economist)\b[^.!?]*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" .,:;")
    first_sentence = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)[0].strip(" .,:;")
    if first_sentence:
        cleaned = first_sentence
    fragments = [
        part.strip(" .,:;")
        for part in re.split(r"\s+[–—-]\s+|;\s+|:\s+|\bmentre\b|\bma\b", cleaned)
        if part.strip(" .,:;")
    ]
    for fragment in fragments:
        words = fragment.split()
        candidate = _trim_cover_deck_candidate(fragment, max_words)
        if 6 <= len(words) <= max_words and not terminal_fragment_error(candidate, field="testo"):
            cleaned = candidate
            break
    else:
        cleaned = _trim_cover_deck_candidate(cleaned, max_words)
        while terminal_fragment_error(cleaned, field="testo"):
            words = cleaned.split()
            if len(words) <= 6:
                return ""
            cleaned = " ".join(words[:-1]).strip(" .,:;")
    if cleaned and not re.search(r"[.!?]$", cleaned):
        cleaned += "."
    return cleaned


def _trim_cover_deck_candidate(text: str, max_words: int) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip(" .,:;")
    words = cleaned.split()
    if len(words) > max_words:
        cleaned = " ".join(words[:max_words]).strip(" ,;:-.")
    return cleaned


def _clean_editorial_variant() -> dict:
    slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "").strip()
    def variant(accent: tuple[int, int, int, int], title_x: int, title_y: int, deck_x: int) -> dict:
        return {
            "accent": accent,
            "bar": _pastel_rgba(accent, strength=0.72),
            "pastel": _pastel_rgba(accent, strength=0.18),
            "title_x": title_x,
            "title_y": title_y,
            "deck_x": deck_x,
        }

    base = {
        "paper": (255, 255, 255, 255),
        "ink": (25, 28, 31, 255),
        "muted": (25, 28, 31, 178),
        "rule": (25, 28, 31, 82),
        "footer": (25, 28, 31, 150),
    }
    variants = {
        "market_open": variant((127, 132, 246, 255), 58, 560, 58),
        "ai_lunch": variant((88, 216, 246, 255), 134, 540, 134),
        "tech_signal": variant((178, 140, 255, 255), 276, 590, 276),
        "power_close": variant((246, 190, 114, 255), 58, 700, 58),
        "night_dossier": variant((109, 156, 255, 255), 168, 672, 168),
        "daily_editorial": variant((145, 232, 201, 255), 96, 628, 96),
    }
    layout = variants.get(slot, variant((127, 132, 246, 255), 58, 610, 58))
    return {**base, **layout}


def _pastel_rgba(color: tuple[int, int, int, int], strength: float = 0.18) -> tuple[int, int, int, int]:
    r, g, b = color[:3]
    return (
        int(255 * (1 - strength) + r * strength),
        int(255 * (1 - strength) + g * strength),
        int(255 * (1 - strength) + b * strength),
        255,
    )


def _clean_cover_photo(base_image_path: str | None) -> Image.Image:
    if base_image_path and os.path.exists(base_image_path):
        try:
            with Image.open(base_image_path) as source:
                photo = _cover_resize_rgba(source, CANVAS_SIZE)
            photo = ImageEnhance.Contrast(photo).enhance(1.06)
            photo = ImageEnhance.Color(photo).enhance(0.86)
            return photo
        except Exception:
            pass

    photo = Image.effect_noise(CANVAS_SIZE, 42).convert("L")
    canvas = Image.merge("RGBA", (photo, photo, photo, Image.new("L", CANVAS_SIZE, 255)))
    tint = Image.new("RGBA", CANVAS_SIZE, (34, 37, 38, 210))
    canvas.alpha_composite(tint)
    return canvas


def _render_studio_magazine(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    if slide_number == 1:
        return _render_studio_magazine_cover(
            title=title,
            body=body,
            output_path=output_path,
            base_image_path=base_image_path,
            total_slides=total_slides,
            source_label=source_label,
        )
    return _render_studio_magazine_internal(
        title=title,
        body=body,
        slide_number=slide_number,
        output_path=output_path,
        base_image_path=base_image_path,
        total_slides=total_slides,
        source_label=source_label,
    )


def _render_studio_magazine_cover(
    title: str,
    body: str,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    black = (0, 0, 0, 255)
    paper = (255, 255, 255, 255)
    ink = (0, 0, 0, 255)
    muted = (255, 255, 255, 185)
    canvas = Image.new("RGBA", CANVAS_SIZE, black)
    draw = ImageDraw.Draw(canvas, "RGBA")

    photo_h = 930
    photo = _studio_photo(base_image_path, (1080, photo_h), darken=18)
    canvas.alpha_composite(photo, (0, 0))
    draw.rectangle((0, photo_h - 38, 1080, 1350), fill=black)

    label = _schedule_header_label("TECH SIGNAL / 15:15").upper()
    label_font = _load_font(FONT_BODY, 24)
    label_w = min(700, int(draw.textlength(label, font=label_font)) + 42)
    draw.rectangle((34, 34, 34 + label_w, 88), fill=paper)
    draw.text((55, 50), label, font=label_font, fill=ink)
    draw.text((1016, 50), f"01/{total_slides}", font=_load_font(FONT_BODY, 24), fill=paper, anchor="ra")

    title_text = re.sub(r"\s+", " ", title).strip(" .,:;")
    if title_text:
        title_font = _fit_highlight_font_for_box(
            draw,
            title_text,
            FONT_BODY,
            82,
            44,
            970,
            296,
            spacing=-2,
            pad_y=5,
        )
        title_wrapped = _wrap_text_to_pixels(draw, title_text, title_font, 970)
        title_bottom = _draw_highlighted_lines(
            draw,
            title_wrapped,
            title_font,
            x=18,
            y=718,
            max_width=1040,
            text_fill=ink,
            highlight_fill=paper,
            spacing=-2,
            pad_x=16,
            pad_y=5,
        )
    else:
        title_bottom = 790

    # Reader-explainer copy has already passed sentence/length checks. Rewriting
    # here can cut "U.S." or the final word of a valid 16-word subtitle.
    deck = (body.strip() if os.getenv("CRONISPHERE_EDITORIAL_FORMAT") == "reader_explainer"
            else _clean_cover_deck_text(body, max_words=15))
    if deck:
        deck_right = 1030
        deck_x = 260 if int(hashlib.md5(output_path.encode()).hexdigest()[:2], 16) % 2 else 92
        deck_w = deck_right - deck_x
        deck_font = _fit_font_for_box(draw, deck, FONT_BODY, 38, 26, deck_w - 44, 190, spacing=8)
        deck_wrapped = _wrap_text_to_pixels(draw, deck, deck_font, deck_w - 44)
        deck_bbox = draw.multiline_textbbox((0, 0), deck_wrapped, font=deck_font, spacing=8)
        deck_h = deck_bbox[3] - deck_bbox[1]
        deck_y = max(994, min(1118, title_bottom + 26))
        deck_bottom = min(1242, deck_y + deck_h + 42)
        draw.rectangle((deck_x, deck_y, deck_right, deck_bottom), fill=paper)
        draw.multiline_text(
            (deck_x + 22, deck_y + 18 - deck_bbox[1]),
            deck_wrapped,
            font=deck_font,
            fill=ink,
            spacing=8,
        )

    draw.text((54, 1272), "CRONISPHERE", font=_load_font(FONT_BODY, 20), fill=muted)
    source = _clean_source_label(source_label)
    if source:
        source_font = _load_font(FONT_BODY, 17)
        draw.text(
            (1026, 1274),
            _shorten_for_width(draw, source, source_font, 560),
            font=source_font,
            fill=(255, 255, 255, 150),
            anchor="ra",
        )
    return _add_print_noise(canvas, 4)


def _render_studio_magazine_internal(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    black = (0, 0, 0, 255)
    paper = (255, 255, 255, 255)
    ink = (0, 0, 0, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, black)
    draw = ImageDraw.Draw(canvas, "RGBA")

    label = _schedule_header_label("TECH SIGNAL / 15:15").upper()
    draw.text((42, 38), label, font=_load_font(FONT_BODY, 22), fill=(255, 255, 255, 205))
    draw.text((1038, 38), f"{slide_number:02d}/{total_slides}", font=_load_font(FONT_BODY, 22), fill=(255, 255, 255, 205), anchor="ra")

    layout_mode = _studio_layout_mode(output_path, slide_number)
    if layout_mode == "bottom":
        photo = _studio_photo(base_image_path, (660, 410), darken=8)
        canvas.alpha_composite(photo, (378, 858))
        draw.rectangle((28, 96, 1018, 836), fill=paper)
        text_box = (58, 126, 984, 806)
    elif layout_mode == "top":
        photo = _studio_photo(base_image_path, (984, 408), darken=4)
        canvas.alpha_composite(photo, (48, 96))
        draw.rectangle((48, 430, 1032, 1194), fill=paper)
        text_box = (82, 462, 998, 1162)
    elif layout_mode == "left":
        photo = _studio_photo(base_image_path, (390, 610), darken=8)
        canvas.alpha_composite(photo, (48, 430))
        draw.rectangle((478, 96, 1032, 1194), fill=paper)
        text_box = (518, 142, 992, 1148)
    elif layout_mode == "right":
        photo = _studio_photo(base_image_path, (390, 610), darken=8)
        canvas.alpha_composite(photo, (642, 430))
        draw.rectangle((48, 96, 596, 1194), fill=paper)
        text_box = (82, 142, 562, 1148)
    else:  # center
        photo = _studio_photo(base_image_path, (650, 360), darken=6)
        canvas.alpha_composite(photo, (215, 104))
        draw.rectangle((76, 510, 1004, 1194), fill=paper)
        text_box = (112, 552, 968, 1154)

    _draw_studio_copy_block(
        draw=draw,
        title=title,
        body=body,
        box=text_box,
        title_start=50 if slide_number == 2 else 46,
        body_start=40 if slide_number == 2 else 38,
    )

    if source_label and slide_number == total_slides:
        source = _format_source_for_footer(draw, source_label, 700)
        draw.text((42, 1254), source, font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 170))
    else:
        draw.text((42, 1254), "CRONISPHERE / READ THE MECHANISM", font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 165))
    draw.text((1038, 1254), hashlib.md5(output_path.encode()).hexdigest()[:8].upper(), font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 135), anchor="ra")
    return _add_print_noise(canvas, 3)


def _studio_layout_mode(output_path: str, slide_number: int) -> str:
    """Rotate studio compositions while staying stable for a given run."""
    modes = ("top", "right", "bottom", "left", "center")
    seed = int(hashlib.md5(output_path.rsplit("/", 1)[0].encode()).hexdigest()[:8], 16)
    return modes[(seed + max(0, slide_number - 2)) % len(modes)]


def _draw_studio_copy_block(
    draw: ImageDraw.ImageDraw,
    title: str,
    body: str,
    box: tuple[int, int, int, int],
    title_start: int,
    body_start: int,
) -> None:
    x1, y1, x2, y2 = box
    width = x2 - x1
    title_text = re.sub(r"\s+", " ", str(title or "")).strip(" .,:;")
    body_text = re.sub(r"\s+", " ", str(body or "")).strip()

    cursor = y1
    if title_text:
        title_font = _fit_font_for_box(draw, title_text, FONT_BODY, title_start, 30, width, 146, spacing=4)
        title_wrapped = _wrap_text_to_pixels(draw, title_text, title_font, width)
        title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=4)
        draw.multiline_text((x1, cursor - title_bbox[1]), title_wrapped, font=title_font, fill=(0, 0, 0, 255), spacing=4)
        cursor += (title_bbox[3] - title_bbox[1]) + 26

    if body_text:
        remaining_h = max(180, y2 - cursor)
        body_font = _fit_font_for_box(draw, body_text, FONT_BODY, body_start, 22, width, remaining_h, spacing=9)
        body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, width)
        body_bbox = draw.multiline_textbbox((0, 0), body_wrapped, font=body_font, spacing=9)
        body_y = min(cursor, y2 - (body_bbox[3] - body_bbox[1]))
        draw.multiline_text((x1, body_y - body_bbox[1]), body_wrapped, font=body_font, fill=(0, 0, 0, 255), spacing=9)


def _studio_photo(base_image_path: str | None, size: tuple[int, int], darken: int = 0) -> Image.Image:
    if base_image_path and os.path.exists(base_image_path):
        try:
            with Image.open(base_image_path) as source:
                photo = _cover_resize_rgba(source, size)
            photo = ImageEnhance.Contrast(photo).enhance(1.08)
            photo = ImageEnhance.Color(photo).enhance(0.9)
        except Exception:
            photo = Image.new("RGBA", size, (38, 44, 48, 255))
            _draw_geometric_photo_fallback(ImageDraw.Draw(photo, "RGBA"), size)
    else:
        photo = Image.new("RGBA", size, (38, 44, 48, 255))
        _draw_geometric_photo_fallback(ImageDraw.Draw(photo, "RGBA"), size)
    if darken:
        photo.alpha_composite(Image.new("RGBA", size, (0, 0, 0, darken)))
    return photo


def _render_news_cut(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    paper = (247, 247, 242, 255)
    ink = (18, 22, 24, 255)
    red = (201, 26, 34, 255)
    muted = (111, 116, 116, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    margin = 70
    draw.rectangle((0, 0, 1080, 92), fill=ink)
    _paste_logo(canvas, (margin, 24), max_size=(54, 54), invert=True)
    draw.text((140, 34), "CRONISPHERE", font=_load_font(FONT_BODY, 28), fill=paper)
    draw.text((1010, 36), f"{slide_number}/{total_slides}", font=_load_font(FONT_BODY, 22), fill=paper, anchor="ra")

    label = _schedule_header_label("NEWS CUT").upper()
    draw.text((margin, 124), label, font=_load_font(FONT_BODY, 24), fill=red)
    draw.line((margin, 162, 1010, 162), fill=ink, width=3)

    photo_height = 438 if slide_number == 1 else 360
    photo = _field_photo_block(base_image_path, height=photo_height)
    canvas.alpha_composite(photo, (margin, 190))
    draw.rectangle((margin, 190, 890, 190 + photo_height), outline=ink, width=3)
    draw.rectangle((912, 190, 1010, 190 + photo_height), fill=red if slide_number == 1 else ink)
    draw.text((961, 210), "FILE", font=_load_font(FONT_BODY, 20), fill=paper, anchor="ma")
    draw.text(
        (961, 190 + photo_height - 48),
        f"0{slide_number}",
        font=_load_font(FONT_HEADLINE, 42),
        fill=paper,
        anchor="ma",
    )

    text_top = 190 + photo_height + 34
    title_font = _fit_font_for_box(draw, title.upper(), FONT_HEADLINE, 72 if slide_number == 1 else 58, 30, 940, 170, spacing=4)
    title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, 940)
    title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=4)
    draw.multiline_text((margin, text_top), title_wrapped, font=title_font, fill=ink, spacing=4)
    title_bottom = text_top + title_bbox[3]

    body_top = title_bottom + _news_cut_title_body_gap(slide_number)
    reserve_bottom = 1168 if source_label and slide_number == total_slides else 1220
    body_font = _fit_font_for_box(draw, body, FONT_BODY, 31, 18, 900, max(80, reserve_bottom - body_top), spacing=8)
    body_wrapped = _wrap_text_to_pixels(draw, body, body_font, 900)
    draw.multiline_text((margin, body_top), body_wrapped, font=body_font, fill=ink, spacing=8)

    if source_label and slide_number == total_slides:
        source = _format_source_for_footer(draw, source_label, 860)
        draw.rectangle((margin, 1182, 1010, 1228), fill=ink)
        draw.text((92, 1194), source, font=_load_font(FONT_BODY, 19), fill=paper)

    draw.line((margin, 1260, 1010, 1260), fill=(18, 22, 24, 80), width=2)
    draw.text((margin, 1278), "@cronispherenews / editorial brief", font=_load_font(FONT_BODY, 18), fill=muted)
    return _add_print_noise(canvas, 4)


def _news_cut_title_body_gap(slide_number: int) -> int:
    return 46 if slide_number == 1 else 38


def _render_dossier(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    paper = (222, 217, 204, 255)
    ink = (16, 20, 22, 255)
    red = (171, 40, 36, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((46, 46, 1034, 1304), outline=ink, width=3)
    draw.rectangle((70, 72, 1010, 132), fill=ink)
    draw.text((92, 90), f"CRONISPHERE / {_schedule_header_label('DOSSIER')}", font=_load_font(FONT_BODY, 22), fill=paper)
    draw.text((990, 90), f"PAGE {slide_number:02d}", font=_load_font(FONT_BODY, 22), fill=paper, anchor="ra")

    photo_height = 330 if slide_number == 1 else 280
    photo = _field_photo_block(base_image_path, height=photo_height)
    photo = photo.rotate(-1 if slide_number % 2 else 1, expand=True)
    canvas.alpha_composite(photo, (108, 176))
    draw.line((90, 170 + photo_height, 992, 140 + photo_height), fill=red, width=8)

    title_top = 188 + photo_height + 36
    title_font = _fit_font_for_box(draw, title.upper(), FONT_HEADLINE, 62, 28, 870, 150, spacing=2)
    title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, 870)
    title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=2)
    title_h = title_bbox[3] - title_bbox[1]
    band_top = title_top - 14
    band_bottom = title_top + title_h + 24
    draw.rectangle((84, band_top, 996, band_bottom), fill=ink)
    centered_title_y = band_top + ((band_bottom - band_top - title_h) // 2) - title_bbox[1]
    draw.multiline_text((104, centered_title_y), title_wrapped, font=title_font, fill=(245, 240, 222, 255), spacing=2)

    body_top = title_top + (title_bbox[3] - title_bbox[1]) + 52
    reserve_bottom = 1194 if source_label and slide_number == total_slides else 1238
    body_font = _fit_font_for_box(draw, body, FONT_BODY, 30, 17, 820, max(80, reserve_bottom - body_top), spacing=9)
    body_wrapped = _wrap_text_to_pixels(draw, body, body_font, 820)
    draw.rectangle((104, body_top - 18, 132, min(reserve_bottom, body_top + 260)), fill=red)
    draw.multiline_text((154, body_top), body_wrapped, font=body_font, fill=ink, spacing=9)

    if source_label and slide_number == total_slides:
        source = _format_source_for_footer(draw, source_label, 820)
        draw.text((104, 1218), source, font=_load_font(FONT_BODY, 19), fill=(16, 20, 22, 210))

    stamp = hashlib.md5(output_path.encode()).hexdigest()[:8].upper()
    draw.text((104, 1264), f"DOC {stamp}", font=_load_font(FONT_BODY, 18), fill=(16, 20, 22, 150))
    draw.text((976, 1264), "READ THE MECHANISM", font=_load_font(FONT_BODY, 18), fill=(16, 20, 22, 150), anchor="ra")
    return _add_print_noise(canvas, 12)


def _render_signal(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    bg = (8, 14, 18, 255)
    panel = (235, 240, 232, 255)
    cyan = (120, 242, 220, 255)
    ink = (12, 18, 20, 255)
    red = (235, 65, 58, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, bg)
    draw = ImageDraw.Draw(canvas, "RGBA")

    for x in range(70, 1080, 118):
        draw.line((x, 0, x, 1350), fill=(120, 242, 220, 20), width=1)
    for y in range(80, 1350, 118):
        draw.line((0, y, 1080, y), fill=(120, 242, 220, 14), width=1)

    draw.text((72, 72), "CRONISPHERE", font=_load_font(FONT_BODY, 28), fill=cyan)
    draw.text((1008, 72), f"{_schedule_header_label('SIGNAL')} / {slide_number}.{total_slides}", font=_load_font(FONT_BODY, 20), fill=(235, 240, 232, 180), anchor="ra")
    _paste_logo(canvas, (72, 112), max_size=(58, 58), invert=True)

    photo_height = 420 if slide_number == 1 else 340
    photo = _field_photo_block(base_image_path, height=photo_height)
    canvas.alpha_composite(photo, (190, 170))
    draw.rectangle((190, 170, 1010, 170 + photo_height), outline=cyan, width=3)
    draw.rectangle((70, 232, 280, 336), fill=cyan)
    draw.text((92, 246), f"0{slide_number}", font=_load_font(FONT_HEADLINE, 74), fill=ink)

    text_panel_top = 170 + photo_height + 32
    text_panel_bottom = 1210 if source_label and slide_number == total_slides else 1240
    draw.rectangle((70, text_panel_top, 1010, text_panel_bottom), fill=panel)
    draw.rectangle((70, text_panel_top, 1010, text_panel_top + 12), fill=cyan)

    title_font = _fit_font_for_box(draw, title.upper(), FONT_HEADLINE, 62, 28, 850, 145, spacing=2)
    title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, 850)
    title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=2)
    draw.multiline_text((104, text_panel_top + 42), title_wrapped, font=title_font, fill=ink, spacing=2)

    body_top = text_panel_top + 42 + (title_bbox[3] - title_bbox[1]) + 28
    body_font = _fit_font_for_box(draw, body, FONT_BODY, 29, 16, 840, max(80, text_panel_bottom - body_top - 26), spacing=8)
    body_wrapped = _wrap_text_to_pixels(draw, body, body_font, 840)
    draw.multiline_text((104, body_top), body_wrapped, font=body_font, fill=ink, spacing=8)
    draw.rectangle((932, text_panel_top + 38, 972, text_panel_top + 78), fill=red)

    if source_label and slide_number == total_slides:
        source = _format_source_for_footer(draw, source_label, 820)
        draw.text((104, 1232), source, font=_load_font(FONT_BODY, 18), fill=(235, 240, 232, 190))

    draw.text((72, 1282), "SAVE THE SIGNAL / COMPARE THE INCENTIVES", font=_load_font(FONT_BODY, 20), fill=(235, 240, 232, 170))
    return _add_print_noise(canvas, 5)


def _extract_metric(title: str, body: str) -> str:
    text = f"{title} {body}"
    patterns = [
        r"([+-]?\d+(?:[,.]\d+)?\s*%)",
        r"([+-]?\d+(?:[,.]\d+)?\s*(?:mld|miliardi|trn|trilioni|bn|billion)\s*\$?)",
        r"(\$?\s*\d+(?:[,.]\d+)?\s*(?:mld|bn|trn|%)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip()
    return "37%"


def _render_data_pulse(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    bg = (5, 11, 13, 255)
    panel = (15, 17, 20, 235)
    green = (32, 230, 139, 255)
    amber = (245, 186, 56, 255)
    white = (244, 247, 244, 255)
    muted = (130, 138, 145, 255)
    accent = green if slide_number % 2 else amber
    metric = _extract_metric(title, body)

    canvas = Image.new("RGBA", CANVAS_SIZE, bg)
    draw = ImageDraw.Draw(canvas, "RGBA")
    for radius, alpha in ((420, 10), (300, 14), (180, 18)):
        draw.ellipse((540 - radius, 320 - radius, 540 + radius, 320 + radius), fill=(accent[0], accent[1], accent[2], alpha))

    badge_w = 280
    draw.rounded_rectangle((58, 50, 58 + badge_w, 108), radius=10, fill=accent)
    draw.text((84, 66), "TODAY'S NUMBER", font=_load_font(FONT_BODY, 25), fill=(4, 7, 9, 255))
    draw.text((58, 142), "UPDATED  ·  FORMAT LAB", font=_load_font(FONT_BODY, 21), fill=muted)
    draw.text((1018, 54), f"{slide_number}/{total_slides}", font=_load_font(FONT_BODY, 23), fill=white, anchor="ra")

    title_font = _fit_font_for_box(draw, title, FONT_BODY, 44, 24, 940, 132, spacing=4)
    title_wrapped = _wrap_text_to_pixels(draw, title, title_font, 940)
    draw.multiline_text((58, 208), title_wrapped, font=title_font, fill=white, spacing=5)

    metric_font = _fit_font_for_box(draw, metric, FONT_BODY, 154, 72, 840, 190, spacing=0)
    metric_width = draw.textlength(metric, font=metric_font)
    metric_x = 540 - metric_width / 2
    draw.text((metric_x + 5, 435 + 6), metric, font=metric_font, fill=(0, 0, 0, 220))
    draw.text((metric_x, 435), metric, font=metric_font, fill=(245, 255, 250, 255))
    draw.line((150, 610, 930, 548), fill=(255, 255, 255, 230), width=7)
    draw.line((150, 610, 930, 548), fill=accent, width=2)
    draw.line((900, 542, 930, 548, 914, 574), fill=(255, 255, 255, 230), width=6)

    chart_points = [(90, 810), (210, 760), (305, 836), (430, 714), (548, 748), (654, 690), (760, 720), (888, 650), (1000, 612)]
    draw.line(chart_points, fill=(accent[0], accent[1], accent[2], 210), width=5, joint="curve")
    for x, y in chart_points[-3:]:
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=accent)

    box_top = 930
    draw.rounded_rectangle((58, box_top, 1022, 1230), radius=16, fill=panel, outline=(255, 255, 255, 18), width=2)
    draw.rectangle((58, box_top, 66, 1230), fill=accent)
    draw.text((102, box_top + 34), "WHAT IT MEANS", font=_load_font(FONT_BODY, 21), fill=muted)
    body_font = _fit_font_for_box(draw, body, FONT_BODY, 31, 17, 840, 190, spacing=7)
    body_wrapped = _wrap_text_to_pixels(draw, body, body_font, 840)
    draw.multiline_text((102, box_top + 78), body_wrapped, font=body_font, fill=white, spacing=7)
    footer = _format_source_for_footer(draw, source_label, 820) if source_label else "@cronispherenews"
    draw.text((102, 1258), footer, font=_load_font(FONT_BODY, 18), fill=muted)
    return _add_print_noise(canvas, 3)


def _render_power_cover(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    canvas = Image.new("RGBA", CANVAS_SIZE, (5, 5, 6, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")
    photo = _field_photo_block(base_image_path, height=1350).resize(CANVAS_SIZE)
    photo = ImageEnhance.Contrast(photo).enhance(1.18)
    photo = ImageEnhance.Color(photo).enhance(0.82)
    canvas.alpha_composite(photo, (0, 0))
    draw.rectangle((0, 0, 1080, 1350), fill=(0, 0, 0, 58))
    draw.rectangle((0, 700, 1080, 1350), fill=(0, 0, 0, 168))
    draw.text((58, 66), "CRONISPHERE", font=_load_font(FONT_BODY, 33), fill=(255, 76, 76, 255))
    draw.text((1018, 68), f"{slide_number}/{total_slides}", font=_load_font(FONT_BODY, 22), fill=(255, 255, 255, 210), anchor="ra")

    title_font = _fit_font_for_box(draw, title.upper(), FONT_HEADLINE, 88, 40, 940, 360, spacing=0)
    title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, 940)
    title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=-2)
    title_y = 890 - (title_bbox[3] - title_bbox[1]) // 2
    draw.multiline_text((58, title_y), title_wrapped, font=title_font, fill=(255, 255, 255, 255), spacing=-2)
    if body:
        body_font = _fit_font_for_box(draw, body, FONT_BODY, 34, 18, 900, 115, spacing=7)
        draw.multiline_text((58, 1128), _wrap_text_to_pixels(draw, body, body_font, 900), font=body_font, fill=(255, 255, 255, 230), spacing=7)
    footer = _format_source_for_footer(draw, source_label, 760) if source_label else "POWER COVER / FORMAT LAB"
    draw.text((58, 1260), footer, font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 175))
    return _add_print_noise(canvas, 5)


def _render_prediction_board(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    bg = (7, 12, 10, 255)
    green = (32, 230, 139, 255)
    red = (255, 77, 77, 255)
    white = (244, 247, 244, 255)
    muted = (126, 138, 132, 255)
    metric = _extract_metric(title, body)
    if "%" not in metric:
        metric = "37%"

    canvas = Image.new("RGBA", CANVAS_SIZE, bg)
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rounded_rectangle((54, 50, 1026, 1296), radius=22, outline=(255, 255, 255, 32), width=2, fill=(10, 18, 15, 255))
    draw.text((88, 84), "CRONISPHERE PREDICTION BOARD", font=_load_font(FONT_BODY, 24), fill=green)
    draw.text((992, 84), "LIVE ODDS", font=_load_font(FONT_BODY, 22), fill=muted, anchor="ra")
    draw.line((88, 138, 992, 138), fill=(255, 255, 255, 28), width=2)

    title_font = _fit_font_for_box(draw, title, FONT_BODY, 50, 28, 880, 178, spacing=6)
    draw.multiline_text((88, 190), _wrap_text_to_pixels(draw, title, title_font, 880), font=title_font, fill=white, spacing=6)

    draw.rounded_rectangle((88, 410, 992, 710), radius=20, fill=(5, 10, 8, 255), outline=(32, 230, 139, 70), width=2)
    draw.text((128, 450), "YES", font=_load_font(FONT_BODY, 34), fill=green)
    metric_font = _fit_font_for_box(draw, metric, FONT_HEADLINE, 164, 80, 600, 170, spacing=0)
    draw.text((952, 468), metric, font=metric_font, fill=green, anchor="ra")
    draw.text((128, 638), "+8 pts today", font=_load_font(FONT_BODY, 30), fill=(255, 255, 255, 205))

    bars = [0.22, 0.31, 0.28, 0.42, 0.39, 0.55, 0.51, 0.62, 0.68, 0.74]
    x0, y0 = 114, 840
    for i, value in enumerate(bars):
        x = x0 + i * 82
        y = y0 - int(value * 190)
        draw.rounded_rectangle((x, y, x + 46, y0), radius=8, fill=(32, 230, 139, 80 + i * 12))
    draw.line((96, 850, 990, 850), fill=(255, 255, 255, 40), width=2)

    draw.text((88, 930), "WHY THE MARKET BELIEVES IT", font=_load_font(FONT_BODY, 22), fill=muted)
    body_font = _fit_font_for_box(draw, body, FONT_BODY, 31, 17, 860, 210, spacing=7)
    draw.multiline_text((88, 978), _wrap_text_to_pixels(draw, body, body_font, 860), font=body_font, fill=white, spacing=7)
    if source_label:
        draw.text((88, 1238), _format_source_for_footer(draw, source_label, 820), font=_load_font(FONT_BODY, 18), fill=muted)
    draw.text((992, 1238), "NOT A BET / WATCH THE INCENTIVES", font=_load_font(FONT_BODY, 18), fill=red, anchor="ra")
    return _add_print_noise(canvas, 3)


def _render_market_meme(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    paper = (248, 248, 246, 255)
    black = (18, 22, 24, 255)
    blue = (35, 58, 232, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, (8, 8, 9, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle((0, 0, 1080, 1350), fill=(0, 0, 0, 255))
    draw.rounded_rectangle((92, 96, 988, 1228), radius=18, fill=paper)
    draw.ellipse((132, 142, 210, 220), fill=(28, 28, 30, 255))
    draw.text((151, 169), "C", font=_load_font(FONT_BODY, 35), fill=(255, 76, 76, 255))
    draw.text((232, 148), "@cronisphere", font=_load_font(FONT_BODY, 31), fill=black)
    draw.text((232, 188), "market meme desk", font=_load_font(FONT_BODY, 21), fill=(105, 112, 118, 255))

    tweet = f"{title}. {body}".strip()
    tweet_font = _fit_font_for_box(draw, tweet, FONT_BODY, 36, 22, 790, 210, spacing=8)
    draw.multiline_text((132, 272), _wrap_text_to_pixels(draw, tweet, tweet_font, 790), font=tweet_font, fill=black, spacing=8)

    photo = _field_photo_block(base_image_path, height=410)
    canvas.alpha_composite(photo, (132, 540))
    draw.rounded_rectangle((132, 540, 948, 950), radius=12, outline=(18, 22, 24, 60), width=2)
    draw.rectangle((170, 886, 620, 970), fill=blue)
    metric = _extract_metric(title, body)
    draw.text((196, 904), metric.upper(), font=_load_font(FONT_HEADLINE, 58), fill=(255, 255, 255, 255))

    draw.text((132, 1030), "This is not a real tweet. It is a Cronisphere market meme.", font=_load_font(FONT_BODY, 20), fill=(105, 112, 118, 255))
    draw.text((132, 1082), "LIKE   REPOST   SEND", font=_load_font(FONT_BODY, 24), fill=black)
    if source_label:
        draw.text((132, 1172), _format_source_for_footer(draw, source_label, 760), font=_load_font(FONT_BODY, 17), fill=(105, 112, 118, 255))
    draw.text((92, 1270), f"MARKET MEME / {slide_number}.{total_slides}", font=_load_font(FONT_BODY, 18), fill=(255, 255, 255, 150))
    return _add_print_noise(canvas, 4)


def _hipster_display_title(title: str, body: str) -> str:
    if not title.strip():
        return ""
    if _is_continuation_title(title):
        return ""
    if _is_structural_title(title):
        return title
    if body and len(title.split()) <= 3:
        combined = f"{title} {body}".strip()
        words = combined.split()
        return " ".join(words[:8]).rstrip(" ,;:-")
    return title


def _split_slide_title_body(slide_text: str) -> tuple[str, str]:
    text = _clean_slide_text(slide_text)
    if ":" in text and text.find(":") < 80:
        title, body = text.split(":", 1)
        if _is_continuation_title(title):
            return "", body.strip()
        if _is_editorial_role_title(title):
            return title.strip(), body.strip()
        return title.strip(), body.strip()
    parts = re.split(r"(?<=[.!?])\s+", text.replace("\n", " "), maxsplit=1)
    title = parts[0].strip() if parts else text
    body = parts[1].strip() if len(parts) > 1 else ""
    return title, body


def _is_continuation_title(title: str) -> bool:
    return title.strip().upper() in {"CONTINUATION", "CONTINUA", "SEGUE"}


def _is_editorial_role_title(title: str) -> bool:
    return title.strip().upper() in {"IL FATTO", "IL MECCANISMO", "COSA GUARDARE"}


def _is_structural_title(title: str) -> bool:
    normalized = title.strip().lower()
    return normalized in {
        "il meccanismo",
        "perche conta",
        "perche conta?",
        "la chiusura",
        "cosa guardare",
        "cosa guardare?",
        "la conseguenza",
    }


def _render_hipster_tabloid(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    paper = (236, 230, 210, 255)
    black = (8, 8, 8, 255)
    acid = (231, 255, 68, 255)
    red = (248, 64, 53, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((0, 0, 1080, 176), fill=black)
    draw.rectangle((0, 176, 1080, 230), fill=acid)
    for x in range(-90, 1120, 78):
        draw.polygon([(x, 176), (x + 38, 176), (x + 72, 230), (x + 34, 230)], fill=black)
    _paste_logo(canvas, (70, 52), max_size=(96, 96), invert=True)
    draw.text((194, 75), "CRONISPHERE", font=_load_font(FONT_BODY, 36), fill=(255, 255, 255, 255))

    draw.text((80, 266), _schedule_header_label("TECH SIGNAL"), font=_load_font(FONT_BODY, 27), fill=black)
    draw.text((1000, 266), f"{slide_number}.0{total_slides}", font=_load_font(FONT_BODY, 24), fill=black, anchor="ra")

    photo_top = 308
    photo_height = 300 if slide_number == 1 else 260
    photo = _field_photo_block(base_image_path, height=photo_height)
    canvas.alpha_composite(photo, (130, photo_top))
    draw.rectangle((130, photo_top, 950, photo_top + photo_height), outline=black, width=5)

    reserve_top = 1074 if source_label and slide_number == total_slides else 1190
    title_top = photo_top + photo_height + (26 if slide_number == 1 else 24)
    title_box = (74, title_top, 1006, title_top + (154 if slide_number == 1 else 124))
    if title:
        title_font = _fit_highlight_font_for_box(
            draw,
            title.upper(),
            FONT_HEADLINE,
            62 if slide_number == 1 else 52,
            24,
            title_box[2] - title_box[0] - 52,
            title_box[3] - title_box[1],
            spacing=8,
            pad_y=8,
        )
        title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, title_box[2] - title_box[0] - 52)
        title_color = acid if slide_number == 1 else ((255, 255, 255, 255) if slide_number == 2 else red)
        title_bottom = _draw_highlighted_lines(
            draw,
            title_wrapped,
            title_font,
            x=title_box[0],
            y=title_box[1],
            max_width=title_box[2] - title_box[0],
            text_fill=title_color,
            highlight_fill=black,
            spacing=8,
            pad_x=22,
            pad_y=8,
        )
    else:
        draw.text((80, title_top), "CONTINUED", font=_load_font(FONT_BODY, 30), fill=black)
        draw.line((74, title_top + 52, 1006, title_top + 52), fill=black, width=5)
        title_bottom = title_top + 76

    body_text = body.strip()
    if body_text:
        body_top = title_bottom + 22
        body_height = max(96, reserve_top - body_top - 22)
        body_font = _fit_highlight_font_for_box(
            draw,
            body_text,
            FONT_BODY,
            28 if title else 36,
            13,
            860,
            body_height,
            spacing=6,
            pad_y=6,
        )
        body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, 860)
        body_bottom = _draw_highlighted_lines(
            draw,
            body_wrapped,
            body_font,
            x=74,
            y=body_top,
            max_width=932,
            text_fill=paper,
            highlight_fill=black,
            spacing=6,
            pad_x=18,
            pad_y=6,
        )
        if body_bottom > reserve_top:
            raise ValueError(f"hipster_tabloid layout overflow: body bottom {body_bottom} > reserve {reserve_top}")

    if source_label and slide_number == total_slides:
        source = _clean_source_label(source_label)
        draw.rectangle((74, 1092, 1006, 1162), outline=black, width=4)
        draw.text((96, 1114), _shorten_for_width(draw, source, _load_font(FONT_BODY, 24), 860), font=_load_font(FONT_BODY, 24), fill=black)

    footer = "NOT FINANCIAL ADVICE / SAVE THE SIGNAL"
    if slide_number != 1:
        footer = "@cronispherenews / READ, DOUBT, SAVE"
    draw.text((80, 1248), footer, font=_load_font(FONT_BODY, 25), fill=(8, 8, 8, 220))
    return _add_print_noise(canvas, 14)


def _render_full_image_cover(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
    variant: str,
) -> Image.Image:
    black = (8, 8, 8, 255)
    cream = (246, 240, 222, 255)
    acid = (231, 255, 68, 255)
    red = (248, 64, 53, 255)
    cyan = (120, 242, 220, 255)
    accent = cyan if variant == "hipster_field_report" else acid

    if base_image_path and os.path.exists(base_image_path):
        try:
            with Image.open(base_image_path) as source:
                photo = _cover_resize_rgba(source, CANVAS_SIZE)
            photo = ImageEnhance.Contrast(photo).enhance(1.12)
            photo = ImageEnhance.Color(photo).enhance(0.9)
        except Exception:
            photo = Image.new("RGBA", CANVAS_SIZE, (32, 40, 42, 255))
            _draw_geometric_photo_fallback(ImageDraw.Draw(photo, "RGBA"), CANVAS_SIZE)
    else:
        photo = Image.new("RGBA", CANVAS_SIZE, (32, 40, 42, 255))
        _draw_geometric_photo_fallback(ImageDraw.Draw(photo, "RGBA"), CANVAS_SIZE)

    canvas = photo.convert("RGBA")
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.rectangle((0, 0, 1080, 1350), fill=(0, 0, 0, 34))
    draw.rectangle((0, 0, 1080, 230), fill=(0, 0, 0, 118))
    title_center_y = _full_image_cover_title_center_y(variant)
    lower_overlay_top = 610 if variant == "signal" else 680
    draw.rectangle((0, lower_overlay_top, 1080, 1350), fill=(0, 0, 0, 174))

    for y, alpha in ((190, 120), (205, 90), (220, 58)):
        draw.line((58, y, 1022, y), fill=(accent[0], accent[1], accent[2], alpha), width=3)
    for x in range(68, 1030, 118):
        draw.line((x, 690, x, 1210), fill=(255, 255, 255, 18), width=1)

    _paste_logo(canvas, (58, 62), max_size=(76, 76), invert=True)
    draw.text((150, 76), "CRONISPHERE", font=_load_font(FONT_BODY, 33), fill=cream)
    draw.text(
        (1022, 78),
        f"{_schedule_header_label('SIGNAL')} / {slide_number}.{total_slides}",
        font=_load_font(FONT_BODY, 21),
        fill=(246, 240, 222, 205),
        anchor="ra",
    )
    draw.rectangle((58, 164, 382, 214), fill=accent)
    draw.text((80, 176), "COVER STORY", font=_load_font(FONT_BODY, 22), fill=black)

    title_text = title.upper()
    title_font = _fit_font_for_box(draw, title_text, FONT_HEADLINE, 96, 38, 940, 280, spacing=-2)
    title_wrapped = _wrap_text_to_pixels(draw, title_text, title_font, 940)
    title_y, _title_bottom, body_top = _full_image_cover_text_positions(
        draw,
        title_wrapped,
        title_font,
        title_center_y,
    )
    draw.multiline_text((58 + 4, title_y + 5), title_wrapped, font=title_font, fill=(0, 0, 0, 220), spacing=-2)
    draw.multiline_text((58, title_y), title_wrapped, font=title_font, fill=cream, spacing=-2)

    body_text = body.strip()
    if body_text:
        body_font = _fit_font_for_box(draw, body_text, FONT_BODY, 31, 17, 900, 150, spacing=7)
        body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, 900)
        body_bbox = draw.multiline_textbbox((0, 0), body_wrapped, font=body_font, spacing=7)
        draw.rectangle(
            (58, body_top - 18, 1022, body_top + (body_bbox[3] - body_bbox[1]) + 24),
            fill=(0, 0, 0, 108),
        )
        draw.rectangle((58, body_top - 18, 68, body_top + (body_bbox[3] - body_bbox[1]) + 24), fill=red)
        draw.multiline_text((88, body_top), body_wrapped, font=body_font, fill=(246, 240, 222, 232), spacing=7)

    footer = "@cronispherenews / READ, DOUBT, SAVE"
    draw.text((58, 1254), footer, font=_load_font(FONT_BODY, 23), fill=(246, 240, 222, 210))
    if source_label:
        source = _clean_source_label(source_label)
        draw.text(
            (1022, 1256),
            _shorten_for_width(draw, source, _load_font(FONT_BODY, 17), 540),
            font=_load_font(FONT_BODY, 17),
            fill=(246, 240, 222, 160),
            anchor="ra",
        )
    return _add_print_noise(canvas, 8)


def _full_image_cover_title_center_y(variant: str) -> int:
    return 740 if variant == "signal" else 824


def _full_image_cover_text_positions(
    draw: ImageDraw.ImageDraw,
    title_wrapped: str,
    title_font: ImageFont.FreeTypeFont,
    title_center_y: int,
) -> tuple[int, int, int]:
    title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=-2)
    title_y = title_center_y - ((title_bbox[1] + title_bbox[3]) // 2)
    title_bottom = title_y + title_bbox[3]
    body_top = min(1130, title_bottom + 56)
    return title_y, title_bottom, body_top


def _render_hipster_field_report(
    title: str,
    body: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None,
    total_slides: int,
    source_label: str,
) -> Image.Image:
    paper = (214, 206, 186, 255)
    black = (22, 22, 22, 255)
    red = (248, 64, 53, 255)
    white = (245, 240, 222, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((58, 58, 1022, 1292), outline=black, width=5)
    draw.rectangle((72, 74, 1008, 134), fill=black)
    draw.text((92, 88), f"CRONISPHERE / {_schedule_header_label('FIELD REPORT')}", font=_load_font(FONT_BODY, 24), fill=paper)
    _paste_logo(canvas, (870, 82), max_size=(70, 70), invert=False)

    photo_height = 300 if slide_number == 1 else 250
    photo = _field_photo_block(base_image_path, height=photo_height)
    canvas.alpha_composite(photo.rotate(-2, expand=True), (118, 168))

    reserve_top = 1210
    if source_label and slide_number == total_slides:
        reserve_top = 1200
    title_top = 168 + photo_height + 42
    title_area = (92, title_top, 988, title_top + 142)
    if title:
        title_font = _fit_highlight_font_for_box(
            draw,
            title.upper(),
            FONT_HEADLINE,
            58,
            24,
            820,
            title_area[3] - title_area[1],
            spacing=2,
            pad_y=5,
        )
        title_wrapped = _wrap_text_to_pixels(draw, title.upper(), title_font, 820)
        title_bottom = _draw_highlighted_lines(
            draw,
            title_wrapped,
            title_font,
            x=title_area[0],
            y=title_area[1],
            max_width=title_area[2] - title_area[0],
            text_fill=white if slide_number != 2 else black,
            highlight_fill=black if slide_number != 2 else red,
            spacing=-2,
            pad_x=20,
            pad_y=5,
        )
    else:
        draw.text((92, title_top), "CONTINUED", font=_load_font(FONT_BODY, 24), fill=(22, 22, 22, 220))
        draw.line((92, title_top + 44, 988, title_top + 44), fill=black, width=4)
        title_bottom = title_top + 70

    body_text = body.strip()
    if body_text:
        body_y = title_bottom + 22
        body_height = max(92, reserve_top - body_y - 20)
        body_font = _fit_highlight_font_for_box(
            draw,
            body_text,
            FONT_BODY,
            27 if title else 34,
            13,
            840,
            body_height,
            spacing=6,
            pad_y=6,
        )
        body_wrapped = _wrap_text_to_pixels(draw, body_text, body_font, 840)
        body_bottom = _draw_highlighted_lines(
            draw,
            body_wrapped,
            body_font,
            x=92,
            y=body_y,
            max_width=896,
            text_fill=paper,
            highlight_fill=black,
            spacing=6,
            pad_x=18,
            pad_y=6,
        )
        if body_bottom > reserve_top:
            raise ValueError(f"hipster_field_report layout overflow: body bottom {body_bottom} > reserve {reserve_top}")

    if source_label and slide_number == total_slides:
        source = _clean_source_label(source_label)
        draw.text((92, 1238), _shorten_for_width(draw, source, _load_font(FONT_BODY, 18), 850), font=_load_font(FONT_BODY, 18), fill=(22, 22, 22, 220))
    else:
        draw.text((92, 1238), f"ISSUE {slide_number:02d} / @cronispherenews", font=_load_font(FONT_BODY, 18), fill=(22, 22, 22, 220))

    h_coord = hashlib.md5(output_path.encode()).hexdigest()[:6].upper()
    draw.text((988, 1238), f"TAPE {h_coord}", font=_load_font(FONT_BODY, 18), fill=(22, 22, 22, 180), anchor="ra")
    return _add_print_noise(canvas, 10)


def render_market_tape_slide(
    ticker: str,
    price_label: str,
    change_label: str,
    closes: list[float],
    output_path: str,
    provider_label: str = "Yahoo Finance",
    total_slides: int = 4,
) -> str:
    paper = (236, 230, 210, 255)
    black = (8, 8, 8, 255)
    acid = (231, 255, 68, 255)
    red = (248, 64, 53, 255)
    white = (245, 240, 222, 255)
    canvas = Image.new("RGBA", CANVAS_SIZE, paper)
    draw = ImageDraw.Draw(canvas, "RGBA")

    draw.rectangle((0, 0, 1080, 176), fill=black)
    draw.rectangle((0, 176, 1080, 230), fill=acid)
    for x in range(-90, 1120, 78):
        draw.polygon([(x, 176), (x + 38, 176), (x + 72, 230), (x + 34, 230)], fill=black)
    _paste_logo(canvas, (70, 52), max_size=(96, 96), invert=True)
    draw.text((194, 75), "CRONISPHERE", font=_load_font(FONT_BODY, 36), fill=white)

    draw.text((80, 266), _schedule_header_label("MARKET TAPE"), font=_load_font(FONT_BODY, 27), fill=black)
    draw.text((1000, 266), f"{total_slides}.0{total_slides}", font=_load_font(FONT_BODY, 24), fill=black, anchor="ra")

    draw.rectangle((74, 326, 1006, 480), fill=black)
    draw.text((104, 344), ticker.upper(), font=_load_font(FONT_HEADLINE, 104), fill=acid)
    draw.text((980, 356), price_label, font=_load_font(FONT_BODY, 42), fill=white, anchor="ra")
    change_color = acid if not change_label.startswith("-") else red
    draw.text((980, 414), f"{change_label} TODAY", font=_load_font(FONT_BODY, 31), fill=change_color, anchor="ra")

    chart = (104, 550, 976, 920)
    draw.rectangle(chart, outline=black, width=5)
    draw.rectangle((chart[0] + 8, chart[1] + 8, chart[2] - 8, chart[3] - 8), outline=(8, 8, 8, 80), width=2)
    for i in range(1, 5):
        y = chart[1] + i * (chart[3] - chart[1]) // 5
        draw.line((chart[0], y, chart[2], y), fill=(8, 8, 8, 55), width=2)
    for i in range(1, 7):
        x = chart[0] + i * (chart[2] - chart[0]) // 7
        draw.line((x, chart[1], x, chart[3]), fill=(8, 8, 8, 45), width=2)

    values = [float(value) for value in closes if value is not None]
    if len(values) >= 2:
        min_value = min(values)
        max_value = max(values)
        spread = max(max_value - min_value, 0.01)
        points = []
        for index, value in enumerate(values):
            x = chart[0] + 24 + index * (chart[2] - chart[0] - 48) / (len(values) - 1)
            y = chart[3] - 26 - ((value - min_value) / spread) * (chart[3] - chart[1] - 52)
            points.append((x, y))
        polygon = points + [(points[-1][0], chart[3] - 24), (points[0][0], chart[3] - 24)]
        draw.polygon(polygon, fill=(231, 255, 68, 45))
        draw.line(points, fill=black, width=8, joint="curve")
        draw.line(points, fill=acid if values[-1] >= values[0] else red, width=4, joint="curve")
        draw.ellipse((points[-1][0] - 9, points[-1][1] - 9, points[-1][0] + 9, points[-1][1] + 9), fill=red)

    draw.rectangle((74, 982, 438, 1046), fill=black)
    draw.text((96, 989), "PRICE CHECK", font=_load_font(FONT_HEADLINE, 54), fill=red)
    body = (
        "Prezzo e trend recente non sono una raccomandazione: servono a leggere se "
        "la notizia sta gia entrando nel mercato o resta narrativa."
    )
    body_font = _load_font(FONT_BODY, 30)
    wrapped = _wrap_text_to_pixels(draw, body, body_font, 850)
    _draw_highlighted_lines(
        draw,
        wrapped,
        body_font,
        x=74,
        y=1078,
        max_width=900,
        text_fill=paper,
        highlight_fill=black,
        spacing=8,
        pad_x=20,
        pad_y=6,
    )

    draw.text((80, 1248), "NOT FINANCIAL ADVICE / MARKET DATA", font=_load_font(FONT_BODY, 23), fill=(8, 8, 8, 220))
    draw.text((1000, 1248), provider_label, font=_load_font(FONT_BODY, 19), fill=(8, 8, 8, 175), anchor="ra")
    _add_print_noise(canvas, 14).save(output_path, "PNG")
    return output_path


def _field_photo_block(base_image_path: str | None, height: int = 500) -> Image.Image:
    size = (820, height)
    if base_image_path and os.path.exists(base_image_path):
        try:
            source = Image.open(base_image_path).convert("RGBA")
            photo = _cover_resize_rgba(source, size)
            photo = ImageEnhance.Contrast(photo).enhance(1.12)
            shade = Image.new("RGBA", size, (10, 10, 10, 32))
            photo.alpha_composite(shade)
        except Exception:
            photo = Image.new("RGBA", size, (35, 45, 49, 255))
    else:
        photo = Image.new("RGBA", size, (35, 45, 49, 255))

    draw = ImageDraw.Draw(photo, "RGBA")
    if not (base_image_path and os.path.exists(base_image_path)):
        _draw_geometric_photo_fallback(draw, size)
    draw.rectangle((28, 28, 792, max(80, height - 28)), outline=(255, 255, 245, 120), width=4)
    return photo


def _draw_geometric_photo_fallback(draw: ImageDraw.ImageDraw, size: tuple[int, int]) -> None:
    width, height = size
    cream = (255, 255, 245, 130)
    muted = (255, 255, 245, 70)
    dark = (8, 8, 8, 115)
    accent = random.choice(
        [
            (231, 255, 68, 150),
            (248, 64, 53, 145),
            (112, 232, 255, 130),
            (245, 240, 222, 145),
        ]
    )

    mode = random.choice(("diagonal", "blocks"))
    if mode == "diagonal":
        step = random.choice((34, 42, 56))
        for x in range(-height, width + height, step):
            draw.line((x, 0, x + height, height), fill=muted, width=random.choice((5, 7, 9)))
        for x in range(-height // 2, width + height, step * 3):
            draw.line((x, height, x + height, 0), fill=dark, width=18)
    elif mode == "blocks":
        for _ in range(12):
            x1 = random.randint(-40, width - 80)
            y1 = random.randint(-20, height - 45)
            x2 = x1 + random.randint(90, 260)
            y2 = y1 + random.randint(18, 64)
            draw.rectangle((x1, y1, x2, y2), fill=random.choice((muted, dark, accent)))
        for x in range(42, width, 92):
            draw.line((x, 0, x, height), fill=(255, 255, 245, 34), width=3)
    draw.rectangle((0, 0, width, height), outline=cream, width=8)
    draw.line((0, height - 8, width, height - 8), fill=accent, width=12)


def _draw_highlighted_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    x: int,
    y: int,
    max_width: int,
    text_fill: tuple[int, int, int, int],
    highlight_fill: tuple[int, int, int, int],
    spacing: int = 6,
    pad_x: int = 16,
    pad_y: int = 6,
) -> int:
    cursor = y
    for line in text.splitlines() or [text]:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = min(max_width, bbox[2] - bbox[0] + (pad_x * 2))
        line_height = bbox[3] - bbox[1]
        draw.rectangle((x, cursor - pad_y, x + line_width, cursor + line_height + pad_y), fill=highlight_fill)
        draw.text((x + pad_x, cursor - bbox[1]), line, font=font, fill=text_fill)
        cursor += line_height + (pad_y * 2) + spacing
    return cursor


def _fit_highlight_font_for_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_path: Path,
    start_size: int,
    min_size: int,
    max_width: int,
    max_height: int,
    spacing: int = 6,
    pad_y: int = 6,
) -> ImageFont.FreeTypeFont:
    for size in range(start_size, min_size - 1, -2):
        font = _load_font(font_path, size)
        wrapped = _wrap_text_to_pixels(draw, text, font, max_width)
        if _highlighted_block_height(draw, wrapped, font, spacing=spacing, pad_y=pad_y) <= max_height:
            return font
    return _load_font(font_path, min_size)


def _highlighted_block_height(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    spacing: int,
    pad_y: int,
) -> int:
    total = 0
    lines = text.splitlines() or [text]
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        total += (bbox[3] - bbox[1]) + (pad_y * 2) + spacing
    return max(0, total - spacing)


def _fit_font_for_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_path: Path,
    start_size: int,
    min_size: int,
    max_width: int,
    max_height: int,
    spacing: int = 8,
) -> ImageFont.FreeTypeFont:
    for size in range(start_size, min_size - 1, -2):
        font = _load_font(font_path, size)
        wrapped = _wrap_text_to_pixels(draw, text, font, max_width)
        bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing)
        if bbox[2] - bbox[0] <= max_width and bbox[3] - bbox[1] <= max_height:
            return font
    return _load_font(font_path, min_size)


def _shorten_for_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    shortened = text
    while shortened and draw.textlength(shortened + "...", font=font) > max_width:
        shortened = shortened.rsplit(" ", 1)[0] if " " in shortened else shortened[:-1]
    return shortened.rstrip(" ,;:-") + "..."


def _paste_logo(
    canvas: Image.Image,
    xy: tuple[int, int],
    max_size: tuple[int, int],
    invert: bool,
) -> None:
    if not LOGO_PATH.exists():
        return
    try:
        logo = Image.open(LOGO_PATH).convert("RGBA")
        logo.thumbnail(max_size, Image.Resampling.LANCZOS)
        if invert:
            r, g, b, a = logo.split()
            rgb = Image.merge("RGB", (r, g, b)).point(lambda value: 255 - value)
            logo = Image.merge("RGBA", (*rgb.split(), a))
        canvas.alpha_composite(logo, xy)
    except Exception:
        return


def _cover_resize_rgba(source: Image.Image, size: tuple[int, int]) -> Image.Image:
    source = source.convert("RGBA")
    target_w, target_h = size
    ratio = max(target_w / source.width, target_h / source.height)
    resized = source.resize((int(source.width * ratio), int(source.height * ratio)), Image.Resampling.LANCZOS)
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _add_print_noise(image: Image.Image, opacity: int) -> Image.Image:
    noise = Image.effect_noise(CANVAS_SIZE, 36).convert("L")
    alpha = noise.point(lambda value: int(value * opacity / 255))
    texture = Image.merge("RGBA", (noise, noise, noise, alpha))
    base = image.convert("RGBA")
    base.alpha_composite(texture)
    return base.convert("RGB")
