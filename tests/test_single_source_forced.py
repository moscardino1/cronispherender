from copy import deepcopy
from datetime import datetime, timedelta
from html import escape
import json
from pathlib import Path
from unittest.mock import Mock

from PIL import Image
import pytest
import yaml

from tests.test_forced_news_sources import DAY, NOW, fake_pages, page, runner
from tools import daily_news_sources as news, evening_publish, evening_script as writer
from tools import hot_story_scout, reel_credits, reel_replay, video_briefing
from tools import run_evening_briefing_job as job
from tools.evening_render import build_caption, digest, dump
from tools.tech_history_branding import BODY_LAYOUT

URLS = [f"https://www.cnbc.com/bitcoin-loan-{i}" for i in range(4)]
STORY = "Bitcoin Selloff Tests Trump Media Loan"
FACTS = (
    "CNBC estimates the drop in bitcoin put the collateral behind the Trump Media loan under pressure. "
    "The loan agreement allows the lender to sell bitcoin once the balance equals 87% of the value of its collateral. "
    "Under the agreement Trump Media has 12 hours to respond to a margin call. The margin-call threshold is redacted. "
    "It remains unclear whether Trump Media reached the liquidation threshold, received a margin call or supplied more collateral. "
    "The price observed in the selloff was near CNBC's estimated range where a lender sale could occur. "
    "The report could not establish an exact price that would trigger any sale. This estimate comes from CNBC's analysis of the terms. "
    "The available documents identify terms in the loan, rather than showing what happened to the collateral during the selloff. "
)
PASSAGES = [
    "CNBC reports that falling bitcoin prices put Trump Media's loan under pressure.",
    "The lender could sell bitcoin if debt reaches 87% of the collateral's value.",
    "The agreement gives the borrower 12 hours to respond to a margin call.",
    "CNBC says it remains unclear whether the threshold was reached, a margin call came, or more bitcoin collateral was supplied.",
]


@pytest.mark.parametrize("count", [1, 2, 3])
def test_parse_single_source_accepts_one_to_three_cnbc_urls(count):
    raw = ",\n".join([*URLS[:count], URLS[0] + "/#headline"])
    assert news.parse_source_urls(raw, single_source=True) == URLS[:count]


@pytest.mark.parametrize("raw,message", [
    ("", "needs 1 to 3"), (" ".join(URLS), "needs 1 to 3"),
    ("https://www.theguardian.com/report", "limited to www.cnbc.com; got www.theguardian.com"),
    ("http://www.cnbc.com/report", "must use HTTPS"),
    ("https://user@www.cnbc.com/report", "without userinfo"),
    ("https://www.cnbc.com:444/report", "port 443"),
])
def test_single_source_url_restrictions(raw, message):
    with pytest.raises(ValueError, match=message):
        news.parse_source_urls(raw, single_source=True)
    with pytest.raises(ValueError, match="2 to 4"):
        news.parse_source_urls(URLS[0])


def cnbc_page(hours=1):
    published = (NOW - timedelta(hours=hours)).isoformat()
    return (f'<meta property="og:title" content="{STORY}"><meta name="author" content="Test reporter">'
            f'<meta property="article:published_time" content="{published}">'
            f'<div class="ArticleBody-articleBody"><p>{escape(FACTS)}</p></div>').encode()


@pytest.mark.parametrize("count", [1, 3])
def test_single_source_collection_keeps_all_articles_in_order_without_rankers(monkeypatch, count):
    read = fake_pages(monkeypatch, {url: cnbc_page() for url in URLS[:count]})
    select = Mock(side_effect=AssertionError("No pair ranking for one newsroom"))
    scout = Mock(side_effect=AssertionError("No scout for explicit URLs"))
    monkeypatch.setattr(news, "select_reports", select)
    monkeypatch.setattr(hot_story_scout, "collect", scout)
    reports = news.collect_explicit_reports(URLS[:count], DAY, now=NOW, single_source=True)
    assert [item["url"] for item in reports] == URLS[:count]
    assert [item["id"] for item in reports] == [f"s{i}" for i in range(count)]
    assert all(item["edition"] == "daily_news" and item["newsroom"] == "CNBC"
               and item["single_source"] is True and item["forced"] is True
               and "breaking_window" not in item for item in reports)
    assert all(call.kwargs == {"same_host": True} for call in read.call_args_list)
    select.assert_not_called()
    scout.assert_not_called()


