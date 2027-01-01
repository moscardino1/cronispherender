"""Check the Wisdom Pills writer-to-renderer contract without external services."""

import json
import re
from pathlib import Path

from WISDOMPILLS.pipeline import renderer_html, script_gen


BRAND = json.loads((Path(__file__).resolve().parents[1] / "WISDOMPILLS/config/brand.json").read_text())
RESEARCH = {"sources": [{"id": "S1", "provider": "fixture", "title": "Cache architecture",
                         "snippet": "A request reads a cache before a model responds.",
                         "url": "https://example.test/story"}]}


def _plan(arc="step_flow", *, legacy=False):
    roles = script_gen.STORY_ARCS[arc]
    narrations = [
        "A request reaches the cache before the model starts its expensive response generation process.",
        "Stored responses let repeated prompts return quickly when the matching key already exists.",
        "A cache lookup compares the request key with entries stored from earlier model calls.",
        "When the key is missing, the system sends the request into the model pipeline.",
        "The finished response can be saved for later requests with the same key.",
        "That tradeoff matters because cached answers can become stale as underlying information changes.",
    ]
    scenes = [{"role": role, "narration": narrations[index],
               "source_ids": ["S1"], "bottom_pill": "Cache speeds repeated work"}
              for index, role in enumerate(roles)]
    if not legacy:
        for scene in scenes:
            scene["visual_type"] = "cutaway_stack"
    return {"title": "Cache architecture", "story_arc": arc, "archetype": "network_architecture",
            "layers": [{"label": "REQUEST", "sub": "input"}, {"label": "CACHE", "sub": "keys"},
                       {"label": "MODEL", "sub": "response"}], "scenes": scenes}


def _render_data(plan):
    script = {"topic": "LLM caches", "plan": plan}
    voice = {"duration_sec": 36, "scene_timings": [
        {"start_sec": index * 6, "end_sec": (index + 1) * 6, "words": []} for index in range(6)]}
    html = renderer_html.build_scenes_html(BRAND, script, voice, {"target_duration_sec": 37}, RESEARCH)
    payload = re.search(r"const DATA = (.*?);\nconst C =", html, re.S)
    assert payload is not None
    return html, json.loads(payload.group(1))


def test_wisdom_writer_rotates_five_layouts_and_renderer_accepts_output(monkeypatch):
    model_plan = _plan()
    monkeypatch.setattr(script_gen, "call_llm", lambda **_: {
        "clean_json_text": json.dumps(model_plan), "provider": "fixture", "model": "fixture"})
    result = script_gen.generate_script("LLM caches", RESEARCH)
    scenes = result["plan"]["scenes"]
    assert len({scene["visual_type"] for scene in scenes}) >= 5
    assert all(left["visual_type"] != right["visual_type"] for left, right in zip(scenes, scenes[1:]))
    assert result["citation_audit"]["cited_scenes"] == 6
    html, data = _render_data(result["plan"])
    assert len(data["scenes"]) == 6
    assert all(scene["visual_spec"] for scene in data["scenes"])
    assert all(hook in html for hook in ("window.__TOTAL_DURATION__", "window.__setTime", "window.__setCoverMode"))


def test_wisdom_renderer_accepts_legacy_script_without_visual_specs():
    _, data = _render_data(_plan("breakdown", legacy=True))
    assert len({scene["visual_type"] for scene in data["scenes"]}) >= 5
    assert all(scene["visual_spec"] for scene in data["scenes"])


def test_one_cover_headline_splits_on_word_boundary_in_reading_order():
    plan = _plan()
    plan["cover_headline"] = "MICROWAVE OVENS DISRUPT NEARBY WI-FI"
    _, data = _render_data(plan)
    cover = data["cover"]
    assert cover["top"] and cover["lime"]
    assert cover["top"] + " " + cover["lime"] == plan["cover_headline"]
    assert not cover["top"].endswith(" ") and not cover["lime"].startswith(" ")


def test_legacy_cover_rows_stay_in_their_existing_order():
    plan = _plan()
    plan.update(cover_headline_top="CACHE READS", cover_headline_lime="BEFORE MODELS")
    _, data = _render_data(plan)
    assert data["cover"]["top"] == "CACHE READS"
    assert data["cover"]["lime"] == "BEFORE MODELS"


def test_cover_source_label_names_the_article():
    _, data = _render_data(_plan())
    assert data["cover"]["source"] == "SOURCE: FIXTURE - CACHE ARCHITECTURE"
