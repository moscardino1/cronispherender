from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from tools.compositor import composite_slide
from tools.run_manifest import update_run_manifest

SCHEDULE_LINES = [
    ("market_open", "06:45 UTC", "08:45 IT", "fast finance / market signal"),
    ("ai_lunch", "10:45 UTC", "12:45 IT", "concise AI business brief"),
    ("tech_signal", "13:15 UTC", "15:15 IT", "models, chips, products, infrastructure"),
    ("power_close", "15:45 UTC", "17:45 IT", "capital, incentives, winners and losers"),
    ("night_dossier", "19:45 UTC", "21:45 IT", "deeper AI and technology analysis"),
    ("daily_editorial", "20:30 UTC", "22:30 IT", "memory-based end-of-day editorial"),
]


def build_schedule_post() -> Path:
    run_ts = datetime.now().strftime("%Y-%m-%d_%H-%M-schedule")
    output_dir = Path("output") / run_ts
    output_dir.mkdir(parents=True, exist_ok=True)

    previous_slot = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "schedule_announcement"
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "hipster_tabloid"
    try:
        slides = [
            (
                "Il palinsesto del giorno: Sei appuntamenti al giorno, dal primo segnale dei mercati "
                "all'editoriale serale. Ogni post ha un ruolo preciso: informare senza rumore, collegare "
                "finanza e AI, lasciare una domanda utile invece di una notifica in piu."
            ),
            (
                "La mappa della giornata: 06:45 UTC market_open. 10:45 UTC ai_lunch. 13:15 UTC tech_signal. "
                "15:45 UTC power_close. 19:45 UTC night_dossier. 20:30 UTC daily_editorial. "
                "In Italia d'estate: 08:45, 12:45, 15:15, 17:45, 21:45, 22:30."
            ),
            (
                "Come leggere Cronisphere oggi: Market Open misura il prezzo del rischio. AI Lunch guarda prodotti e business. "
                "Tech Signal cerca cosa cambia davvero. Power Close segue capitale e incentivi. Night Dossier "
                "unisce i punti. Daily Editorial impara dalla memoria del giorno."
            ),
        ]
        prompts = [
            "editorial magazine schedule board, financial newspapers, AI terminals, high contrast",
            "printed timetable, newsroom wall, market screens and notes, magazine photography",
            "annotated editorial desk, notebook, finance charts, AI headlines, documentary photo",
        ]
        image_paths: list[str] = []
        for index, slide in enumerate(slides, 1):
            slide_path = output_dir / f"slide_{index}.png"
            composite_slide(
                base_image_path=None,
                slide_text=slide,
                slide_number=index,
                output_path=str(slide_path),
                total_slides=len(slides),
                bg_opacity=1.0,
                source_label="Fonte: Cronisphere editorial schedule",
            )
            image_paths.append(str(slide_path.resolve()))

        caption = (
            "Nuovo palinsesto Cronisphere: sei appuntamenti al giorno per seguire finanza, AI, capitale e potere "
            "senza vivere dentro il rumore del feed. Salva questo post: e la mappa della giornata"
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
            "#NewsItalia",
            "#BusinessNews",
        ]
        (output_dir / "caption.txt").write_text(caption + "\n\n" + " ".join(hashtags), encoding="utf-8")
        (output_dir / "content.json").write_text(
            json.dumps(
                {
                    "topic": "Cronisphere editorial schedule",
                    "slides": slides,
                    "caption": caption,
                    "hashtags": hashtags,
                    "source_label": "Fonte: Cronisphere editorial schedule",
                    "visual_style": "hipster_tabloid",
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
            visual_style="hipster_tabloid",
            slide_count=len(image_paths),
            source_label="Fonte: Cronisphere editorial schedule",
        )
    finally:
        if previous_slot is None:
            os.environ.pop("CRONISPHERE_SCHEDULED_SLOT", None)
        else:
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = previous_slot
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style

    print(output_dir.resolve())
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.parse_args()
    build_schedule_post()


if __name__ == "__main__":
    main()