@pytest.mark.parametrize("updates,options,error", [
    ({"title": "AI chips support faster image recognition"}, {}, "does not share a headline subject"),
    ({}, {"excluded_urls": [URLS[1]]}, "excluded URL"),
    ({}, {"recent_stories": [{"editorial_sources": [URLS[1]]}]}, "recently covered"),
    ({"published": (NOW - timedelta(hours=49)).isoformat()}, {}, "stale"),
    ({"author": ""}, {}, "attributed full-text"),
    ({"short": True}, {}, "complete article body"),
])
def test_single_source_rejection_names_the_offending_url(monkeypatch, updates, options, error):
    other = page(**{"title": STORY, "published": (NOW - timedelta(hours=1)).isoformat(), **updates})
    fake_pages(monkeypatch, {URLS[0]: cnbc_page(), URLS[1]: other})
    with pytest.raises(ValueError, match=error) as exc:
        news.collect_explicit_reports(URLS[:2], DAY, now=NOW, single_source=True, **options)
    assert URLS[1] in str(exc.value)


@pytest.mark.parametrize("reports,expected", [
    ([], False),
    ([{"newsroom": "CNBC"}], False),
    ([{"newsroom": "CNBC", "single_source": "true"}], False),
    ([{"newsroom": "CNBC", "single_source": True}], True),
    ([{"newsroom": "CNBC", "single_source": True}] * 2, True),
    ([{"newsroom": "Wired", "automatic_single_source": True}], True),
    ([{"newsroom": "Wired", "automatic_single_source": True},
      {"newsroom": "The Verge", "automatic_single_source": True}], False),
    ([{"newsroom": "CNBC", "single_source": True}, {"newsroom": "The Verge", "single_source": True}], False),
    ([{"newsroom": "CNBC", "single_source": True}, {"newsroom": "CNBC"}], False),
])
def test_single_source_marker_requires_all_reports_from_one_newsroom(reports, expected):
    assert writer.single_source(reports) is expected


def test_automatic_single_source_reuses_grounded_validation_without_forced_marker(cnbc):
    automatic = [{key: value for key, value in cnbc[0].items() if key not in {"single_source", "forced"}}]
    automatic[0]["automatic_single_source"] = True
    candidate, draft = story_inputs(automatic)
    writer.resolve_evidence(draft, automatic)
    assert writer.single_source(automatic)
    assert writer.grounded_narration(candidate, automatic)[0] == " ".join(PASSAGES)
    assert writer.validate_draft(draft, automatic, DAY)["edition"] == "daily_news"
    assert automatic[0].get("forced") is not True
    unsupported = deepcopy(candidate)
    unsupported["sentences"][1]["text"] = "The lender could sell if debt reaches 99% of collateral value."
    with pytest.raises(ValueError, match="absent from its selected source"):
        writer.grounded_narration(unsupported, automatic)


@pytest.fixture
def cnbc(monkeypatch):
    fake_pages(monkeypatch, {URLS[0]: cnbc_page(hours=40)})
    return news.collect_explicit_reports(URLS[:1], DAY, now=NOW, single_source=True)


