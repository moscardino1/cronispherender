"""Offline editorial fixtures; Exampleco is fictional, not publishable news."""
import copy
import importlib
import json

import pytest

from tools.editorial_config import editorial_prompt, slot_config, title_rules_for
from tools.reader_explainer import validate_explainer

ARTICLES = [{
    "title": "Exampleco adds source links to document answers",
    "snippet": "Exampleco adds source links to answers about uploaded documents. Users can follow links to check the cited passage, including contract terms. A link does not guarantee that a generated answer accurately reflects the passage. The announcement does not report accuracy results across document types.",
    "source": "Fictional test source", "url": "https://example.test/document-links",
}]
RULES = title_rules_for("ai_lunch", "reader_explainer", "studio_magazine")
SAMPLE = {
    "slides": [
        "Exampleco Adds Document Source Links: Exampleco adds source links to answers generated from uploaded documents.",
        "Check the Original Passage: Links are useful when an answer needs checking against the original document. For example, if you compare contract terms, a source link could help you find the original source passage before relying on the generated summary.",
        "A Link Is Not Proof: The announcement does not establish whether the answers are accurate across different documents. Watch whether each linked passage actually supports the answer, because a clickable reference alone does not show that the summary is correct.",
    ],
    "caption": "Exampleco adds a way to trace document answers back to their source, but a link alone is not proof of accuracy. When checking a document summary, what makes a reference genuinely useful to you?",
    "hashtags": ["#Exampleco", "#DocumentAI", "#Cronisphere"],
    "image_prompts": ["paper document beside laptop"] * 3,
    "explainer_support": [
        {"slide": 1, "article": 0, "quote": "Exampleco adds source links to answers about uploaded documents"},
        {"slide": 2, "article": 0, "quote": "Users can follow links to check the cited passage, including contract terms"},
        {"slide": 3, "article": 0, "quote": "The announcement does not report accuracy results across document types"},
    ],
}


def test_slot_changes_only_editorial_format_and_disables_extra_slide():
    lunch = slot_config("ai_lunch")
    assert lunch["editorial_format"] == "reader_explainer"
    assert lunch["market_tape"] == "false"
    assert lunch["schedule_label"] == "AI Lunch / 11:45 ET"
    assert lunch["visual_style"] == "studio_magazine"
    assert slot_config("market_open")["editorial_format"] == "market_open"
    assert "explainer_support" in editorial_prompt("reader_explainer")


def test_valid_copy_is_not_padded_or_shortened():
    assert validate_explainer(SAMPLE, ARTICLES, RULES) == SAMPLE


@pytest.mark.parametrize("defect,expected", [
    ("missing_example", "labelled"), ("missing_check", "Watch"),
    ("invented_number", "numeral"), ("fabricated_quote", "exact"),
    ("bad_reference", "reference"), ("missing_support", "support"),
    ("truncated_title", "title"), ("fragment", "complete"),
    ("fourth_slide", "three"), ("bait", "question"),
])
def test_rejects_weak_or_unsupported_copy(defect, expected):
    draft = copy.deepcopy(SAMPLE)
    if defect == "missing_example":
        draft["slides"][1] = draft["slides"][1].replace("For example,", "In practice,")
    elif defect == "missing_check":
        draft["slides"][2] = draft["slides"][2].replace("Watch whether", "Check whether")
    elif defect == "invented_number":
        draft["slides"][1] = draft["slides"][1].replace("contract terms", "30 contract terms")
    elif defect == "fabricated_quote":
        draft["explainer_support"][0]["quote"] = "The tool saves customers money"
    elif defect == "bad_reference":
        draft["explainer_support"][0]["article"] = -1
    elif defect == "missing_support":
        draft.pop("explainer_support")
    elif defect == "truncated_title":
        draft["slides"][0] = draft["slides"][0].replace("Source Links:", "Source Links…:")
    elif defect == "fragment":
        draft["slides"][2] = draft["slides"][2][:-1]
    elif defect == "fourth_slide":
        draft["slides"].append("Market Tape: Unrelated stock chart.")
    elif defect == "bait":
        draft["caption"] = "Thoughts?"
    with pytest.raises(ValueError, match=expected):
        validate_explainer(draft, ARTICLES, RULES)


def _node_setup(monkeypatch):
    mod = importlib.import_module("agent.nodes.generate_copy")
    monkeypatch.setenv("CRONISPHERE_EDITORIAL_FORMAT", "reader_explainer")
    monkeypatch.setenv("CRONISPHERE_SCHEDULED_SLOT", "ai_lunch")
    monkeypatch.setenv("CRONISPHERE_VISUAL_STYLE", "studio_magazine")
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.delenv("CRONISPHERE_EDITORIAL_MEMORY_JSON", raising=False)
    state = {"topic": ARTICLES[0]["title"], "category": "ai", "tone": "clear",
             "articles": ARTICLES, "openrouter_on": True}
    return mod, state


def test_generation_preserves_validated_text_and_support(monkeypatch):
    mod, state = _node_setup(monkeypatch)
    monkeypatch.setattr(mod, "_request_copy", lambda *args: copy.deepcopy(SAMPLE))
    monkeypatch.setattr(mod, "_structure_hipster_carousel", lambda *args: pytest.fail("Do not pad explainers"))
    result = mod.generate_copy(state)
    assert result["slides"] == SAMPLE["slides"]
    assert result["caption"] == SAMPLE["caption"]
    assert result["explainer_support"] == SAMPLE["explainer_support"]


