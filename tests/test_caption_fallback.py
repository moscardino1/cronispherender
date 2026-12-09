from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from tests.test_attribution_check import SAMR
from tests.test_dated_price_writer import configure_writer, market_reports
from tests.test_single_source_forced import DAY, cnbc, fake_artifact, story_inputs
from tools import evening_publish, evening_render, evening_script
from tools.brand import first_sentence

APPROVAL = dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True)
SOURCE_LINE = "Reported by CNBC and The Verge."


def review(**changes):
    return {**APPROVAL, "issues": [], **changes}


@pytest.mark.parametrize("edition", ["daily_news", "tech_files", "tech_backup"])
def test_attribution_retry_then_repeat_falls_back_and_is_reviewed(edition, market_reports, monkeypatch, tmp_path, capsys):
    sources = [{**source, "edition": edition} for source in market_reports]
    candidate, draft = story_inputs(sources)
    first = {**deepcopy(draft), "why_it_matters": SAMR}
    draft["why_it_matters"] = first_sentence(draft["scenes"][-1]["narration"])
    model = configure_writer(monkeypatch, [candidate, first, draft, review()])
    result = evening_script.build_script(sources, DAY, tmp_path)

    assert result["caption"] == result["why_it_matters"] == SOURCE_LINE
    assert result["caption_fallback"] == "repeats_paragraph"
    assert model.call_count == 4
    assert "Unsupported attribution" in model.call_args_list[2].kwargs["user"]
    assert "Check EVERY spoken claim" in model.call_args.kwargs["system"]
    assert json.loads(model.call_args.kwargs["user"])["script"]["caption"] == SOURCE_LINE
    assert "Caption fallback: repeats_paragraph -> source line" in capsys.readouterr().out
    assert evening_render.build_caption(result).endswith("Source: CNBC; The Verge")


@pytest.mark.parametrize(("why", "reason"), [(SAMR, "attribution"), ("", "empty"), (None, "empty")])
def test_caption_defect_retries_first_then_uses_source_line(why, reason, market_reports, monkeypatch, tmp_path):
    candidate, draft = story_inputs(market_reports)
    draft["why_it_matters"] = why
    model = configure_writer(monkeypatch, [candidate, deepcopy(draft), draft, review()])
    result = evening_script.build_script(market_reports, DAY, tmp_path)
    assert "Correct ALL issues" in model.call_args_list[2].kwargs["user"]
    assert result["caption_fallback"] == reason
    assert result["caption"] == result["why_it_matters"] == SOURCE_LINE
    assert model.call_count == 4


@pytest.mark.parametrize("invalid_ending", [False, True])
def test_strip_failed_fallback_but_keep_caption_contract(invalid_ending, cnbc, monkeypatch, tmp_path):
    candidate, draft = story_inputs(cnbc)
    draft["why_it_matters"] = " "
    actual = evening_render.build_caption

    def build(script):
        if script["why_it_matters"] == "Reported by CNBC.":
            raise ValueError("Why-it-matters repeats the previous fact paragraph")
        if invalid_ending:
            return actual({**script, "question": "No question."})
        return actual(script)

    caption = Mock(side_effect=build)
    monkeypatch.setattr(evening_render, "build_caption", caption)
    model = configure_writer(monkeypatch, [candidate, deepcopy(draft), draft, review()])
    if invalid_ending:
        with pytest.raises(evening_script.EditorialRejected, match="Caption needs one direct viewer question"):
            evening_script.build_script(cnbc, DAY, tmp_path / "writing")
        assert model.call_count == 3
    else:
        script = evening_script.build_script(cnbc, DAY, tmp_path / "writing")
        assert script["caption"] == script["why_it_matters"] == ""
        assert script["caption_fallback"] == "empty"
        blocks = actual(script).split("\n\n")
        assert len(blocks) == 7
        assert blocks[-3] == f"[Daily Brief: {DAY}]"
        assert blocks[-2:] == [script["question"], "Source: CNBC"]
        assert model.call_count == 4
        assert "Check EVERY spoken claim" in model.call_args.kwargs["system"]
        fake_artifact(tmp_path, script, monkeypatch)
        assert evening_publish.validate_artifact(tmp_path, DAY)["caption"] == actual(script)
    assert caption.call_args_list[0].args[0]["caption"] == "Reported by CNBC."
    assert caption.call_args_list[1].args[0]["caption"] == ""