def story_inputs(sources):
    refs = [{"source_id": source["id"], "evidence_id": excerpt["id"]}
            for source in sources for excerpt in writer.evidence_catalog(source)[:3]]
    candidate = {"sentences": [{"text": sentence, "evidence": deepcopy(refs)} for sentence in PASSAGES]}
    excerpt = writer.evidence_catalog(sources[0])[0]
    lead = {"source_id": sources[0]["id"], "evidence_id": excerpt["id"],
            "subject": "Trump Media's loan", "action": "faces pressure as bitcoin falls",
            "qualifications": ["CNBC estimates", "the report does not establish a sale"]}
    candidate["lead_evidence"] = lead
    scenes = writer.narration_scenes(" ".join(PASSAGES))
    queries = ["bitcoin prices", "bitcoin trading", "loan agreement", "bitcoin collateral"]
    for scene, query in zip(scenes, queries):
        scene.update(headline=query.title(), visual_query=query, evidence=deepcopy(refs))
    draft = {
        "title": "Bitcoin's fall tests Trump Media's loan.",
        "caption": "CNBC's estimate shows why collateral values matter to lenders.",
        "why_it_matters": "CNBC's estimate shows why collateral values matter to lenders.",
        "question": "How should lenders value volatile collateral?",
        "cover_query": queries[0],
        "scenes": scenes,
        "lead_evidence": {**lead, "publisher": sources[0]["newsroom"], "quote": excerpt["quote"]},
    }
    return candidate, draft


def test_writer_keeps_existing_two_newsroom_errors_and_number_gate(cnbc):
    candidate, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    assert writer.grounded_narration(candidate, cnbc)[0] == " ".join(PASSAGES)
    assert writer.validate_draft(draft, cnbc, DAY)["edition"] == "daily_news"
    unmarked = [{key: value for key, value in cnbc[0].items() if key != "single_source"}]
    with pytest.raises(ValueError, match="Grounded narration needs two independent newsrooms"):
        writer.grounded_narration(candidate, unmarked)
    with pytest.raises(ValueError, match="Support the script with two independent newsrooms"):
        writer.validate_draft(draft, unmarked, DAY)
    candidate["sentences"][1]["text"] = "The lender could sell if the ratio reaches 99%."
    with pytest.raises(ValueError, match="numbers.*99.*absent"):
        writer.grounded_narration(candidate, cnbc)


def test_daily_news_word_count_is_advisory_not_a_publish_gate(cnbc):
    _, draft = story_inputs(cnbc)
    additions = [
        "Falling bitcoin prices put the collateral behind this loan under pressure, CNBC reports. The agreement compares the loan balance with the value of bitcoin pledged as collateral.",
        "The lender's sale rights depend on a debt-to-collateral ratio set in the agreement. That threshold describes when a lender could sell; it does not show a sale happened during this episode.",
        "The borrower gets time to respond if a margin call arrives. The report does not confirm whether the borrower received a call or added more assets.",
        "CNBC says the available records do not establish what happened to the collateral. A falling market value alone does not prove the lender took control of it. The documents describe contract terms, rather than confirming an action by the lender.",
    ]
    for scene, addition in zip(draft["scenes"], additions):
        scene["narration"] += " " + addition
        scene["evidence"] = [{"source_id": cnbc[0]["id"], "evidence_id": excerpt["id"]}
                             for excerpt in writer.evidence_catalog(cnbc[0])]
    writer.resolve_evidence(draft, cnbc)
    assert len(" ".join(scene["narration"] for scene in draft["scenes"]).split()) > writer.MAX_WORDS
    assert writer.validate_draft(draft, cnbc, DAY)["edition"] == "daily_news"


def test_number_compaction_still_needs_the_source_count_and_four_claims(cnbc):
    texts = [
        "Bitcoin fell.", "One estimate was 11%.", "Another estimate was 12%.",
        "An estimate was 13%.", "One estimate was 14%.", "Another estimate was 15%.",
        "Collateral determines when the lender can sell.",
    ]
    claims = [{"text": text, "evidence": [{"source_id": "s0"}]} for text in texts]
    unmarked = [{**cnbc[0], "single_source": False}]
    assert writer.compact_grounded_numbers(claims, unmarked) == claims
    compacted = writer.compact_grounded_numbers(claims, cnbc)
    assert 4 <= len(compacted) < len(claims) and compacted[0] == claims[0] and compacted[-1] == claims[-1]