def test_one_targeted_correction_then_success(monkeypatch):
    mod, state = _node_setup(monkeypatch)
    calls = []
    def writer(*args):
        calls.append(args[3])
        draft = copy.deepcopy(SAMPLE)
        if len(calls) == 1:
            draft.pop("explainer_support")
        return draft
    monkeypatch.setattr(mod, "_request_copy", writer)
    assert mod.generate_copy(state)["slides"] == SAMPLE["slides"]
    assert len(calls) == 2
    assert "ARTICLE 0" in calls[0]
    assert "source-support" in calls[1]


def test_two_bad_drafts_block_instead_of_falling_back(monkeypatch):
    mod, state = _node_setup(monkeypatch)
    calls = []
    monkeypatch.setattr(mod, "_request_copy", lambda *args: calls.append(1) or {})
    with pytest.raises(RuntimeError, match="blocked before rendering"):
        mod.generate_copy(state)
    assert len(calls) == 2


def test_paid_override_blocked_before_provider_call(monkeypatch):
    mod, state = _node_setup(monkeypatch)
    monkeypatch.setenv("OPENROUTER_MODEL", "provider/paid-model")
    monkeypatch.setattr(mod, "_request_copy", lambda *args: pytest.fail("Paid model must not be called"))
    with pytest.raises(RuntimeError, match="free-only"):
        mod.generate_copy(state)


def test_saved_artifact_gate_cannot_be_bypassed_by_missing_support(tmp_path):
    from tools.run_manifest import update_run_manifest
    from tools.scheduled_posts import _scheduled_quality_error
    update_run_manifest(tmp_path, editorial_format="reader_explainer", scheduled_slot="ai_lunch")
    # Even if content.json omits its format, the manifest identifies the contract.
    draft = copy.deepcopy(SAMPLE)
    draft.pop("explainer_support")
    (tmp_path / "content.json").write_text(json.dumps(draft))
    (tmp_path / "caption.txt").write_text(draft["caption"])
    assert "source-support" in _scheduled_quality_error(str(tmp_path), ARTICLES[0]["title"], ARTICLES)


def test_complete_explainer_passes_existing_scheduled_gates(monkeypatch, tmp_path):
    from tools.run_manifest import update_run_manifest
    from tools.editorial_trace import write_decision_trace
    from tools import scheduled_posts
    monkeypatch.setattr(scheduled_posts, "_same_day_deck_title_error", lambda slides: "")
    monkeypatch.setattr(scheduled_posts, "_log_to_file", lambda message: None)
    update_run_manifest(tmp_path, editorial_format="reader_explainer",
                        scheduled_slot="ai_lunch", visual_style="studio_magazine")
    draft = {**copy.deepcopy(SAMPLE), "editorial_format": "reader_explainer", "visual_style": "studio_magazine"}
    (tmp_path / "content.json").write_text(json.dumps(draft))
    (tmp_path / "caption.txt").write_text(draft["caption"])
    write_decision_trace(tmp_path, {"images": {"mode": "search", "background_count": 1}})
    assert scheduled_posts._scheduled_quality_error(str(tmp_path), ARTICLES[0]["title"], ARTICLES) == ""


def test_renderer_keeps_valid_subtitle_verbatim(monkeypatch, tmp_path):
    from PIL import ImageDraw
    from tools import compositor
    monkeypatch.setenv("CRONISPHERE_EDITORIAL_FORMAT", "reader_explainer")
    monkeypatch.setenv("CRONISPHERE_SCHEDULED_SLOT", "ai_lunch")
    monkeypatch.setattr(compositor, "_clean_cover_deck_text", lambda *args, **kwargs: pytest.fail("Do not truncate approved copy"))
    subtitle = "Exampleco adds source links to document answers for U.S. customers using its new online research service."
    drawn = []
    original = ImageDraw.ImageDraw.multiline_text
    def capture(self, xy, text, *args, **kwargs):
        drawn.append(text)
        return original(self, xy, text, *args, **kwargs)
    monkeypatch.setattr(ImageDraw.ImageDraw, "multiline_text", capture)
    image = compositor._render_studio_magazine_cover("Check the Original Passage", subtitle,
        str(tmp_path / "cover.png"), None, 3, "TEST FIXTURE / NOT NEWS")
    assert image.size == (1080, 1350)
    assert subtitle in [" ".join(text.split()) for text in drawn]


def test_natural_caption_outside_old_narrow_length_band():
    draft = copy.deepcopy(SAMPLE)
    draft["caption"] = "Exampleco adds links to check document answers against their source. How do you check a cited passage before relying on a summary?"
    assert 80 < len(draft["caption"]) < 180
    assert validate_explainer(draft, ARTICLES, RULES)["caption"] == draft["caption"]


def test_caption_still_rejects_excessive_length():
    draft = copy.deepcopy(SAMPLE)
    draft["caption"] = "A link helps check the original passage. " * 20 + "How do you check the source?"
    with pytest.raises(ValueError, match="80–500"):
        validate_explainer(draft, ARTICLES, RULES)