@pytest.mark.parametrize(("defect", "error"), [
    ("number", "unsupported number"),
    ("evidence", "quote is not exact"),
    ("narration", "incomplete sentence"),
    ("visual", "Use a concrete 2–6 word visual subject"),
    ("fact_review", "Narration still fails editorial review"),
])
def test_final_caption_fallback_keeps_hard_gates(defect, error, market_reports, monkeypatch, tmp_path):
    candidate, draft = story_inputs(market_reports)
    first = {**deepcopy(draft), "why_it_matters": ""}
    draft["why_it_matters"] = ""
    if defect == "number":
        draft["question"] = "What happens if the collateral falls to 987654321 dollars?"
    if defect in {"evidence", "narration"}:
        resolve_evidence = evening_script.resolve_evidence

        def invalid_evidence(draft, sources):
            resolved = resolve_evidence(draft, sources)
            if defect == "evidence":
                resolved["scenes"][0]["evidence"][0]["quote"] = "A fabricated excerpt that was never reported."
            else:
                resolved["scenes"][0]["narration"] = "A sentence without an ending"
            return resolved

        monkeypatch.setattr(evening_script, "resolve_evidence", invalid_evidence)
    if defect == "visual":
        draft["scenes"][1]["visual_query"] = "generic"
        monkeypatch.setattr(evening_script, "repair_visual_plans", Mock())
    verdict = review(supported=False, issues=["The loan claim has no factual support."])
    model = configure_writer(monkeypatch, [candidate, first, draft, verdict])
    with pytest.raises(evening_script.EditorialRejected, match=error):
        evening_script.build_script(market_reports, DAY, tmp_path, _narrative_revision=2)
    assert model.call_count == (4 if defect == "fact_review" else 3)


def test_fallback_marker_cannot_skip_caption_structure_or_other_lanes(market_reports):
    _, script = story_inputs(market_reports)
    script.update(date=DAY, sources=market_reports, caption="", why_it_matters="", caption_fallback="empty")
    for edition in ("after_close", "tech_drawn", "daily_news"):
        script["edition"] = edition
        if edition == "daily_news":
            script["caption_fallback"] = "made_up"
        with pytest.raises(ValueError, match="why-it-matters line"):
            evening_render.build_caption(script)


@pytest.mark.parametrize("change_caption", [False, True])
def test_prepublish_qa_checks_exact_stripped_caption_and_still_checks_footage(
        change_caption, market_reports, monkeypatch, tmp_path):
    from tools import prepublish_qa

    _, script = story_inputs(market_reports)
    script.update(date=DAY, sources=market_reports, edition="daily_news",
                  caption="", why_it_matters="", caption_fallback="repeats_paragraph")
    headline = {"text": script["title"]}
    script["headline_claim"] = headline
    quality = {
        "brand": {"cover": {"text": [{"highlight": True, "text": script["title"]}]}, "end": {}},
        "scene_visuals": [{} for _ in script["scenes"]],
    }
    for name in ("supported_tokens", "validate_card", "require_matching_photo_layout"):
        monkeypatch.setattr(prepublish_qa.brand, name, Mock(return_value=True))
    monkeypatch.setattr(prepublish_qa, "require_headline", Mock(return_value=headline))
    caption = evening_render.build_caption(script)
    if change_caption:
        caption = caption.replace("Source: CNBC; The Verge", "Source: Unknown")
    (tmp_path / "caption.txt").write_text(caption)
    error = "Caption does not match reviewed script" if change_caption else "lacks licensed, relevant, reviewed moving video"
    with pytest.raises(prepublish_qa.QARejected, match=error):
        prepublish_qa.check_reel(tmp_path, script=script, quality=quality)