@pytest.mark.parametrize("field,text,message", [
    ("speech", "Bitcoin prices put the loan at risk.", "must name CNBC in narration"),
    ("caption", "CNBC says the account was liquidated.", "unconfirmed event as fact: was liquidated"),
    ("caption", "CNBC says a margin call was issued.", "unconfirmed event as fact: margin call was"),
    ("caption", "CNBC says the company added more collateral.", "unconfirmed event as fact: added more collateral"),
    ("question", "Who was wiped out?", "unconfirmed event as fact: wiped out"),
    ("title", "Bitcoin collateral liquidated as prices fell.", "title must stay cautious"),
])
def test_single_source_draft_rejects_missing_attribution_and_unconfirmed_claims(cnbc, field, text, message):
    _, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    if field == "speech":
        for scene in draft["scenes"]:
            scene["narration"] = scene["narration"].replace("CNBC", "The report")
        draft["scenes"][0]["narration"] = text
    else:
        draft[field] = text
        if field == "caption":
            draft["why_it_matters"] = text
    with pytest.raises(ValueError, match=message):
        writer.validate_draft(draft, cnbc, DAY)


def test_single_source_draft_allows_source_supported_phrase_in_caption(cnbc):
    _, draft = story_inputs(cnbc)
    cnbc[0]["text"] += " A margin call was issued."
    writer.resolve_evidence(draft, cnbc)
    draft["caption"] = "CNBC reports that a margin call was issued."
    assert writer.validate_draft(draft, cnbc, DAY)["caption"] == draft["caption"]


def test_lede_and_first_two_open_questions_only_use_anchor():
    lead = "Falling bitcoin prices are testing a loan backed by crypto."
    low = "Friday's low was within the estimated selling range, though the precise trigger remains unclear."
    questions = "It is unclear whether the borrower reached the threshold, received a margin call or posted more collateral."
    assert writer.single_source_must_cover([
        {"text": f"{lead} The terms were redacted. {low} {questions} The close is not yet known."},
        {"text": "An unrelated secondary text. Its result is unclear."},
    ]) == {"open_questions": [low, questions]}


@pytest.mark.parametrize("scene,narration,message", [
    (-1, "CNBC described the terms of the bitcoin loan.", "takeaway must state"),
])
def test_single_source_draft_requires_lede_and_open_questions(cnbc, scene, narration, message):
    _, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    draft["scenes"][scene]["narration"] = narration
    with pytest.raises(ValueError, match=message):
        writer.validate_draft(draft, cnbc, DAY)


def test_single_source_lead_uses_exact_evidence_not_word_overlap(cnbc):
    _, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    draft["scenes"][0]["narration"] = "CNBC says a crypto-backed borrower may face lender action."
    # The paraphrase has fewer than three meaningful words in common with the
    # first source sentence, while the selected excerpt still states the event.
    assert writer.validate_draft(draft, cnbc, DAY)["edition"] == "daily_news"


def test_single_source_lead_rejects_missing_or_mismatched_evidence(cnbc):
    _, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    draft["lead_evidence"]["quote"] = "A different excerpt."
    with pytest.raises(ValueError, match="does not match the selected lead excerpt"):
        writer.validate_draft(draft, cnbc, DAY)


def test_single_source_lead_can_bind_an_event_excerpt_after_the_first_excerpt():
    source = {"id": "s0", "newsroom": "CNBC", "text":
              "Background context is provided here. " + "Routine background wording. " * 15 +
              "CNBC reports the lender began a review of the collateral after bitcoin fell."}
    excerpts = writer.evidence_catalog(source)
    assert len(excerpts) > 1
    event = next(item for item in excerpts if "began a review" in item["quote"])
    claims = [{"evidence": [{"source_id": "s0", "evidence_id": event["id"]}]}]
    bound = writer.bind_lead_evidence({"source_id": "s0", "evidence_id": event["id"],
        "subject": "the lender", "action": "started reviewing collateral", "qualifications": ["after bitcoin fell"]},
        [source], claims)
    assert bound["quote"] == event["quote"]


