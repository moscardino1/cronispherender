"""Deterministic Wisdom Pills narration repairs."""

import copy
import json

from WISDOMPILLS.pipeline import script_gen


SOURCES = [
    {"id": "S1", "title": "Microwave interference with Wi-Fi", "snippet": "Microwave leakage can disrupt nearby wireless routers."},
    {"id": "S2", "title": "Dishwasher spray mechanism", "snippet": "Water sprays through the dishwasher chamber."},
    {"id": "S3", "title": "Coaxial cable construction", "snippet": "A coaxial cable carries a shielded signal."},
]
for source in SOURCES:
    source.update(provider="fixture", url="https://example.test/" + source["id"])
BASE = [
    "Microwave leakage can interfere with nearby wireless routers when both devices operate near the same frequency band.",
    "Wireless routers divide the available spectrum into channels so devices can communicate without constant collisions.",
    "An oven with weak shielding can add noise that makes those nearby wireless transmissions harder to decode.",
    "Moving the router farther from the kitchen can reduce how much interference reaches its antennas.",
    "A different wireless band can help because it avoids the frequencies affected by the oven.",
    "The practical fix is to check placement and channel choice before replacing working network equipment.",
]


def _plan(narrations=BASE):
    return {"title": "Microwave Wi-Fi", "scenes": [
        {"id": index + 1, "narration": text, "source_ids": ["S1"],
         "start_sec": index * 5.0, "end_sec": (index + 1) * 5.0}
        for index, text in enumerate(narrations)]}


def test_uncited_dishwasher_and_coaxial_sentences_are_removed_and_scenes_retimed(capsys):
    narrations = BASE.copy()
    narrations[0] += " The dishwasher spray washes plates in a rotating chamber."
    narrations[1] += " A coaxial cable has shielded conductors inside its outer jacket."
    narrations[2] = "The dishwasher spray rotates."
    plan, audit = script_gen._sanitize_plan(_plan(narrations), {"S1", "S2", "S3"}, "microwave wifi", SOURCES)
    assert len(plan["scenes"]) == 5
    assert [scene["id"] for scene in plan["scenes"]] == [1, 2, 3, 4, 5]
    assert [scene["start_sec"] for scene in plan["scenes"]] == [0, 5, 10, 15, 20]
    assert all("dishwasher" not in scene["narration"].lower() and "coaxial" not in scene["narration"].lower()
               for scene in plan["scenes"])
    assert all(len(scene["narration"].split()) >= 10 for scene in plan["scenes"])
    assert audit["total_scenes"] == 5
    assert "reason=uncited_source" in capsys.readouterr().out


def test_repeated_closing_clause_is_removed_with_clean_punctuation(capsys):
    narrations = BASE.copy()
    narrations[0] += " That is the crucial point."
    narrations[1] += " That is the crucial point!"
    plan, _ = script_gen._sanitize_plan(_plan(narrations), {"S1", "S2", "S3"}, "microwave wifi", SOURCES)
    assert len(plan["scenes"]) == 6
    assert all("crucial point" not in scene["narration"] for scene in plan["scenes"])
    assert all(scene["narration"].endswith(".") for scene in plan["scenes"])
    assert capsys.readouterr().out.count("reason=repeated_ending") == 2


def test_clean_generated_plan_keeps_six_scenes(monkeypatch):
    monkeypatch.setattr(script_gen, "call_llm", lambda **_: {
        "clean_json_text": json.dumps(_plan()), "provider": "fixture", "model": "fixture"})
    result = script_gen.generate_script("microwave wifi", {"sources": copy.deepcopy(SOURCES)})
    assert len(result["plan"]["scenes"]) == 6
    assert result["citation_audit"]["cited_scenes"] == 6
