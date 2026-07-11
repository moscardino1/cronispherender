from __future__ import annotations

import os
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

FORMATS = {
    "news_cut": "News Cut",
    "dossier": "Dossier",
    "signal": "Signal",
}


def render_format_prototypes(output_root: str | Path = "output/format_prototypes") -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    output_dir = Path(output_root) / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)
    source_label = 'Fonte: Reuters - "AI chip demand reshapes cloud spending"'

    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_slot = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    try:
        os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "tech_signal"
        for style, label in FORMATS.items():
            os.environ["CRONISPHERE_VISUAL_STYLE"] = style
            style_dir = output_dir / style
            style_dir.mkdir(parents=True, exist_ok=True)
            for index, slide in enumerate(SAMPLE_SLIDES, 1):
                composite_slide(
                    base_image_path=None,
                    slide_text=slide,
                    slide_number=index,
                    output_path=str(style_dir / f"slide_{index}.png"),
                    total_slides=len(SAMPLE_SLIDES),
                    bg_opacity=1.0,
                    source_label=source_label,
                )
            (style_dir / "README.txt").write_text(
                f"{label}\n\nPrototype render for Cronisphere visual format comparison.\n",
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
