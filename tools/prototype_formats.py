from __future__ import annotations

import os
import json
from datetime import datetime
from pathlib import Path

from tools.compositor import composite_slide


SAMPLE_SLIDES = [
    (
        "Il mercato compra tempo: Nvidia non si muove solo come produttore di chip. "
        "La domanda per data center, cloud e modelli AI sta trasformando ogni guidance "
        "in un referendum sulla capacita delle aziende di affittare calcolo."
    ),
    (
        "Il meccanismo: Quando il capitale entra nei server, il vantaggio non e solo "
        "tecnico. Chi controlla GPU, energia, contratti cloud e software decide anche "
        "quali startup possono crescere e quali restano clienti costosi."
    ),
    (
        "Cosa guardare: Il prossimo segnale non sara una demo piu spettacolare, ma il "
        "margine. Se i ricavi AI crescono senza comprimere energia e infrastruttura, "
        "la narrativa resta forte; altrimenti il mercato chiedera prove."
    ),
]

LAB_SLIDES = {
    "data_pulse": [
        "Il debito AI arriva a 570 mld $: La spesa globale legata all'intelligenza artificiale si sta trasformando da narrativa di crescita a obbligo di capitale. Il segnale non e solo quanto spendono i giganti tech, ma quanto rapidamente il mercato chiede ritorni visibili su data center, chip, energia e software.",
    ],
    "power_cover": [
        "OpenAI ripensa Wall Street: La tensione tra governance, capitale privato e costi di compute rende ogni ipotesi di IPO meno lineare. Il mercato non guarda solo al prodotto: guarda chi controlla infrastruttura, margini e distribuzione.",
    ],
    "prediction_board": [
        "OpenAI in borsa prima del 2027? 37%: La probabilita sale quando funding pressure, costi di compute e fame di liquidita diventano piu importanti della narrativa tecnica. Il mercato prezza meno una data precisa e piu il bisogno di trasformare hype in capitale permanente.",
    ],
    "market_meme": [
        "L'amico che nel 2022 comprava semiconduttori: Ora spiega con calma che SanDisk era ovvia, mentre il titolo ha fatto +4.500% e tutti chiamano value investing quello che ieri sembrava disperazione.",
    ],
    "news_cut": SAMPLE_SLIDES,
    "dossier": SAMPLE_SLIDES,
    "signal": SAMPLE_SLIDES,
}

FORMATS = {
    "data_pulse": "Data Pulse",
    "power_cover": "Power Cover",
    "prediction_board": "Prediction Board",
    "market_meme": "Market Meme",
    "news_cut": "News Cut",
    "dossier": "Dossier",
    "signal": "Signal",
}


def render_format_prototypes(output_root: str | Path = "output/format_prototypes") -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    output_dir = Path(output_root) / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)
    source_label = 'Fonte: Format Lab - "Margin benchmark, Cronisphere grammar"'

    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_slot = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    try:
        os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "tech_signal"
        for style, label in FORMATS.items():
            os.environ["CRONISPHERE_VISUAL_STYLE"] = style
            style_dir = output_dir / style
            style_dir.mkdir(parents=True, exist_ok=True)
            slides = LAB_SLIDES.get(style, SAMPLE_SLIDES)
            for index, slide in enumerate(slides, 1):
                composite_slide(
                    base_image_path=None,
                    slide_text=slide,
                    slide_number=index,
                    output_path=str(style_dir / f"slide_{index}.png"),
                    total_slides=len(slides),
                    bg_opacity=1.0,
                    source_label=source_label,
                )
            (style_dir / "README.txt").write_text(
                f"{label}\n\nPrototype render for Cronisphere visual format comparison.\n",
                encoding="utf-8",
            )
        (output_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "formats": [{"id": style, "label": label, "slide_count": len(LAB_SLIDES.get(style, SAMPLE_SLIDES))} for style, label in FORMATS.items()],
                    "benchmark": "Margin-style data cards, power covers, prediction boards, and market memes translated into Cronisphere-owned formats.",
                    "publish_status": "lab_only_not_published",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_slot is None:
            os.environ.pop("CRONISPHERE_SCHEDULED_SLOT", None)
        else:
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = previous_slot

    return output_dir


if __name__ == "__main__":
    path = render_format_prototypes()
    print(path.resolve())
