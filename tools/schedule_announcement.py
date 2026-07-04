from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from tools.run_manifest import update_run_manifest

CANVAS = (1080, 1350)
ASSETS_DIR = Path(__file__).parent.parent / "assets"
FONT_HEADLINE = ASSETS_DIR / "PlayfairDisplay.ttf"
FONT_BODY = ASSETS_DIR / "Roboto-Bold.ttf"

SCHEDULE_LINES = [
    ("08:45", "Market Open", "il primo segnale dei mercati"),
    ("12:45", "AI Lunch", "una storia AI, business first"),
    ("15:15", "Tech Signal", "modelli, chip, prodotti, infrastruttura"),
    ("17:45", "Power Close", "capitale, incentivi, chi vince"),
    ("21:45", "Night Dossier", "il punto profondo della sera"),
    ("22:30", "Daily Editorial", "la memoria del giorno"),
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
    paper = (236, 230, 210)
    ink = (12, 12, 10)
    red = (238, 55, 45)
    acid = (218, 255, 62)
    muted = (92, 88, 76)

    image = Image.new("RGB", CANVAS, paper)
    draw = ImageDraw.Draw(image)

    # Print-inspired frame.
    draw.rectangle((42, 42, 1038, 1308), outline=ink, width=5)
    draw.rectangle((62, 62, 1018, 1288), outline=ink, width=2)
    draw.rectangle((0, 0, 1080, 118), fill=ink)
    draw.text((68, 42), "CRONISPHERE", font=_font(FONT_BODY, 36), fill=paper)
    draw.text((1012, 46), "ORA ITALIANA", font=_font(FONT_BODY, 24), fill=acid, anchor="ra")

    draw.text((68, 158), "PALINSESTO", font=_font(FONT_HEADLINE, 92), fill=ink)
    draw.rectangle((68, 253, 654, 316), fill=ink)
    draw.text((88, 256), "DEL GIORNO", font=_font(FONT_HEADLINE, 58), fill=acid)
    draw.text((690, 260), "6 POST", font=_font(FONT_BODY, 38), fill=red)

    intro = "Finanza e AI senza rumore: ogni orario ha un compito, non un riempitivo."
    draw.multiline_text(
        (70, 346),
        _wrap(draw, intro, _font(FONT_BODY, 30), 900),
        font=_font(FONT_BODY, 30),
        fill=ink,
        spacing=8,
    )

    y = 452
    for index, (time_label, name, role) in enumerate(SCHEDULE_LINES):
        row_h = 112
        fill = ink if index % 2 == 0 else None
        outline = ink
        if fill:
            draw.rounded_rectangle((70, y, 1010, y + row_h), radius=6, fill=fill)
            time_fill = acid
            name_fill = paper
            role_fill = (214, 206, 186)
        else:
            draw.rounded_rectangle((70, y, 1010, y + row_h), radius=6, outline=outline, width=4)
            time_fill = red
            name_fill = ink
            role_fill = muted

        draw.text((98, y + 24), time_label, font=_font(FONT_HEADLINE, 46), fill=time_fill)
        draw.text((284, y + 22), name.upper(), font=_font(FONT_BODY, 34), fill=name_fill)
        draw.text((284, y + 64), role, font=_font(FONT_BODY, 24), fill=role_fill)
        draw.text((970, y + 36), f"0{index + 1}", font=_font(FONT_BODY, 31), fill=time_fill, anchor="ra")
        y += row_h + 18

    draw.rectangle((70, 1240, 1010, 1244), fill=ink)
    draw.text((70, 1262), "@cronispherenews", font=_font(FONT_BODY, 26), fill=ink)
    draw.text((1010, 1262), "save this map", font=_font(FONT_BODY, 26), fill=red, anchor="ra")

    image.save(output_path, "PNG")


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.parse_args()
    build_schedule_post()


if __name__ == "__main__":
    main()
