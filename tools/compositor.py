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
from PIL import Image, ImageDraw, ImageFont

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
    "power_shift": ((34, 8, 12), (255, 236, 214), (238, 65, 54, 160)),
    "night_dossier": ((9, 13, 24), (223, 198, 143), (116, 156, 214, 135)),
}

STYLE_METADATA = {
    "market_open": ("MARKET OPEN", "LIVE SIGNAL"),
    "ai_brief": ("AI LUNCH BRIEF", "ONE IDEA"),
    "tech_signal": ("TECH SIGNAL", "WHAT CHANGED"),
    "power_shift": ("CAPITAL & POWER", "WHO WINS"),
    "night_dossier": ("NIGHT DOSSIER", "SECOND ORDER"),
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
        candidate = f"{current} {word}".strip()
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue

        lines.append(current)
        current = word

    if current:
        lines.append(current)

    return "\n".join(lines)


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
