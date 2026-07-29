from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from tools.compositor import CANVAS_SIZE, composite_slide


SLOT_ACCENTS = {
    "market_open": (127, 132, 246),
    "ai_lunch": (88, 216, 246),
    "tech_signal": (178, 140, 255),
    "power_close": (246, 190, 114),
    "night_dossier": (109, 156, 255),
    "daily_editorial": (145, 232, 201),
}


SAMPLES = {
    "market_open": {
        "source": "Reuters / Google News US Finance",
        "slides": [
            "PayPal Da Preda Di Wall Street: Il mercato non sta punendo solo la crescita. Sta chiedendo se pagamenti, margini e M&A possono tornare una storia di potere.",
            "Il meccanismo: Quando una societa passa da favorita a target, il prezzo smette di raccontare ottimismo e inizia a raccontare chi ha leva negoziale.",
            "Cosa guardare: guidance, buyback e pressione degli investitori. Se il capitale paziente sparisce, ogni trimestrale diventa un referendum sul controllo.",
        ],
    },
    "ai_lunch": {
        "source": "Bloomberg / Google News US AI",
        "slides": [
            "OpenAI Dopo L'Anno Duro: La domanda non e se ChatGPT resta centrale. E se leadership, tagli e prodotto bastano a trasformare attenzione in distribuzione stabile.",
            "Il meccanismo: i modelli diventano infrastruttura solo quando il prodotto entra nel lavoro quotidiano. Il resto e reputazione, costo e pressione competitiva.",
            "Cosa guardare: retention enterprise, costi di compute e velocita di shipping. La prossima fase premia meno la demo e piu la disciplina operativa.",
        ],
    },
    "tech_signal": {
        "source": "Bloomberg / TechCrunch",
        "slides": [
            "Apple E OpenAI Sul Device: Il segnale non e il gadget. E chi possiede l'interfaccia quando l'AI lascia la chat e prova a diventare hardware.",
            "Il meccanismo: hardware significa distribuzione, dati d'uso e margini. Se l'assistente diventa oggetto, la piattaforma non e piu neutrale.",
            "Cosa guardare: accordi industriali, chip, supply chain e privacy. Il vincitore non sara chi parla meglio, ma chi resta in tasca all'utente.",
        ],
    },
    "power_close": {
        "source": "WSJ / Bloomberg",
        "slides": [
            "Molex Compra Cavi Da Data Center: Dietro l'AI ci sono accordi industriali noiosi. Ed e proprio li che il capitale cerca potere difendibile.",
            "Il meccanismo: ogni modello ha bisogno di energia, rete, raffreddamento e componenti. La scarsita si sposta dall'algoritmo alla filiera.",
            "Cosa guardare: multipli delle infrastrutture, debito per capex e contratti pluriennali. La storia AI diventa meno software e piu bilancio.",
        ],
    },
    "night_dossier": {
        "source": "The Economist / Financial Times",
        "slides": [
            "La Paura Del Rogue Agent: La sicurezza AI non e piu un comunicato. E una prova di governance quando i sistemi iniziano a fare lavoro operativo.",
            "Il meccanismo: piu autonomia significa piu superficie d'errore. Guardrail, audit e responsabilita diventano infrastruttura politica.",
            "Cosa guardare: incident report, disclosure e regole sui tool. Il rischio non e solo cosa sa il modello, ma cosa puo fare.",
        ],
    },
    "daily_editorial": {
        "source": "Cronisphere editorial memory",
        "slides": [
            "La Settimana Del Compute: AI, mercati e potere stanno convergendo su una domanda semplice: chi paga l'infrastruttura che tutti danno per scontata?",
            "Il meccanismo: quando il capitale entra in server, cavi e energia, la tecnologia smette di sembrare immateriale. Diventa geopolitica del margine.",
            "La chiusura: leggere le news come singoli annunci oggi non basta. Il punto e capire quali vincoli stanno diventando mercato.",
        ],
    },
}


