"""Repository-controlled publishing switches, checked before generation."""
import json
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "editorial/publishing.json"

def carousels_enabled():
    return json.loads(POLICY.read_text()).get("carousel_publishing_enabled") is True