def test_single_source_lead_is_reused_in_repair_and_final_review(cnbc, monkeypatch, tmp_path):
    first, draft = story_inputs(cnbc)
    missing = {key: value for key, value in first.items() if key != "lead_evidence"}
    review = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    model = Mock(side_effect=[missing, first, draft, review])
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)
    writer.build_script(cnbc, DAY, tmp_path / "lead-repair")
    repair_input = json.loads(model.call_args_list[1].kwargs["user"])
    assert repair_input["lead_evidence_candidates"]
    assert "lead_evidence.quote" in repair_input["revision_instruction"]
    final_review = json.loads(model.call_args_list[-1].kwargs["user"])
    assert final_review["script"]["lead_evidence"] == writer.bind_lead_evidence(
        first["lead_evidence"], cnbc, first["sentences"])


@pytest.mark.parametrize("can_repair", [True, False])
def test_hot_repairs_malformed_writer_output_within_same_story(cnbc, monkeypatch, tmp_path, can_repair):
    complete, packaging = story_inputs(cnbc)
    malformed = [
        {"sentences": complete["sentences"]},
        {"sentences": complete["sentences"][:1], "lead_evidence": complete["lead_evidence"]},
        {**complete, "lead_evidence": {"source_id": "s0", "evidence_id": "0"}},
    ]
    verdict = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True),
               "issues": []}
    returns = [*malformed[:2], complete, packaging, verdict] if can_repair else malformed
    model = Mock(side_effect=returns)
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)

    if can_repair:
        script = writer.build_script(cnbc, DAY, tmp_path, hot_slot=True)
        assert script["lead_evidence"]["subject"] == complete["lead_evidence"]["subject"]
        assert model.call_count == 5
    else:
        with pytest.raises(writer.EditorialRejected, match="Field required"):
            writer.build_script(cnbc, DAY, tmp_path, hot_slot=True)
        assert model.call_count == 3

    original = json.loads(model.call_args_list[0].kwargs["user"])
    for call in model.call_args_list[1:3]:
        repair = json.loads(call.kwargs["user"])
        assert repair["source_evidence"] == original["source_evidence"]
        assert repair["response_schema"] == original["response_schema"]
        assert "previous_response" not in repair
        assert "one complete JSON object" in repair["revision_instruction"]


def test_hot_repairs_excess_quotation_before_packaging(cnbc, monkeypatch, tmp_path):
    first, packaging = story_inputs(cnbc)
    verdict = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True),
               "issues": []}
    copies = Mock(side_effect=[[("CNBC", 29)], *([[]] * 12)])
    model = Mock(side_effect=[first, first, packaging, verdict])
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr(writer, "copied_words_by_source", copies)
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)
    writer.build_script(cnbc, DAY, tmp_path, hot_slot=True)
    repair = json.loads(model.call_args_list[1].kwargs["user"])
    assert "quotation limit" in repair["fix_all"][0]
    assert "Rewrite copied passages" in repair["revision_instruction"]
    assert model.call_count == 4


def test_hot_review_regeneration_does_not_reset_writer_budget(cnbc, monkeypatch, tmp_path):
    good, packaging = story_inputs(cnbc)
    missing = dict(good)
    missing.pop("lead_evidence")
    review = {"supported": False, "natural_spoken": True, "coherent": True, "visuals_relevant": True,
              "issues": ["Opening narration needs a more precise attribution"]}
    model = Mock(side_effect=[missing, good, packaging, review, missing])
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)
    with pytest.raises(writer.EditorialRejected, match="Lead evidence plan is missing"):
        writer.build_script(cnbc, DAY, tmp_path, hot_slot=True)
    assert model.call_count == 5  # Three writer calls, one packaging call and one review.


def test_single_source_without_open_questions_needs_no_uncertainty_phrase(cnbc):
    cnbc[0]["text"] = cnbc[0]["text"].replace("unclear", "uncertain")
    _, draft = story_inputs(cnbc)
    writer.resolve_evidence(draft, cnbc)
    draft["scenes"][-1]["narration"] = "CNBC described the terms of the bitcoin loan."
    assert writer.validate_draft(draft, cnbc, DAY)["edition"] == "daily_news"


