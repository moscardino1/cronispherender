from copy import deepcopy
from unittest.mock import patch

import pytest

from tests.test_dated_price_writer import configure_writer, market_reports
from tests.test_single_source_forced import DAY, cnbc, story_inputs
from tools import evening_script
from tools.attribution_check import attribution_defects
from tools.test_evening_briefing import draft, reports

DOJ = "The DOJ’s ongoing export probe could impact Nvidia’s global chip shipments, according to the Attorney General."
SAMR = ("The agreement shows how geopolitical constraints can shape chip supply chains, a concern noted by "
        "China’s State Administration for Market Regulation.")
DOJ_SOURCES = [
    {"newsroom": "TechCrunch", "text": "Attorney General Todd Blanche said he saw no evidence of violations."},
    {"newsroom": "CNBC", "text": "The Attorney General said the Justice Department is running multiple "
                                  "investigations into how restricted servers reach China. Nvidia is cooperating."},
]
SAMR_SOURCE = {"newsroom": "Engadget", "text": "China’s State Administration for Market Regulation imposed "
                                             "seven conditions on the Mellanox deal. Two were kept confidential."}


@pytest.mark.parametrize("claim, sources, name", [
    (DOJ, DOJ_SOURCES, "Attorney General"),
    (SAMR, [SAMR_SOURCE], "China’s State Administration for Market Regulation"),
    ("Analysts say prices could fall.", DOJ_SOURCES, "Analysts"),
    ("Attorney General Says The Probe May Affect Nvidia Shipments", DOJ_SOURCES, "Attorney General"),
])
def test_unsupported_claims_include_attribution_and_exact_sentence(claim, sources, name):
    defects = attribution_defects(claim, sources)
    assert len(defects) == 1 and name in defects[0] and claim in defects[0]


@pytest.mark.parametrize("claim, sources", [
    ("The Justice Department is running multiple investigations into how restricted servers reach China, according to the Attorney General.", DOJ_SOURCES),
    ("NVIDIA publicly agreed to keep supplying GPU accelerators to the Chinese market, according to Engadget.", [SAMR_SOURCE]),
    ("China’s State Administration for Market Regulation imposed seven conditions on the Mellanox deal.", [SAMR_SOURCE]),
    ("SAMR said it imposed seven conditions on the Mellanox deal.", [SAMR_SOURCE]),
    ("The agreement covers access, according to the report.", [{}]),
    ("It said the deal is over.", [{}]),
    ("Todd Blanche said he saw no evidence of violations.", [{"text": "Blanche said there was no evidence of violations."}]),
])
def test_supported_controls_and_exempt_attribution(claim, sources):
    assert attribution_defects(claim, sources) == []


def test_consequence_requires_evidence_even_with_shared_terms():
    sources = [{"text": "Attorney General Blanche discussed an export probe covering global chip shipments."}]
    assert attribution_defects(DOJ, sources)[0].startswith("Consequence credited to Attorney General")
    sources[0]["text"] += " The probe may impact global chip shipments."
    assert attribution_defects(DOJ, sources) == []


@pytest.mark.parametrize("text", [None, 7, "", [], "  "])
def test_invalid_text_is_ignored(text):
    assert attribution_defects(text, None) == []


def test_missing_source_body_is_an_empty_report():
    assert attribution_defects("Analysts say prices could fall.", [{}, None])[0].startswith("Attributed to Analysts")
    assert attribution_defects("Analysts say prices could fall.", 7)


@pytest.mark.parametrize("fallback", [False, True])
def test_packaging_repairs_attribution_with_existing_attempt(market_reports, monkeypatch, tmp_path, capsys, fallback):
    first, metadata = story_inputs(market_reports)
    bad = {**deepcopy(metadata), "why_it_matters": SAMR}
    other = deepcopy(bad if fallback else metadata)
    final_text = "Reported by CNBC and The Verge." if fallback else metadata["why_it_matters"]
    verdict = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    model = configure_writer(monkeypatch, [first, bad, other, verdict])
    script = evening_script.build_script(market_reports, DAY, tmp_path)
    assert script["caption"] == script["why_it_matters"] == final_text
    assert model.call_count == 4
    assert "Unsupported attribution in caption/why_it_matters" in model.call_args_list[2].kwargs["user"]
    assert sum("Check EVERY spoken claim" in call.kwargs["system"] for call in model.call_args_list) == 1
    logs = capsys.readouterr().out
    assert "Attribution check: 1 defect(s)" in logs
    assert ("replaced unsupported why-it-matters" in logs) is fallback


def test_after_close_keeps_existing_packaging_path(draft, reports, monkeypatch, tmp_path, capsys):
    from tools.test_evening_briefing import DAY as MARKET_DAY

    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    draft["why_it_matters"] = SAMR
    for scene in draft["scenes"]:
        scene["evidence"] = [{"source_id": item["id"], "evidence_id": "0"} for item in reports]
    verdict = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    model = configure_writer(monkeypatch, [{"narration": narration}, draft, verdict])
    with patch("tools.attribution_check.attribution_defects") as check:
        result = evening_script.build_script(reports, MARKET_DAY, tmp_path)
    assert result["why_it_matters"] == SAMR
    assert model.call_count == 3
    assert "Attribution check:" not in capsys.readouterr().out
    check.assert_not_called()
