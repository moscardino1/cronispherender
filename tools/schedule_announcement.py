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
    ("08:45", "Market Open", "mercati, rischio, apertura"),
    ("12:45", "AI Lunch", "una storia AI da capire"),
    ("15:15", "Tech Signal", "prodotti, chip, infrastruttura"),
    ("17:45", "Power Close", "capitale, incentivi, potere"),
    ("21:45", "Night Dossier", "il punto profondo della sera"),
    ("22:30", "Daily Editorial", "cosa abbiamo imparato oggi"),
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
    paper = (232, 226, 206)
    ink = (13, 13, 12)
    red = (236, 54, 44)
    acid = (221, 255, 64)
    muted = (89, 84, 74)
    pale = (246, 241, 222)

    image = Image.new("RGB", CANVAS, paper)
    draw = ImageDraw.Draw(image)

    # Clean editorial poster: one clear page, no technical labels.
    draw.rectangle((0, 0, 1080, 116), fill=ink)
    draw.text((70, 40), "CRONISPHERE", font=_font(FONT_BODY, 34), fill=pale)
    draw.text((1010, 42), "ora italiana", font=_font(FONT_BODY, 24), fill=acid, anchor="ra")

    draw.text((70, 172), "OGGI", font=_font(FONT_HEADLINE, 122), fill=ink)
    draw.text((70, 288), "SU CRONISPHERE", font=_font(FONT_HEADLINE, 66), fill=red)
    draw.rectangle((690, 194, 1010, 264), fill=ink)
    draw.text((710, 208), "6 appuntamenti", font=_font(FONT_BODY, 31), fill=acid)

    intro = "Una mappa semplice: quando aprire la pagina e cosa aspettarti."
    draw.multiline_text((72, 374), _wrap(draw, intro, _font(FONT_BODY, 28), 840), font=_font(FONT_BODY, 28), fill=muted, spacing=8)

    line_x = 206
    top_y = 502
    bottom_y = 1146
    draw.line((line_x, top_y - 20, line_x, bottom_y + 10), fill=ink, width=5)

    for index, (time_label, name, role) in enumerate(SCHEDULE_LINES):
        y = top_y + index * 112
        dot_fill = red if index % 2 else acid
        draw.ellipse((line_x - 18, y + 10, line_x + 18, y + 46), fill=dot_fill, outline=ink, width=3)
        draw.text((70, y), time_label, font=_font(FONT_HEADLINE, 48), fill=ink)
        if index in {0, 3, 5}:
            draw.rectangle((258, y - 4, 938, y + 48), fill=ink)
            draw.text((276, y + 4), name.upper(), font=_font(FONT_BODY, 31), fill=pale)
        else:
            draw.text((276, y + 2), name.upper(), font=_font(FONT_BODY, 31), fill=ink)
        draw.text((276, y + 55), role, font=_font(FONT_BODY, 24), fill=muted)
        draw.text((1010, y + 13), f"0{index + 1}", font=_font(FONT_BODY, 25), fill=red if index % 2 else ink, anchor="ra")

    draw.rectangle((70, 1216, 1010, 1220), fill=ink)
    draw.text((70, 1246), "@cronispherenews", font=_font(FONT_BODY, 25), fill=ink)
    draw.text((1010, 1246), "salva la mappa", font=_font(FONT_BODY, 25), fill=red, anchor="ra")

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
