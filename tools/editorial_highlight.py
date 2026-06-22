from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from tools.instagram_graph import publish_story


CANVAS = (1080, 1920)
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

SLIDES = [
    {
        "number": "01",
        "eyebrow": "START HERE",
        "title": "IL RUMORE DIVENTA SEGNALE.",
        "body": (
            "Cronisphere seleziona le notizie che muovono finanza, tecnologia "
            "e intelligenza artificiale. Poi spiega cosa cambia davvero."
        ),
        "accent": (112, 232, 255),
    },
    {
        "number": "02",
        "eyebrow": "OGNI GIORNO",
        "title": "CINQUE ANGOLI. UNA SOLA STORIA.",
        "body": (
            "Mercati al mattino. AI a pranzo. Prodotti e chip nel pomeriggio. "
            "Capitale, potere e conseguenze prima di chiudere la giornata."
        ),
        "accent": (104, 242, 198),
    },
    {
        "number": "03",
        "eyebrow": "IL METODO",
        "title": "FATTI. CONTESTO. CONSEGUENZE.",
        "body": (
            "Partiamo da fonti autorevoli internazionali. Separiamo il fatto "
            "dall'hype e cerchiamo vincitori, perdenti e implicazioni di secondo ordine."
        ),
        "accent": (255, 210, 74),
    },
    {
        "number": "04",
        "eyebrow": "COME USARLO",
        "title": "LEGGI. SALVA. METTI IN DISCUSSIONE.",
        "body": (
            "Scorri tutto il carosello. Salva ciò che vuoi approfondire. "
            "Condividi ciò che apre una conversazione. Nei commenti, porta una tesi."
        ),
        "accent": (238, 93, 84),
    },
    {
        "number": "05",
        "eyebrow": "LA PROMESSA",
        "title": "NESSUN SEGNALE DI TRADING. NESSUN RIEMPITIVO.",
        "body": (
            "Cronisphere offre analisi editoriale, non consulenza finanziaria. "
            "Se una notizia non è rilevante, preferiamo non pubblicarla."
        ),
        "accent": (223, 198, 143),
    },
]


def create_editorial_highlight(output_dir: str | Path) -> list[str]:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []

    for index, content in enumerate(SLIDES, 1):
        path = output_path / f"highlight_{index}.jpg"
        _render_slide(content, path)
        paths.append(str(path))

    return paths


def publish_editorial_highlight() -> dict:
    run_id = datetime.now().strftime("editorial-highlight-%Y-%m-%d_%H-%M-%S")
    output_dir = Path("output") / run_id
    paths = create_editorial_highlight(output_dir)
    published: list[dict] = []

    for path in paths:
        published.append(publish_story(path, str(output_dir), prepare=False))

    return {
        "ok": True,
        "output_dir": str(output_dir),
        "story_count": len(published),
        "stories": published,
    }


def _render_slide(content: dict, destination: Path) -> None:
    accent = content["accent"]
    image = Image.new("RGB", CANVAS, (7, 18, 23))
    draw = ImageDraw.Draw(image, "RGBA")

    for x in range(0, CANVAS[0], 120):
        draw.line((x, 0, x, CANVAS[1]), fill=(*accent, 14), width=1)
    for y in range(0, CANVAS[1], 120):
        draw.line((0, y, CANVAS[0], y), fill=(*accent, 14), width=1)

    draw.rectangle((72, 72, 1008, 1848), outline=(*accent, 115), width=2)
    draw.rectangle((72, 72, 92, 1848), fill=(*accent, 220))
    draw.line((132, 270, 948, 270), fill=(*accent, 150), width=2)
    draw.line((132, 1600, 948, 1600), fill=(*accent, 150), width=2)

    if (ASSETS_DIR / "logo.png").exists():
        with Image.open(ASSETS_DIR / "logo.png") as logo_source:
            logo = logo_source.convert("RGBA")
            logo.thumbnail((88, 88), Image.Resampling.LANCZOS)
            image.paste(logo, (132, 120), logo)

    draw.text(
        (948, 150),
        f"{content['number']} / {len(SLIDES):02d}",
        font=_font("Roboto-Bold.ttf", 28),
        fill=(*accent, 255),
        anchor="ra",
    )
    draw.text(
        (132, 330),
        content["eyebrow"],
        font=_font("Roboto-Bold.ttf", 34),
        fill=(*accent, 255),
    )

    title_font = _font("PlayfairDisplay.ttf", 92)
    title = _wrap(draw, content["title"], title_font, 800)
    draw.multiline_text(
        (132, 450),
        title,
        font=title_font,
        fill=(246, 244, 236, 255),
        spacing=16,
    )
    title_box = draw.multiline_textbbox((132, 450), title, font=title_font, spacing=16)

    body_font = _font("Roboto-Bold.ttf", 43)
    body = _wrap(draw, content["body"], body_font, 800)
    body_y = max(900, title_box[3] + 100)
    draw.multiline_text(
        (132, body_y),
        body,
        font=body_font,
        fill=(224, 229, 226, 235),
        spacing=22,
    )

    draw.text(
        (132, 1660),
        "@cronispherenews",
        font=_font("Roboto-Bold.ttf", 31),
        fill=(*accent, 255),
    )
    draw.text(
        (948, 1660),
        "FINANZA / AI / POTERE",
        font=_font("Roboto-Bold.ttf", 25),
        fill=(224, 229, 226, 180),
        anchor="ra",
    )
    draw.text(
        (132, 1770),
        "CRONISPHERE",
        font=_font("Roboto-Bold.ttf", 36),
        fill=(246, 244, 236, 255),
    )

    image.save(destination, "JPEG", quality=95, optimize=True)


def _font(filename: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(ASSETS_DIR / filename), size)
    except Exception:
        return ImageFont.load_default()


def _wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


if __name__ == "__main__":
    preview_dir = os.getenv("EDITORIAL_HIGHLIGHT_OUTPUT", "/tmp/cronisphere-editorial-highlight")
    for generated_path in create_editorial_highlight(preview_dir):
        print(generated_path)
