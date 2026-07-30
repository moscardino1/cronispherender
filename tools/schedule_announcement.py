from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from tools.run_manifest import update_run_manifest

CANVAS = (1080, 1350)
ASSETS_DIR = Path(__file__).parent.parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo.png"
FONT_HEADLINE = ASSETS_DIR / "PlayfairDisplay.ttf"
FONT_BODY = ASSETS_DIR / "Roboto-Bold.ttf"

SCHEDULE_LINES = [
    ("08:45", "Market Open", "mercati, rischio, apertura", (127, 132, 246)),
    ("12:45", "AI Lunch", "una storia AI da capire", (88, 216, 246)),
    ("15:15", "Tech Signal", "prodotti, chip, infrastruttura", (178, 140, 255)),
    ("17:45", "Power Close", "capitale, incentivi, potere", (246, 190, 114)),
    ("21:45", "Night Dossier", "il punto profondo della sera", (109, 156, 255)),
    ("22:30", "Daily Editorial", "cosa abbiamo imparato oggi", (145, 232, 201)),
]


def build_schedule_post() -> Path:
    run_ts = datetime.now().strftime("%Y-%m-%d_%H-%M-schedule")
    output_dir = Path("output") / run_ts
    output_dir.mkdir(parents=True, exist_ok=True)

    slide_path = output_dir / "slide_1.png"
    _render_one_page_schedule(slide_path)

    caption = (
        "Il palinsesto Cronisphere, in ora italiana. Sei appuntamenti al giorno: mercati al mattino, "
        "AI a pranzo, tech nel pomeriggio, capitale verso sera, dossier notturno ed editoriale finale "
        "costruito sulla memoria dei post pubblicati"
    )
    hashtags = [
        "#Cronisphere",
        "#FinanzaItalia",
        "#AIItalia",
        "#Mercati",
        "#TechNews",
        "#Investing",
        "#AINews",
        "#FinTech",
        "#Economia",
        "#AnalisiFinanziaria",
        "#BusinessNews",
        "#NewsItalia",
    ]
    slides = [
        "Palinsesto Cronisphere: 08:45 Market Open. 12:45 AI Lunch. 15:15 Tech Signal. "
        "17:45 Power Close. 21:45 Night Dossier. 22:30 Daily Editorial."
    ]
    (output_dir / "caption.txt").write_text(caption + "\n\n" + " ".join(hashtags), encoding="utf-8")
    (output_dir / "content.json").write_text(
        json.dumps(
            {
                "topic": "Cronisphere editorial schedule",
                "slides": slides,
                "caption": caption,
                "hashtags": hashtags,
                "source_label": "Cronisphere editorial schedule",
                "visual_style": "schedule_one_pager",
                "editorial_format": "schedule_announcement",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    update_run_manifest(
        output_dir,
        topic="Cronisphere editorial schedule",
        preview_status="ready",
        publish_status="not_requested",
        scheduled_slot="schedule_announcement",
        editorial_format="schedule_announcement",
        visual_style="schedule_one_pager",
        slide_count=1,
        source_label="Cronisphere editorial schedule",
    )

    print(output_dir.resolve())
    return output_dir


def _render_one_page_schedule(output_path: Path) -> None:
    paper = (255, 255, 255)
    ink = (25, 28, 31)
    muted = (95, 101, 108)
    soft = (242, 244, 246)

    image = Image.new("RGB", CANVAS, paper)
    draw = ImageDraw.Draw(image)

    layout = _schedule_layout()
    top_bar = layout["top_bar"]
    footer = layout["footer"]
    content_left = layout["content_left"]
    content_right = layout["content_right"]

    draw.rectangle((0, 0, 44, CANVAS[1]), fill=SCHEDULE_LINES[0][3])
    draw.rectangle((44, 0, 58, CANVAS[1]), fill=ink)
    draw.rectangle(top_bar, fill=_pastel(SCHEDULE_LINES[0][3], 0.58))
    draw.rectangle((58, 204, 1080, 214), fill=ink)

    _draw_header(draw, image, layout, ink, paper)
    _draw_title_block(draw, layout, ink, paper, muted)
    _draw_slot_rows(draw, layout, ink, paper, muted, soft)
    _draw_footer(draw, layout, ink, paper)

    image.save(output_path, "PNG")


def _schedule_layout() -> dict[str, int | tuple[int, int, int, int]]:
    return {
        "top_bar": (0, 0, 1080, 204),
        "header_x": 74,
        "header_y": 48,
        "page_box": (936, 48, 1022, 118),
        "content_left": 74,
        "content_right": 1022,
        "title_y": 284,
        "rows_top": 514,
        "row_h": 104,
        "row_gap": 14,
        "footer": (0, 1248, 1080, 1350),
    }


def _draw_header(draw: ImageDraw.ImageDraw, image: Image.Image, layout: dict, ink: tuple, paper: tuple) -> None:
    label = "CRONISPHERE / PALINSESTO"
    label_font = _font(FONT_BODY, 24)
    header_x = int(layout["header_x"])
    header_y = int(layout["header_y"])
    label_w = min(720, int(draw.textlength(label, font=label_font)) + 132)
    draw.rectangle((header_x, header_y, header_x + label_w, header_y + 70), fill=ink)
    _paste_logo(image, (header_x + 20, header_y + 14), (42, 42), invert=True)
    draw.text((header_x + 78, header_y + 18), label, font=label_font, fill=paper)
    draw.rectangle(layout["page_box"], fill=ink)
    draw.text((979, 67), "IT", font=_font(FONT_BODY, 26), fill=paper, anchor="ma")
    draw.rectangle((74, 144, 1022, 150), fill=(25, 28, 31))
    draw.rectangle((74, 164, 288, 172), fill=(25, 28, 31))


def _draw_title_block(
    draw: ImageDraw.ImageDraw,
    layout: dict,
    ink: tuple,
    paper: tuple,
    muted: tuple,
) -> None:
    x = int(layout["content_left"])
    y = int(layout["title_y"])
    draw.text((x, y - 52), "OGGI SU", font=_font(FONT_BODY, 30), fill=muted)
    _highlight_text(draw, "CRONISPHERE", x, y, _font(FONT_BODY, 72), ink, paper, pad_x=22, pad_y=10)
    subtitle = "Sei appuntamenti al giorno, tutti in ora italiana."
    draw.text((x, y + 118), subtitle, font=_font(FONT_BODY, 32), fill=ink)
    draw.rectangle((744, y + 8, 1022, y + 94), fill=ink)
    draw.text((772, y + 30), "6 FORMAT", font=_font(FONT_BODY, 33), fill=(255, 255, 255))


def _draw_slot_rows(
    draw: ImageDraw.ImageDraw,
    layout: dict,
    ink: tuple,
    paper: tuple,
    muted: tuple,
    soft: tuple,
) -> None:
    left = int(layout["content_left"])
    right = int(layout["content_right"])
    rows_top = int(layout["rows_top"])
    row_h = int(layout["row_h"])
    row_gap = int(layout["row_gap"])
    time_font = _font(FONT_BODY, 32)
    name_font = _font(FONT_BODY, 35)
    role_font = _font(FONT_BODY, 24)
    index_font = _font(FONT_BODY, 21)

    for index, (time_label, name, role, accent) in enumerate(SCHEDULE_LINES):
        y = rows_top + index * (row_h + row_gap)
        row_box = (left, y, right, y + row_h)
        draw.rectangle(row_box, fill=soft if index % 2 == 0 else paper)
        draw.rectangle((left, y, left + 16, y + row_h), fill=accent)
        draw.rectangle((left + 16, y, right, y + 3), fill=ink)

        time_box = (left + 36, y + 22, left + 174, y + 72)
        draw.rectangle(time_box, fill=ink)
        draw.text((time_box[0] + 18, time_box[1] + 8), time_label, font=time_font, fill=paper)

        name_x = left + 210
        name_y = y + 18
        name_text = name.upper()
        name_width = min(520, int(draw.textlength(name_text, font=name_font)) + 34)
        draw.rectangle((name_x, name_y, name_x + name_width, name_y + 44), fill=ink)
        draw.text((name_x + 17, name_y + 5), name_text, font=name_font, fill=paper)

        role_text = _shorten_for_width(draw, role, role_font, 560)
        draw.text((name_x, y + 68), role_text, font=role_font, fill=muted)

        draw.rectangle((right - 70, y + 22, right - 18, y + 74), fill=accent)
        draw.text((right - 44, y + 37), f"{index + 1:02d}", font=index_font, fill=ink, anchor="ma")


def _draw_footer(draw: ImageDraw.ImageDraw, layout: dict, ink: tuple, paper: tuple) -> None:
    footer = layout["footer"]
    draw.rectangle(footer, fill=ink)
    draw.rectangle((66, footer[1], 258, footer[3]), fill=SCHEDULE_LINES[-1][3])
    draw.text((104, 1282), "CRONISPHERE", font=_font(FONT_BODY, 20), fill=ink)
    draw.text((int(layout["content_right"]), 1282), "SALVA LA MAPPA", font=_font(FONT_BODY, 20), fill=paper, anchor="ra")


def _highlight_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    font,
    highlight: tuple,
    fill: tuple,
    pad_x: int,
    pad_y: int,
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    rect = (x, y - pad_y, x + w + pad_x * 2, y + h + pad_y)
    draw.rectangle(rect, fill=highlight)
    draw.text((x + pad_x, y - bbox[1]), text, font=font, fill=fill)
    return rect


def _pastel(color: tuple[int, int, int], strength: float) -> tuple[int, int, int]:
    return tuple(int(255 * (1 - strength) + channel * strength) for channel in color)


def _paste_logo(image: Image.Image, xy: tuple[int, int], size: tuple[int, int], invert: bool = False) -> None:
    if not LOGO_PATH.exists():
        return
    try:
        with Image.open(LOGO_PATH) as logo:
            logo = logo.convert("RGBA")
            logo.thumbnail(size, Image.Resampling.LANCZOS)
            if invert:
                r, g, b, alpha = logo.split()
                rgb = Image.merge("RGB", (r, g, b)).point(lambda value: 255 - value)
                logo = Image.merge("RGBA", (*rgb.split(), alpha))
            image.paste(logo, xy, logo)
    except Exception:
        return


def _font(path: Path, size: int):
    try:
        return ImageFont.truetype(str(path), size)
    except Exception:
        return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


def _shorten_for_width(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    cleaned = " ".join(str(text or "").split())
    if draw.textlength(cleaned, font=font) <= max_width:
        return cleaned
    suffix = "..."
    while cleaned and draw.textlength(cleaned + suffix, font=font) > max_width:
        cleaned = cleaned.rsplit(" ", 1)[0] if " " in cleaned else cleaned[:-1]
    return (cleaned.rstrip(" ,;:-") + suffix) if cleaned else suffix


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.parse_args()
    build_schedule_post()


if __name__ == "__main__":
    main()