def fake_artifact(folder, script, monkeypatch):
    dump(folder / "script.json", {**script, "pilot": False})
    video = folder / "evening-briefing.mp4"
    video.write_bytes(b"mock video")
    for name in ("reel_cover.jpg", "source_end_card.png", "series_end_card.png"):
        Image.new("RGB", (1080, 1920)).save(folder / name)
    (folder / "caption.txt").write_text(build_caption(script))
    quality = {key: digest(folder / name) for key, name in [
        ("sha256", video.name), ("script_sha256", "script.json"),
        ("cover_sha256", "reel_cover.jpg"), ("caption_sha256", "caption.txt"),
    ]}
    quality.update(version=writer.VERSION, body_layout=BODY_LAYOUT, passed=True, scene_visuals=[
        {"scene": i, "kind": "video", "stock_url": f"https://www.pexels.com/video/{i}", "stock_author": "Test creator",
         "stock_license": "Pexels", "stock_license_url": "https://www.pexels.com/license/"} for i in range(4)
    ], source_end_card={
        "card_sha256": digest(folder / "source_end_card.png"),
        "series_card": {"card_sha256": digest(folder / "series_end_card.png"), "series": "Daily Brief"},
        "sources": [s["url"] for s in script["sources"]],
    })
    dump(folder / "video_quality.json", quality)
    validate_source = evening_publish.validate_source
    monkeypatch.setattr(evening_publish, "validate_source", lambda source, day: validate_source(source, day, now=NOW))
    monkeypatch.setattr(reel_credits, "require_end_card", Mock())
    monkeypatch.setattr(video_briefing, "verify_media", Mock(return_value={"duration": 54, "narration_duration": 48}))
    monkeypatch.setattr("tools.prepublish_qa.check_reel", Mock(return_value={"passed": True}))


@pytest.mark.parametrize("single", [False, True])
def test_build_script_uses_conditional_writer_and_reviewer_contract_and_validates_artifact(cnbc, monkeypatch, tmp_path, single):
    sources = cnbc if single else [{**cnbc[0], "single_source": False}, {
        **cnbc[0], "id": "s1", "newsroom": "The Guardian", "publisher": "The Guardian", "single_source": False,
        "url": "https://www.theguardian.com/bitcoin-loan",
    }]
    candidate, draft = story_inputs(sources)
    review = {**dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True), "issues": []}
    model = Mock(side_effect=[candidate, draft, review])
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "test:free")
    monkeypatch.setattr("tools.openrouter_client.generate_json", model)
    script = writer.build_script(sources, DAY, tmp_path / "writing")
    assert model.call_count == 3
    writer_input = json.loads(model.call_args_list[0].kwargs["user"])
    assert ("single_source_rules" in writer_input) is single
    assert ("Use two newsrooms." in writer_input["instruction"]) is not single
    assert ("Use two independent newsrooms" in model.call_args_list[1].kwargs["system"]) is not single
    assert ("This is a single-source story" in model.call_args_list[2].kwargs["system"]) is single
    if single:
        assert len(writer_input["single_source_rules"]) == 11
        assert writer_input["must_cover"] == writer.single_source_must_cover(sources)
        assert writer_input["lead_evidence_candidates"]
        assert "script.lead_evidence.quote" in model.call_args_list[2].kwargs["system"]
        assert "unclear whether the threshold was reached, a margin call came, or more bitcoin collateral" in script["narration"]
        assert build_caption(script).endswith("Source: CNBC")
    else:
        assert "must_cover" not in writer_input
    fake_artifact(tmp_path, script, monkeypatch)
    checked = evening_publish.validate_artifact(tmp_path, DAY, edition="daily_news")
    assert checked["script"]["sources"] == sources
    assert all(NOW - datetime.fromisoformat(s["published_at"]) == timedelta(hours=40) for s in sources)
    assert checked["caption"].endswith("Source: CNBC" if single else "Source: CNBC; The Guardian")


