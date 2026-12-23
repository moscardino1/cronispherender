from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from tests.test_single_source_forced import DAY, cnbc, story_inputs
from tools import evening_script as writer

THURSDAY = "On Thursday, Bitcoin prices fell to around $52,000."
FRIDAY = "On Friday, Bitcoin fell below $50,000 for the first time in two years."
ERROR = "date the price/market figure"


def test_december_fifth_undated_thursday_price_fails():
    assert writer.undated_market_figure("Bitcoin fell to around $52,000, a two-year low", [THURSDAY])
    assert not writer.undated_market_figure("On Thursday, Bitcoin fell to around $52,000, a two-year low", [THURSDAY])
    assert writer.undated_market_figure("On Friday, Bitcoin fell to $52,000.", [THURSDAY, FRIDAY])
    assert writer.undated_market_figure("Bitcoin fell to 52,000 dollars.", [THURSDAY])


def test_each_price_matches_its_own_source_day_in_the_same_sentence():
    assert writer.undated_market_figure("Bitcoin fell to $52,000. It then fell below $50,000.", [THURSDAY, FRIDAY])
    assert writer.undated_market_figure("Bitcoin fell to $52,000 and then below $50,000 on Friday.", [THURSDAY, FRIDAY])
    assert writer.undated_market_figure("Thursday was volatile. Bitcoin fell to $52,000.", [THURSDAY, FRIDAY])
    assert not writer.undated_market_figure("Bitcoin fell to $52,000 on Thursday. On Friday it fell below $50,000.",
                                            [THURSDAY, FRIDAY])


@pytest.mark.parametrize("source,bare,dated", [
    ("Shares rose 2.5 percent on Dec. 4.", "Shares rose 2.5%.", "Shares rose 2.5% on Dec. 4."),
    ("At 11:30, shares rose 7%.", "Shares rose 7%.", "Shares rose 7% at 11:30."),
    ("On Thursday, the market value fell to €4 billion.", "Market value fell to €4B.",
     "Market value fell to €4B on Thursday."),
])
def test_recognizes_percent_month_day_time_and_currency_units(source, bare, dated):
    assert writer.undated_market_figure(bare, [source])
    assert not writer.undated_market_figure(dated, [source])


def test_non_market_amounts_skip_heuristic_and_market_estimates_need_source_date():
    assert not writer.undated_market_figure("The company raised $40 million.", ["The company raised $40 million."])
    assert not writer.undated_market_figure("Revenue rose 40% last year.", ["The company's revenue rose 40%."])
    assert not writer.undated_market_figure("The company raised $40 million.", ["The company raised funding worth $40 million."])
    assert writer.undated_market_figure("Shares climbed 7%.", ["Funding news lifted shares 7% on Friday."])
    assert not writer.undated_market_figure("The contract sets a 40% threshold.", ["The contract sets a 40% threshold."])
    assert writer.undated_market_figure("Bitcoin fell to $52,000 on Friday.", ["Bitcoin prices fell to $52,000."])
    assert not writer.undated_market_figure("The company raised $40 million.", ["On Thursday, shares fell 40%."])


def test_advertised_recurring_fee_is_distinct_from_a_traded_asset_price():
    assert not writer.undated_market_figure("The device costs $999 per month.", [
        "The price of the device is $999 a month."])
    assert writer.undated_market_figure("Shares fell by $40 per month.", [
        "On Thursday, shares fell by $40 per month on average."])
    assert not writer.undated_market_figure("The device formerly shipped for $249.", [
        "Its previous price was $249, up from $99 for preorders."])
    assert not writer.undated_market_figure("Inference costs can reach $500.", [
        "The company defended the price, estimating inference costs of $500 to $900 per month."])
    assert writer.undated_market_figure("Shares fell to $40.", [
        "Shares fell to $40 on Thursday when preorders opened."])


@pytest.fixture
def market_reports(cnbc):
    return [{**cnbc[0], "single_source": False, "text": cnbc[0]["text"] + " " + THURSDAY},
            {**cnbc[0], "id": "s1", "newsroom": "The Verge", "publisher": "The Verge",
             "url": "https://www.theverge.com/crypto", "single_source": False,
             "text": cnbc[0]["text"] + " " + FRIDAY}]


