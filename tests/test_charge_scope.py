import pytest

from tools.evening_script import _charge_scope_errors, draft_errors

WRONG_TITLE = "Nvidia faces DOJ indictment over AI chip export to China"
INDIVIDUALS = "The Justice Department charged three people with diverting Nvidia's AI chips to China. A Megaspeed executive and two men face charges."


def test_supplier_is_not_the_legal_target():
    errors = _charge_scope_errors({"title": WRONG_TITLE}, [{"text": INDIVIDUALS}])
    assert len(errors) == 1 and errors[0].startswith("title: the title names 'Nvidia' as the legal target")


@pytest.mark.parametrize("title, text", [
    ("Three charged with diverting Nvidia chips to China", INDIVIDUALS),
    ("Nvidia settles patent suit for $100 million", "Nvidia agreed to settle the patent suit for $100 million."),
    ("Nvidia expands chip supply", INDIVIDUALS),
    ("Nvidia faces DOJ indictment", "The Justice Department indicted Nvidia on export charges."),
])
def test_supported_or_nonlegal_headline_passes(title, text):
    assert _charge_scope_errors({"title": title}, [{"text": text}]) == []


@pytest.mark.parametrize("text", [
    "Nvidia supplied the chips involved in the indictment.",
    "The Justice Department charged Nvidia executives with diverting chips.",
    "Nvidia was not charged in the investigation.",
])
def test_cooccurrence_does_not_establish_defendant(text):
    assert _charge_scope_errors({"title": WRONG_TITLE}, [{"text": text}])[0].startswith("title:")


def test_draft_errors_checks_title_and_claim_for_daily_news_only():
    draft = {"title": WRONG_TITLE, "headline_claim": {"text": WRONG_TITLE}}
    source = {"id": "s0", "text": INDIVIDUALS, "edition": "daily_news"}
    assert [error.split(":")[0] for error in draft_errors(draft, [source])
            if "legal target" in error] == ["title", "headline_claim"]
    assert not any("legal target" in error for error in draft_errors(draft, [{**source, "edition": "tech_files"}]))