def test_single_flag_without_urls_stops_before_all_collaborators(runner, monkeypatch):
    monkeypatch.setenv("NEWS_SINGLE_SOURCE", " true ")
    with pytest.raises(ValueError, match="single_source requires source_urls"):
        job.main()
    for mock in runner.values():
        mock.assert_not_called()


def test_single_preview_passes_flag_to_collector(runner, monkeypatch):
    from tools.white_story import FORMAT

    monkeypatch.setenv("NEWS_SINGLE_SOURCE", "true")
    monkeypatch.setenv("NEWS_SOURCE_URLS", URLS[0])
    assert job.main() == {"published": False}
    assert runner["collect_explicit_reports"].call_args.args[:2] == ([URLS[0]], DAY)
    assert runner["collect_explicit_reports"].call_args.kwargs["single_source"] is True
    assert runner["render_with_visual_recovery"].call_args.args[0]["presentation"] == FORMAT
    runner["restore"].assert_not_called()


@pytest.mark.parametrize("marked", [False, True])
def test_reuse_requires_matching_preview_marker_and_urls(runner, monkeypatch, marked):
    monkeypatch.setenv("NEWS_SOURCE_URLS", URLS[0])
    monkeypatch.setenv("NEWS_SINGLE_SOURCE", "true")
    monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    preview = Path("output/evening_briefing/script.json")
    preview.parent.mkdir(parents=True)
    from tools.white_story import FORMAT

    dump(preview, {"presentation": FORMAT,
                   "sources": [{"url": URLS[0] + "/#review", **({"single_source": True} if marked else {})}]})
    if marked:
        assert job.main() == {"queued": True}
        with pytest.raises(ValueError, match="flag does not match"):
            job.forced_urls_match(preview.parent, URLS[:2])
        with pytest.raises(ValueError, match="URLs do not match|source_urls do not match"):
            job.forced_urls_match(preview.parent, URLS[1:2], single_source=True)
    else:
        with pytest.raises(ValueError, match="flag does not match"):
            job.main()
        runner["validate_artifact"].assert_not_called()
        runner["defer"].assert_not_called()
    runner["render_with_visual_recovery"].assert_not_called()


def test_unforced_reuse_cannot_enqueue_single_source_preview(runner, monkeypatch):
    monkeypatch.setenv("REUSE_EVENING_ARTIFACT", "true")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    runner["validate_artifact"].return_value = {"script": {"sources": [{"url": URLS[0], "single_source": True}]}}
    with pytest.raises(ValueError, match="flag does not match"):
        job.main()
    runner["defer"].assert_not_called()


def test_archived_preview_with_multiple_cnbc_articles_cannot_bypass_opt_in(runner, monkeypatch):
    monkeypatch.setenv("REPLAY_EVENING", "true")
    monkeypatch.setenv("REPLAY_SOURCE_RUN", "123")
    monkeypatch.setattr(reel_replay, "archived_sources", Mock(return_value=[
        {"url": url, "single_source": True} for url in URLS[:2]]))
    with pytest.raises(ValueError, match="cannot be used as an archived replay"):
        job.main()
    runner["write_story"].assert_not_called()


def test_workflow_single_source_is_a_default_off_dispatch_input():
    workflow = yaml.load((news.ROOT / ".github/workflows/daily-youtube-summary.yml").read_text(), Loader=yaml.BaseLoader)
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["single_source"]["type"] == "boolean" and inputs["single_source"]["default"] == "false"
    assert inputs["source_urls"]["type"] == "string" and inputs["reuse_run_id"]["type"] == "string"
    assert workflow["on"]["schedule"] == [{"cron": "30 17 * * *", "timezone": "America/Toronto"}]
    reel = workflow["jobs"]["evening-reel"]
    assert reel["concurrency"] == {"group": "cronisphere-news-reel", "cancel-in-progress": "false"}
    step = next(step for step in reel["steps"] if step.get("name") == "Source, write, render and publish")
    assert step["env"]["NEWS_SOURCE_URLS"] == "${{ inputs.source_urls }}"
    assert step["env"]["NEWS_SINGLE_SOURCE"] == "${{ inputs.single_source }}"
