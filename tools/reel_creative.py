"""One preassigned opening experiment, without extra generations or posts."""
from datetime import date
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "editorial/reel_creative_experiment.json"


def assignment(day, edition, *, replay=False):
    config = json.loads(CONFIG.read_text())
    when = date.fromisoformat(day)
    if (replay or not config["enabled"] or edition not in config["editions"]
            or not date.fromisoformat(config["start"]) <= when <= date.fromisoformat(config["end"])):
        return None
    # Alternate within each lane. Retries and narrative repairs stay in the
    # same group; market news and weekend news share the evening slot offset.
    offset = {"tech_files": 0, "tech_backup": 1, "daily_news": 2, "after_close": 2}[edition]
    treatment = ((when - date.fromisoformat(config["start"])).days + offset) % 2 == 0
    return {"id": config["id"], "variant": "concrete_opening" if treatment else "control",
            "date": day, "edition": edition,
            "instruction": config["treatment_instruction"] if treatment else "Use the established factual opening."}