@pytest.mark.parametrize("field", ["title", "headline_claim"])
def test_title_and_stored_cover_claim_need_matching_dates(market_reports, field):
    _, draft = story_inputs(market_reports)
    writer.resolve_evidence(draft, market_reports)
    text = "Bitcoin fell to $52,000."
    draft[field] = text if field == "title" else {"text": text}
    assert f"{field}: {ERROR}" in writer.draft_errors(draft, market_reports)
    with pytest.raises(ValueError, match=f"{field}: {ERROR}"):
        writer.validate_draft(draft, market_reports, DAY)
    dated = "Bitcoin fell to $52,000 on Thursday."
    draft[field] = dated if field == "title" else {"text": dated}
    assert writer.validate_draft(draft, market_reports, DAY)["edition"] == "daily_news"
    draft[field] = "Bitcoin fell as its price came under pressure." if field == "title" else {"text": "Bitcoin fell."}
    assert f"{field}: {ERROR}" not in writer.draft_errors(draft, market_reports)


def test_scene_validation_uses_exact_cited_newsroom_and_skips_tech_files(market_reports):
    _, draft = story_inputs(market_reports)
    writer.resolve_evidence(draft, market_reports)
    draft["scenes"][1]["narration"] = "Bitcoin fell to around $52,000, a two-year low."
    assert f"scenes[1]: {ERROR}" in writer.draft_errors(draft, market_reports)
    with pytest.raises(ValueError, match=r"scenes\[1\]: date the price"):
        writer.validate_draft(draft, market_reports, DAY)
    tech = [{**report, "edition": "tech_files"} for report in market_reports]
    assert all(ERROR not in error for error in writer.draft_errors(draft, tech))
    assert writer.validate_draft(draft, tech, DAY)["edition"] == "tech_files"
    draft["scenes"][1]["narration"] = "On Thursday, Bitcoin fell to around $52,000, a two-year low."
    assert writer.validate_draft(draft, market_reports, DAY)["edition"] == "daily_news"


def configure_writer(monkeypatch, responses):
    model = Mock(side_effect=responses)
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)
    return model


@pytest.mark.parametrize("mode", ["single", "multiple", "tech_files"])
def test_market_rules_reach_writer_packager_and_reviewer_for_daily_brief(cnbc, market_reports, monkeypatch, tmp_path, mode):
    sources = cnbc if mode == "single" else market_reports
    if mode == "tech_files":
        sources = [{**source, "edition": "tech_files"} for source in sources]
    candidate, draft = story_inputs(sources)
    review = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    model = configure_writer(monkeypatch, [candidate, draft, review])
    writer.build_script(sources, DAY, tmp_path)
    spoken, packaging, reviewer = [call.kwargs for call in model.call_args_list]
    payload = json.loads(spoken["user"])
    instruction = payload["single_source_rules"] if mode == "single" else payload["instruction"]
    assert all((rule in instruction) is (mode != "tech_files") for rule in writer.MARKET_RULES)
    assert ("Present-tense claims about markets" in packaging["system"]) is (mode != "tech_files")
    assert ("Reject (supported=false) a price" in reviewer["system"]) is (mode != "tech_files")
    if mode != "tech_files":
        assert "prices from different days" in reviewer["system"]
        assert "causal wording" in reviewer["system"]
        assert "unnamed group" in reviewer["system"]


def test_writer_binds_price_date_repair_before_packaging_and_only_retries_once(
        market_reports, monkeypatch, tmp_path):
    candidate, _ = story_inputs(market_reports)
    candidate["sentences"][1]["text"] = "Bitcoin fell to around $52,000, a two-year low."
    model = configure_writer(monkeypatch, [candidate, deepcopy(candidate)])
    with pytest.raises(writer.EditorialRejected, match=ERROR):
        writer.build_script(market_reports, DAY, tmp_path)
    assert model.call_count == 2
    retry = json.loads(model.call_args.kwargs["user"])
    assert f"scenes[1]: {ERROR}" in retry["fix_all"]
