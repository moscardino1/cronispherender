"""
tools/compositor.py
High-end editorial compositor for Cronisphere.
Dynamic Luxury Conspiracy aesthetic — "The Intelligence Dossier".
"""

from __future__ import annotations
import os
import textwrap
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

def _get_palette_for_run(output_path: str, randomized: bool = True):
    """
    Pick a palette for the run. 
    If randomized=True, it generates a unique one for this specific run.
    """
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
    return re.sub(r"\s+", " ", text).strip()


def _clean_slide_text(text: str) -> str:
    """Rimuove prefissi inutili come 'SLIDE 1 (GANCIO):' o 'SLIDE 1:' ecc."""
    text = _normalize_display_text(text)
    text = re.sub(r'^SLIDE\s*\d+\s*(?:\([^)]*\))?\s*:\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'^Slide\s*\d+\s*-\s*', '', text, flags=re.IGNORECASE)
    return _normalize_display_text(text)

def composite_slide(
    slide_text: str,
    slide_number: int,
    output_path: str,
    base_image_path: str | None = None,
    total_slides: int = 3,
    bg_opacity: float = 0.4, # 0.0 to 1.0
) -> str:
    """
    Creates a premium editorial slide. Dynamic colors for grid aesthetics.
    """
    bg_color, accent, secondary = _get_palette_for_run(output_path, randomized=True)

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
            
            # Create a black background base for the transparency to layer onto
            base = Image.new("RGBA", CANVAS_SIZE, (bg_color[0], bg_color[1], bg_color[2], 255))
            base.paste(bg, (0, 0), bg)
            img = base.convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA")
            
            # Overall darkening for better contrast
            darken = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 120)) # Slightly darker for 4:5
            
            # Central and Bottom vignette - adjusted for 1350 height
            overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
            over_draw = ImageDraw.Draw(overlay)
            for y in range(1350):
                if y > 675: # Bottom half
                    alpha = int(max(40, min(240, (y - 500) / 600 * 255)))
                else: # Top half
                    alpha = int(max(40, min(200, (500 - y) / 600 * 255)))
                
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
    
    # Frame lines
    draw.line([(margin, frame_top), (1000, frame_top)], fill=secondary, width=1)
    draw.line([(margin, frame_bottom), (1000, frame_bottom)], fill=secondary, width=1)
    
    # Targeting crosses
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
    
    draw.text((1000, 75), "[ CLASSIFIED // CRONISPHERE ]", font=meta_font, fill=secondary, anchor="ra")
    draw.text((1000, 100), f"DATA.STREAM // {slide_number}.0{total_slides}", font=label_font, fill=accent, anchor="ra")

    # 6. Content Rendering with Dynamic Layout
    is_cover = (slide_number == 1)
    slide_text = _clean_slide_text(slide_text)
    
    if ":" in slide_text and slide_text.find(":") < 80:
        parts = slide_text.split(":", 1)
        title = parts[0].strip()
        body = parts[1].strip()
    else:
        lines = slide_text.replace("\n", " ").split(". ", 1)
        title = lines[0] + "." if len(lines) > 0 else slide_text
        body = lines[1] if len(lines) > 1 else ""

    # --- Smart Font Scaling Logic ---
    # Cover slide has wider margins for grid safety
    text_margin = 120 if is_cover else 100
    max_text_width = 1080 - (text_margin * 2)
    
    # Grid safety for cover (1:1 center square is y=135 to 1215)
    if is_cover:
        safe_top = 135 + 120
        safe_bottom = 1215 - 120
    else:
        safe_top = 150
        safe_bottom = 1200
    
    safe_height = safe_bottom - safe_top
    
    # Starting Sizes
    t_size = 72 if is_cover else 65
    b_size = 48 if is_cover else 44
    align_mode = "center" if is_cover else "left"
    
    # Iterative fit loop
    while True:
        title_font = _load_font(FONT_HEADLINE, t_size)
        body_font = _load_font(FONT_HEADLINE, b_size)
        
        # Wrap
        chars_per_line_title = int(max_text_width / (t_size * 0.45))
        chars_per_line_body = int(max_text_width / (b_size * 0.45))
        
        title_wrapped = textwrap.fill(title, width=chars_per_line_title)
        body_wrapped = textwrap.fill(body, width=chars_per_line_body) if body else ""
        
        # Measure
        title_bbox = draw.multiline_textbbox((0, 0), title_wrapped, font=title_font, spacing=15, align=align_mode)
        title_h = title_bbox[3] - title_bbox[1]
        
        body_h = 0
        if body_wrapped:
            body_bbox = draw.multiline_textbbox((0, 0), body_wrapped, font=body_font, spacing=12, align=align_mode)
            body_h = body_bbox[3] - body_bbox[1] + 50
            
        total_h = title_h + body_h
        
        # If it fits or we've reached minimums, stop
        if total_h <= safe_height or (t_size <= 40 and b_size <= 28):
            break
        t_size -= 2
        b_size -= 2

    # Vertical position
    if is_cover:
        # Perfectly centered in the 1080x1080 square
        y_cursor = 135 + (1080 - total_h) // 2
    else:
        # Centered in the full 1350 height but clamped for safety
        y_cursor = (1350 - total_h) // 2
        y_cursor = max(safe_top, min(y_cursor, safe_bottom - total_h))

    # Helper for shadow (Supports both align modes)
    def draw_text_with_shadow(draw, x, y, text, font, fill, align="left", shadow_color=(0,0,0,220), offset=(3,3)):
        anchor = "ma" if align == "center" else None
        # Shadow
        draw.multiline_text((x+offset[0], y+offset[1]), text, font=font, fill=shadow_color, 
                            spacing=15 if font == title_font else 12, align=align, anchor=anchor)
        # Main text
        draw.multiline_text((x, y), text, font=font, fill=fill, 
                            spacing=15 if font == title_font else 12, align=align, anchor=anchor)

    # Final Draw
    draw_x = 540 if is_cover else text_margin
    draw_text_with_shadow(draw, draw_x, y_cursor, title_wrapped, font=title_font, fill=accent, align=align_mode)
    if body_wrapped:
        y_cursor += title_h + (60 if is_cover else 50)
        draw_text_with_shadow(draw, draw_x, y_cursor, body_wrapped, font=body_font, fill=accent, align=align_mode)

    # 7. Final Polish (Footer at 1350)
    handle_font = _load_font(FONT_BODY, 24)
    footer_y = 1350 - margin - 15
    draw.text((margin, footer_y), "SOURCE_ID: @cronispherenews", font=handle_font, fill=secondary)
    
    h_coord = hashlib.md5(output_path.encode()).hexdigest()
    coord = f"LAT: {int(h_coord[:2], 16)}.X // LNG: -{int(h_coord[2:4], 16)}.Y"
    draw.text((1000, footer_y), coord, font=handle_font, fill=secondary, anchor="ra")

    # Save
    img.save(output_path, "PNG")
    return output_path