def render_clean_palinsesto_samples(output_root: str | Path = "output/clean_palinsesto_prototypes") -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    output_dir = Path(output_root) / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)

    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_slot = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    previous_treatment = os.environ.get("CRONISPHERE_COVER_TREATMENT")

    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "visual_style": "clean_editorial",
        "source": "Local prototype using recent schedule topics from GitHub/Render logs.",
        "slots": {},
    }

    try:
        os.environ["CRONISPHERE_VISUAL_STYLE"] = "clean_editorial"
        os.environ.pop("CRONISPHERE_COVER_TREATMENT", None)
        for index, (slot, sample) in enumerate(SAMPLES.items(), 1):
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = slot
            slot_dir = output_dir / slot
            slot_dir.mkdir(parents=True, exist_ok=True)
            background = _background_for_slot(output_dir, slot, index)
            slides = sample["slides"]
            rendered = []
            for slide_number, slide_text in enumerate(slides, 1):
                path = slot_dir / f"slide_{slide_number}.png"
                composite_slide(
                    base_image_path=str(background),
                    slide_text=slide_text,
                    slide_number=slide_number,
                    output_path=str(path),
                    total_slides=len(slides),
                    bg_opacity=1.0,
                    source_label=sample["source"],
                )
                rendered.append(str(path.relative_to(output_dir)))
            manifest["slots"][slot] = {
                "source": sample["source"],
                "slides": rendered,
            }

        _write_contact_sheet(output_dir, "covers_contact_sheet.jpg", cover_only=True)
        _write_contact_sheet(output_dir, "all_slides_contact_sheet.jpg", cover_only=False)
        manifest["contact_sheets"] = ["covers_contact_sheet.jpg", "all_slides_contact_sheet.jpg"]
        (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    finally:
        _restore_env("CRONISPHERE_VISUAL_STYLE", previous_style)
        _restore_env("CRONISPHERE_SCHEDULED_SLOT", previous_slot)
        _restore_env("CRONISPHERE_COVER_TREATMENT", previous_treatment)

    return output_dir


def _background_for_slot(output_dir: Path, slot: str, index: int) -> Path:
    backgrounds_dir = output_dir / "_backgrounds"
    backgrounds_dir.mkdir(parents=True, exist_ok=True)
    destination = backgrounds_dir / f"{slot}.jpg"
    image = _procedural_photo(slot, size=(1537, 1069), seed=index)
    image.save(destination, "JPEG", quality=92)
    return destination


def _procedural_photo(slot: str, size: tuple[int, int], seed: int) -> Image.Image:
    width, height = size
    accent = SLOT_ACCENTS.get(slot, (127, 132, 246))
    base_colors = {
        "market_open": ((54, 58, 64), (25, 28, 31)),
        "ai_lunch": ((45, 50, 66), (25, 28, 31)),
        "tech_signal": ((52, 54, 64), (25, 28, 31)),
        "power_close": ((58, 55, 67), (25, 28, 31)),
        "night_dossier": ((38, 44, 62), (25, 28, 31)),
        "daily_editorial": ((64, 64, 70), (25, 28, 31)),
    }
    top, bottom = base_colors.get(slot, ((52, 52, 52), (16, 16, 16)))
    image = Image.new("RGB", size, bottom)
    draw = ImageDraw.Draw(image, "RGBA")
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        draw.line((0, y, width, y), fill=color)

    if slot == "market_open":
        for x in range(120, width, 210):
            draw.rectangle((x, 220, x + 120, 720), fill=(255, 255, 255, 38))
        for y in (420, 520, 620):
            draw.line((110, y, width - 120, y - 70), fill=(*accent, 120), width=10)
        draw.rectangle((120, 760, width - 120, 840), fill=(12, 18, 17, 160))
    elif slot == "ai_lunch":
        for x in range(160, width - 80, 150):
            draw.rectangle((x, 170, x + 68, 870), fill=(255, 255, 255, 36))
            for y in range(210, 840, 86):
                draw.rectangle((x + 14, y, x + 54, y + 12), fill=(*accent, 112))
        draw.ellipse((width - 430, 170, width - 120, 480), outline=(255, 255, 255, 58), width=8)
    elif slot == "tech_signal":
        draw.rounded_rectangle((260, 210, 1240, 780), radius=44, fill=(255, 255, 255, 42), outline=(255, 255, 255, 76), width=10)
        draw.rectangle((330, 300, 1170, 700), fill=(18, 22, 24, 136))
        for x in range(390, 1120, 120):
            draw.line((x, 320, x + 70, 680), fill=(*accent, 90), width=6)
    elif slot == "power_close":
        for x in range(-200, width, 190):
            draw.line((x, 930, x + 740, 160), fill=(*accent, 92), width=34)
            draw.line((x + 60, 960, x + 800, 190), fill=(255, 255, 255, 80), width=16)
        draw.rectangle((0, 740, width, 920), fill=(12, 12, 10, 118))
    elif slot == "night_dossier":
        for x in range(130, width - 120, 170):
            draw.rectangle((x, 240, x + 96, 720), fill=(255, 255, 255, 46))
            draw.ellipse((x + 26, 770, x + 70, 814), fill=(*accent, 115))
        draw.rectangle((0, 820, width, height), fill=(5, 8, 14, 145))
    else:
        for x in range(180, width - 120, 220):
            draw.polygon([(x, 240), (x + 170, 210), (x + 220, 780), (x + 40, 810)], fill=(255, 255, 255, 62))
        draw.rectangle((120, 760, width - 140, 850), fill=(30, 28, 24, 110))

    noise = Image.effect_noise(size, 38).convert("L")
    noise_layer = Image.merge("RGBA", (noise, noise, noise, noise.point(lambda value: int(value * 0.16))))
    image = image.convert("RGBA")
    image.alpha_composite(noise_layer)
    image = image.filter(ImageFilter.GaussianBlur(radius=1.15))
    image = image.convert("RGB")
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rectangle((0, 0, width, height), fill=(0, 0, 0, 18))
    return image


def _write_contact_sheet(output_dir: Path, filename: str, cover_only: bool) -> None:
    thumb_size = (216, 270)
    gutter = 26
    label_h = 34
    slots = list(SAMPLES)
    if cover_only:
        columns = 3
        rows = 2
        sheet = Image.new("RGB", (columns * thumb_size[0] + (columns + 1) * gutter, rows * (thumb_size[1] + label_h) + (rows + 1) * gutter), (239, 237, 230))
        draw = ImageDraw.Draw(sheet)
        for idx, slot in enumerate(slots):
            row, col = divmod(idx, columns)
            x = gutter + col * (thumb_size[0] + gutter)
            y = gutter + row * (thumb_size[1] + label_h + gutter)
            _paste_thumb(sheet, output_dir / slot / "slide_1.png", x, y, thumb_size)
            draw.text((x, y + thumb_size[1] + 10), slot.replace("_", " ").upper(), fill=(18, 18, 18))
    else:
        columns = 3
        rows = len(slots)
        sheet = Image.new("RGB", (columns * thumb_size[0] + (columns + 1) * gutter, rows * (thumb_size[1] + label_h) + (rows + 1) * gutter), (239, 237, 230))
        draw = ImageDraw.Draw(sheet)
        for row, slot in enumerate(slots):
            for col in range(columns):
                x = gutter + col * (thumb_size[0] + gutter)
                y = gutter + row * (thumb_size[1] + label_h + gutter)
                _paste_thumb(sheet, output_dir / slot / f"slide_{col + 1}.png", x, y, thumb_size)
            draw.text((gutter, y + thumb_size[1] + 10), slot.replace("_", " ").upper(), fill=(18, 18, 18))
    sheet.save(output_dir / filename, "JPEG", quality=92)


def _paste_thumb(sheet: Image.Image, source: Path, x: int, y: int, size: tuple[int, int]) -> None:
    with Image.open(source) as image:
        thumb = image.convert("RGB").resize(size)
    sheet.paste(thumb, (x, y))


def _restore_env(name: str, value: str | None) -> None:
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


if __name__ == "__main__":
    print(render_clean_palinsesto_samples().resolve())
