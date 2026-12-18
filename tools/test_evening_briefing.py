import copy
import hashlib
import io
import json
from datetime import datetime
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest
from PIL import Image
from werkzeug.datastructures import MultiDict

from tools.evening_sources import validate_source, collect_reports, collect_index_report, article_body
from tools.evening_script import short_title, validate_draft, build_script, evidence_catalog, resolve_evidence, narration_scenes, expand_short_narration, repair_narration, copy_tokens
from tools.evening_publish import publication_guard, EveningLedger, FILES, save_upload, validate_artifact, publish, reconcile
from tools.evening_render import build_caption, dump, digest, query_plan
from tools import delivery_queue  # Import before fixtures patch the window clock.

DAY = "2026-09-29"


def test_singular_ap_business_writer_byline_is_verified(reports):
    report = {**reports[1], "text": reports[1]["text"].replace("AP Business Writers.", "By ALEX VEIGA AP Business Writer")}
    assert validate_source(report, DAY)["newsroom"] == "AP"
    with pytest.raises(ValueError, match="byline"):
        validate_source({**report, "text": report["text"].replace("AP Business Writer", "Business Writer")}, DAY)


@pytest.mark.parametrize("query,good,bad", [
    ("TSMC fab plant", "Close-up shot of electronic chip", "Metalworking fab shops"),
    ("CoreWeave data center", "Rows of computer servers", "Corporate office building"),
    ("AI server racks", "Technician inside a data center", "A robot in an office"),
    ("Wall Street screens", "Stock market trading screens", "People walking on a street"),
])
def test_failed_news_scene_queries_have_three_same_subject_alternatives(query, good, bad):
    from tools.reel_visuals import representative
    plan = query_plan(query)
    assert len({q for q, _ in plan}) == 3
    assert all(representative(good, anchors) for _, anchors in plan)
    assert not any(representative(bad, anchors) for _, anchors in plan)
    assert not any("tsmc" in q.lower() or "coreweave" in q.lower() for q, _ in plan)
    assert query_plan(plan[0][0]) == plan


def test_unknown_company_query_does_not_match_generic_factory_or_plant():
    from tools.reel_visuals import representative
    plan = query_plan("ExampleCorp fab plant")
    assert not any(representative("Metalworking fab shops and plants", anchors) for _, anchors in plan)


def test_emoji_search_keeps_its_subject_even_in_software_context():
    from tools.reel_visuals import representative
    plan = query_plan("emoji phone screen", "Software brought emoji to mobile phones.",
                      context="A software update changed how people use emoji.")
    assert len(plan) == 3
    assert all("emoji" in query for query, _ in plan)
    assert all(representative("Emoji on a phone screen", anchors) for _, anchors in plan)
    assert not any(representative("Office building exterior", anchors) for _, anchors in plan)
    assert query_plan(plan[0][0]) == plan


def test_proposed_vehicle_lamps_search_real_lighting_hardware_not_an_unbuilt_product():
    from tools.reel_visuals import representative
    plan = query_plan("cyan car marker light", "NHTSA proposes cyan marker lamps for robotaxis.")
    assert len(plan) == 3 and query_plan(plan[0][0]) == plan
    assert all("cyan" not in query for query, _ in plan)
    assert all(representative("Close-up of a car indicator light", anchors) for _, anchors in plan)
    assert not any(representative("Aerial view of a busy road", anchors) for _, anchors in plan)
    # A different physical subject must keep its own plan.
    assert query_plan("car infotainment screen")[0][0] == "car infotainment screen"


@pytest.mark.parametrize("query,good,bad", [
    ("autonomous robotaxi vehicle", "Waymo autonomous vehicle driving", "Ordinary city traffic"),
    ("car interior driver seat", "Driver holding a steering wheel", "Cars parked outside a shop"),
])
def test_robotaxi_and_driver_scenes_have_three_same_subject_searches(query, good, bad):
    from tools.reel_visuals import representative
    plan = query_plan(query)
    assert len(plan) == 3
    assert all(representative(good, anchors) for _, anchors in plan)
    assert not any(representative(bad, anchors) for _, anchors in plan)
    assert query_plan(plan[0][0]) == plan


@pytest.mark.parametrize("query,good,bad", [
    ("coin cell battery", "CR2032 button battery", "A euro coin spinning on a table"),
    ("laptop stylus", "Artist using a stylus on a drawing tablet", "Person typing on a laptop keyboard"),
])
def test_october_24_failed_subjects_get_distinct_precise_searches(query, good, bad):
    from tools.reel_visuals import representative
    plan = query_plan(query)
    assert len({q for q, _ in plan}) == 3
    assert all(representative(good, anchors) for _, anchors in plan)
    assert not any(representative(bad, anchors) for _, anchors in plan)
    assert query_plan(plan[0][0]) == plan


def test_ready_artifact_rejects_currency_footage_for_a_battery_scene(artifact):
    script_path = artifact / "script.json"
    script = json.loads(script_path.read_text())
    script["scenes"][2]["visual_query"] = "coin cell battery"
    script_path.write_text(json.dumps(script))
    quality_path = artifact / "video_quality.json"
    quality = json.loads(quality_path.read_text())
    quality["script_sha256"] = digest(script_path)
    quality["scene_visuals"][2].update(stock_title="a coin on a table with a wooden surface 19428465",
                                       stock_remote_id="19428465")
    quality_path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="Known wrong footage"):
        validate_artifact(artifact, DAY, pilot=True)


def test_compute_capacity_scene_shows_processors_after_cloud_infrastructure_scene():
    infrastructure = query_plan("CoreWeave data center", "CoreWeave's AI cloud stock recovered.")
    mechanism = query_plan("AI server racks", "Uncertainty remains over how much new compute capacity AI will need.")
    assert infrastructure[0][0] == "data center servers"
    assert mechanism[0][0] == "computer processor"
    assert query_plan(mechanism[0][0]) == mechanism
    from tools.reel_visuals import representative
    assert all(representative("Close up of a CPU", anchors) for _, anchors in mechanism)
    assert not any(representative("Office workers with laptops", anchors) for _, anchors in mechanism)


def test_wafer_search_retries_same_physical_subject_without_production_action():
    from tools.reel_visuals import representative
    plan = query_plan("Semiconductor wafer on production line")
    assert [q for q, _ in plan] == ["Semiconductor wafer on production line", "semiconductor wafer", "silicon wafer"]
    assert all(representative("Close up of silicon wafers", anchors) for _, anchors in plan)
    assert not any(representative("Computer circuit board", anchors) or
                   representative("Stock market trading screen", anchors) for _, anchors in plan)
    assert len(query_plan("semiconductor wafer")) == 2


def test_nvidia_narration_does_not_require_unavailable_wafer_factory_footage():
    plan = query_plan("Semiconductor wafer on production line", "Nvidia’s AI chip shares slid sharply as bond yields rose.")
    assert [q for q, _ in plan] == ["Nvidia graphics card", "Nvidia GPU"]
    assert all("nvidia" in anchors for _, anchors in plan)
    # A story about physical wafer production must retain its actual subject.
    assert query_plan("semiconductor wafer", "A wafer moves through production.")[0][0] == "semiconductor wafer"


def test_nvidia_scene_can_source_identifiable_products_when_headquarters_is_unavailable():
    from tools.reel_visuals import representative
    plan = query_plan("Nvidia headquarters")
    assert plan[0][0] == "Nvidia headquarters"
    assert any(query == "Nvidia graphics card" and representative(
        "Detailed close-up of a GeForce GTX graphics card", anchors)
        for query, anchors in plan)
    assert not any(representative("Office building with generic computer equipment", anchors)
                   for _, anchors in plan)


def test_rate_queries_source_real_subjects_instead_of_invented_charts():
    from tools.reel_visuals import representative
    for query in ["Federal Reserve building", "CME FedWatch chart", "Treasury yield curve graph"]:
        plan = query_plan(query)
        assert not any("chart" in q.lower() or "graph" in q.lower() for q, _ in plan)
        assert any(q == "US dollar banknotes" and representative(
            "Close-up of US dollar bills", anchors) for q, anchors in plan)
        assert not any(representative("Russian ruble banknotes", anchors) for _, anchors in plan)


@pytest.fixture
def reports():
    return [{"id": "s0", "newsroom": "Reuters", "title": "Trading Day: Stocks finish lower",
             "url": "https://wtaq.com/2026/09/29/test/", "published_at": "2026-09-29T21:00:00+00:00",
             "text": "(Reuters) Bond yields weighed on stocks after the market closed. " + "Additional independent reporting about financial markets. "*25},
            {"id": "s1", "newsroom": "AP", "title": "THE CLOSING BELL: Stocks slip",
             "url": "https://www.wptf.com/2026/09/29/test/", "published_at": "2026-09-29T20:30:00+00:00",
             "text": "AP Business Writers. Oil prices fell during the session while stocks closed lower. " + "More independently checked information about the session. "*25}]


@pytest.fixture
def draft():
    passages = [
        "Oil fell, but stocks still struggled as borrowing grew more expensive. Investors watched government bonds closely.",
        "Cheaper oil offered businesses some relief. But rising bond yields left shares facing pressure from another direction.",
        "Higher bond returns give investors an alternative to stocks. Shares then face tougher competition for their money.",
        "Cheaper energy alone could not lift the market. The close showed that borrowing costs still mattered to investors."]
    return {"title": "Stocks Fell Despite Cheaper Oil", "caption": "Oil offered relief while borrowing costs weighed on shares.",
            "why_it_matters": "Higher yields can make alternatives to stocks more attractive.",
            "question": "Which pressure are you watching?", "cover_query": "Federal Reserve building",
            "scenes": [{"role": role, "headline": "Borrowing costs matter", "narration": speech,
                        "visual_query": ["oil stock market", "oil business prices", "borrowing bond returns", "borrowing market close"][i], "evidence": [{"source_id": "s1" if i == 1 else "s0",
                        "quote": "Oil prices fell during the session" if i == 1 else "Bond yields weighed on stocks"}]}
                       for i, (role, speech) in enumerate(zip(["hook", "development", "explanation", "takeaway"], passages))]}


def test_titles_are_written_not_truncated():
    assert short_title("Why stocks fell anyway") == "Why stocks fell anyway"
    for title in ["Stocks fell because…", "Stocks fell because...", "What happened in all the global markets today", "Stocks fell with"]:
        with pytest.raises(ValueError):
            short_title(title)


def test_after_close_short_rewrite_is_not_blocked_by_old_sixty_word_floor(draft, reports):
    from tools.evening_script import draft_errors
    # A natural-speed recording is still measured; packaging must not force
    # 60+ words after a duration-driven rewrite.
    draft["scenes"][0]["narration"] = "Oil fell while rising borrowing costs pressured stocks. Investors watched bond markets closely."
    draft["scenes"][1]["narration"] = "Cheaper oil gave businesses some relief. Bond yields still weighed on shares."
    draft["scenes"][2]["narration"] = "Higher bond returns give investors an alternative to stocks. That creates competition for investment."
    draft["scenes"][3]["narration"] = "Borrowing costs still mattered to investors as the market closed. Cheaper energy did not reverse the decline."
    assert not any("Total spoken words" in issue for issue in draft_errors(draft, reports))


def test_source_requires_exact_et_session_completed_close_and_byline(reports):
    now = datetime.fromisoformat("2026-09-30T13:00:00+00:00")
    assert validate_source(reports[0], DAY, now=now)
    for update in [{"published_at": "2026-09-29T12:00:00+00:00"},
                   {"published_at": "2026-09-30T21:00:00+00:00"}, {"text": "A headline-only snippet"},
                   {"text": "Unattributed market commentary about a closing session. "*30}]:
        with pytest.raises(ValueError):
            validate_source({**reports[0], **update}, DAY, now=now)


def test_source_collection_will_not_use_yesterday_before_close():
    with patch("tools.evening_sources.read_public") as read:
        with pytest.raises(ValueError, match="not closed"):
            collect_reports("2026-09-30", now=datetime.fromisoformat("2026-09-30T13:00:00+00:00"))
        read.assert_not_called()


def test_article_body_excludes_navigation():
    html = "<nav>Advertisements</nav><article><p>" + "Real financial reporting. "*50 + "</p></article>"
    assert "Advertisements" not in article_body(html)
    with pytest.raises(ValueError, match="snippet"):
        article_body("<article><p>Headline only</p></article>")


def test_collector_accepts_ap_descriptive_close_and_excludes_next_asian_session(reports):
    def entry(source, title=None):
        return {"title": title or source["title"], "link": source["url"],
                "published": "Tue, 29 Sep 2026 21:00:00 +0000",
                "content": [{"value": source["text"]}]}
    feeds = [Mock(entries=[entry(reports[0], "Asian shares fall ahead of US jobs data"), entry(reports[0])]),
             Mock(entries=[entry(reports[1], "Bond market swings as AI supports Wall Street")])]
    with patch("tools.evening_sources.read_public", return_value=b"feed") as read, \
         patch("tools.evening_sources.feedparser.parse", side_effect=feeds):
        collected = collect_reports(DAY, now=datetime.fromisoformat("2026-09-30T01:00:00+00:00"))
    assert [s["newsroom"] for s in collected] == ["Reuters", "AP"]
    assert collected[0]["title"] == reports[0]["title"]
    assert collected[1]["title"] == "Bond market swings as AI supports Wall Street"
    assert read.call_count == 2


def test_backup_requires_original_publisher_final_close_and_exact_session(reports):
    url = "https://www.kiplinger.com/investing/stocks/test-stock-market-today"
    index = {"url": "https://www.kiplinger.com/investing/stocks", "newsroom": "Kiplinger"}
    metadata = {"@type": "NewsArticle", "headline": "Nasdaq gains after jobs report",
                "datePublished": "2026-09-29T20:08:39+00:00",
                "publisher": {"name": "Kiplinger"}, "author": {"name": "Staff writer"}}
    body = "By the closing bell, the Nasdaq had risen while stocks finished higher. " + reports[0]["text"]
    html = '<script type="application/ld+json">' + json.dumps(metadata) + '</script><div id="article-body"><p>' + body + '</p><div><p>Subscribe now</p></div></div>'
    now = datetime.fromisoformat("2026-09-30T01:00:00+00:00")
    with patch("tools.evening_sources.read_public", side_effect=[f'<a href="{url}">Report</a>'.encode(), html.encode()]):
        source = collect_index_report(index, DAY, now)
    assert source["newsroom"] == "Kiplinger" and source["author"] == "Staff writer"
    assert "Subscribe now" not in source["text"]
    for update in [{"published_at": "2026-09-29T13:00:00+00:00"},
                   {"published_at": "2026-09-28T20:00:00+00:00"}, {"publisher": "Reuters"},
                   {"author": ""}, {"text": reports[0]["text"]}]:
        with pytest.raises(ValueError):
            validate_source({**source, **update}, DAY, now=now)


@pytest.mark.parametrize("stamp", ["2026-10-03T01:20:00-04:00",
                                   "2026-10-05T10:00:00-04:00"])
def test_delayed_schedule_skips_before_secrets_or_external_requests(stamp, monkeypatch, capsys):
    from tools.run_evening_briefing_job import main
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("CRONISPHERE_PUBLIC_URL", raising=False)
    with patch("tools.run_evening_briefing_job.datetime") as clock, \
         patch("tools.run_evening_briefing_job.EveningLedger") as ledger, \
         patch("tools.run_evening_briefing_job.collect_reports") as collect:
        clock.now.return_value = datetime.fromisoformat(stamp)
        main()
    ledger.assert_not_called()
    collect.assert_not_called()
    assert "skipping stale news" in capsys.readouterr().out


def test_evidence_ids_replace_model_edited_quotes_with_source_text(reports):
    chunks = evidence_catalog(reports[0])
    draft = {"scenes": [{"evidence": [{"source_id": "s0", "evidence_id": "0",
                                      "quote": "Invented... edited quotation"}]}]}
    resolved = resolve_evidence(draft, reports)
    assert resolved["scenes"][0]["evidence"][0]["quote"] == chunks[0]["quote"]
    assert chunks[0]["quote"] in reports[0]["text"]
    draft["scenes"][0]["evidence"][0]["evidence_id"] = "missing"
    with pytest.raises(ValueError, match="supplied"):
        resolve_evidence(draft, reports)


def test_scene_partition_preserves_every_approved_sentence(draft):
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    scenes = narration_scenes(narration)
    assert len(scenes) == 4
    assert " ".join(scene["narration"] for scene in scenes) == narration
    assert all(scene["narration"].endswith(".") for scene in scenes)


def test_short_draft_expansion_keeps_original_sentences_and_final_takeaway(reports):
    original = "Shares recovered as yields eased. Technology companies also rose. Watch the employment report next."
    extra = "Higher yields make borrowing more expensive and offer investors an alternative to holding shares."
    with patch("tools.openrouter_client.generate_json", return_value={"additions": [{"after_sentence": 1, "text": extra}]}):
        expanded = expand_short_narration(original, reports, "capable/writer:free")
    assert expanded == "Shares recovered as yields eased. " + extra + " Technology companies also rose. Watch the employment report next."
    with patch("tools.openrouter_client.generate_json", return_value={"additions": [{"after_sentence": 3, "text": extra}]}):
        with pytest.raises(ValueError, match="final takeaway"):
            expand_short_narration(original, reports, "capable/writer:free")


def test_caption_contains_complete_finance_and_tech_explanation(draft, reports):
    script = validate_draft(draft, reports, DAY)
    caption = build_caption(script)
    assert len(caption) <= 2200
    import re
    joined = re.sub(r"\s+", " ", caption)
    assert all(scene["narration"] in joined for scene in script["scenes"])


def test_pilot_exception_is_explicit_and_narrow():
    now = datetime(2026, 9, 30, 9, tzinfo=ZoneInfo("America/New_York"))
    publication_guard(DAY, True, now=now)
    for day, pilot in [(DAY, False), ("2026-09-28", True), ("2026-09-30", False)]:
        with pytest.raises(ValueError):
            publication_guard(day, pilot, now=now)
    publication_guard("2026-09-30", now=now.replace(hour=19))
    with pytest.raises(ValueError):
        publication_guard(DAY, now=now.replace(hour=19))


def test_valid_original_script_and_independent_evidence(draft, reports):
    script = validate_draft(draft, reports, DAY)
    assert 60 <= len(script["narration"].split()) <= 80
    assert script["title"] == "Stocks Fell Despite Cheaper Oil"
    reports[1]["newsroom"] = "Reuters"
    with pytest.raises(ValueError, match="independent"):
        validate_draft(draft, reports, DAY)


def test_cover_questions_are_rejected_before_media_downloads(draft, reports):
    from tools.evening_script import draft_errors
    draft["title"] = "Why stocks fell anyway"
    assert any("title" in error for error in draft_errors(draft, reports))
    with pytest.raises(ValueError, match="Cover title"):
        validate_draft(draft, reports, DAY)


def test_old_mid_story_headline_layout_cannot_be_republished(artifact):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality.pop("body_layout")
    path.write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="captions-only Reel layout"):
        validate_artifact(artifact, DAY, pilot=True)


def test_tech_files_cover_comes_from_opening_footage_and_uses_origins_layout(draft, reports, tmp_path):
    from pathlib import Path
    from tools.evening_render import render
    from tools.tech_history_branding import render_reel_cover, BODY_LAYOUT
    for report in reports:
        report["edition"] = "tech_files"
    script = validate_draft(draft, reports, DAY)
    script["fact_review"] = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    scenes = [{**scene, "start": i * 8, "end": (i + 1) * 8} for i, scene in enumerate(script["scenes"])]
    def export(command, **kwargs):
        path = Path(command[-1])
        if path.suffix == ".jpg":
            Image.new("RGB", (1280, 720), (40, 80, 120)).save(path)
        else:
            path.write_bytes(b"test media")
    def select(story, scene, folder, stock, i, seconds, used):
        assert scene['visual_queries'] == story.visual_queries
        return "video", tmp_path / f"clip_{i}.mp4", {"stock_url": f"https://pexels.com/video/{i}",
            "stock_author": "Camera operator", "stock_license": "Pexels License",
            "stock_license_url": "https://pexels.com/license/", "visual_review": {"media_sha256": "fixture"}}
    def extract(media, review, destination):
        Image.new("RGB", (1280, 720), (40, 80, 120)).save(destination)
        return {"reviewed": True}
    with patch("tools.reel_speech.load", return_value=(tmp_path / "narration.wav", [{"text": "Oil", "start": .1, "end": .4}])), \
         patch("tools.youtube_daily._media_duration", return_value=32), \
         patch("tools.video_briefing.align_scenes", return_value=scenes), \
         patch("tools.tech_video_review.select_reviewed_clip", side_effect=select) as select_clip, \
         patch("tools.tech_video_review.extract_reviewed_cover", side_effect=extract), \
         patch("tools.tech_video_review.subject_bounds", return_value=None), \
         patch("tools.youtube_daily._render_daily_stock_segment", side_effect=lambda **kw: kw["destination"].write_bytes(b"scene")), \
         patch("tools.evening_render.subprocess.run", side_effect=export), \
         patch("tools.reel_visuals.ensure_cover_visual") as photo_search, \
         patch("tools.tech_history_branding.render_reel_cover", wraps=render_reel_cover) as cover, \
         patch("tools.reel_credits.apply_end_card", return_value={}), \
         patch("tools.brand.manifest", return_value={}), \
         patch("tools.prepublish_qa.check_reel"), \
         patch("tools.video_briefing.verify_media", return_value={"passed": True}):
        quality = render(script, tmp_path)
    photo_search.assert_not_called()
    assert select_clip.call_args_list[0].args[5] == 8.0  # The whole spoken scene starts immediately.
    assert cover.call_args.args[0] == tmp_path / "cover_footage_frame.jpg"
    assert cover.call_args.kwargs == {"series": "Tech Files"}
    assert (tmp_path / "reel_cover.jpg").is_file()
    assert json.loads((tmp_path / "script.json").read_text())["caption_style"] == "story_first_v1"
    assert quality["body_layout"] == BODY_LAYOUT
    assert len(quality["scene_visuals"]) == 4


def test_unsupported_numbers_and_fabricated_evidence_block(draft, reports):
    draft["scenes"][0]["narration"] = draft["scenes"][0]["narration"].replace("Oil fell", "Oil fell 19%")
    with pytest.raises(ValueError, match="number"):
        validate_draft(draft, reports, DAY)
    draft["scenes"][0]["evidence"][0]["quote"] = "A quote which never appeared"
    with pytest.raises(ValueError, match="exact passage"):
        validate_draft(draft, reports, DAY)


def test_paid_model_never_called(reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "openrouter/auto")
    with patch("tools.openrouter_client.generate_json") as generate:
        with pytest.raises(RuntimeError, match="free-only"):
            build_script(reports, DAY, tmp_path)
        generate.assert_not_called()


def test_factual_opening_can_explain_context_without_a_runtime_cap(draft, reports):
    draft["scenes"][0]["narration"] = (
        "Oil prices fell during the session, but stocks still struggled as borrowing became more expensive for businesses. "
        "Investors watched government bonds closely.")
    draft["title"] = draft["scenes"][0]["narration"].split(". ")[0] + "."
    draft["scenes"][-1]["narration"] += (
        " Investors followed the market through the closing session." * 7)
    script = validate_draft(draft, reports, DAY)
    assert 125 < len(script["narration"].split()) <= 135
    assert len(script["title"].split()) == 17
    # Longer recorded audio is allowed when the video contains the whole narration.
    from tools.reel_runtime import require_reel_runtime
    require_reel_runtime(81, 75)


@pytest.mark.parametrize("cover_title", [
    "A second competing model headline with far too many words should fall back to the factual opening.",
    "Stocks fell despite cheaper oil.",
])
@pytest.mark.parametrize("citation_tag", ["", " (Reuters, s0 evidence 4)"])
def test_writer_preserves_approved_narration_and_uses_ranked_free_model(draft, reports, tmp_path, monkeypatch, cover_title, citation_tag):
    monkeypatch.delenv("EVENING_SCRIPT_MODEL", raising=False)
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    metadata = copy.deepcopy(draft)
    metadata["title"] = cover_title
    metadata["caption"] = "The model returned a full Instagram caption. " * 30
    expected_why = "Higher yields can make alternatives to stocks more attractive."
    metadata["why_it_matters"] = expected_why[:-1] + citation_tag + "."
    for i, scene in enumerate(metadata["scenes"]):
        scene["narration"] = "The packaging model must not replace approved speech."
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review["issues"] = []
    with patch("tools.openrouter_client.get_available_free_models", return_value=["capable/writer:free"]), \
         patch("tools.openrouter_client.generate_json", side_effect=[{"narration": narration}, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    assert script["narration"] == narration
    expected_title = (cover_title if len(cover_title.split()) <= 12 else
                      draft["scenes"][0]["narration"].split(". ")[0] + ".")
    assert script["title"] == expected_title
    assert json.loads(generate.call_args.kwargs["user"])["script"]["title"] == expected_title
    from tools.post_contract import news_headline
    assert news_headline(script)["text"] == expected_title
    assert news_headline(script)["evidence"]
    assert script["why_it_matters"] == expected_why
    assert json.loads(generate.call_args.kwargs["user"])["script"]["why_it_matters"] == expected_why
    caption = build_caption(script)
    assert caption.endswith("Which pressure are you watching?\n\nSource: Reuters; AP")
    assert "s0 evidence" not in caption
    assert generate.call_count == 3
    assert all(call.kwargs["model"] == "capable/writer:free" for call in generate.call_args_list)
    assert all(item["quote"] in next(s["text"] for s in reports if s["id"] == item["source_id"])
               for scene in script["scenes"] for item in scene["evidence"])


def test_packaging_citation_cleanup_never_removes_factual_numbers_or_unknown_references(draft, reports):
    from tools.evening_script import clean_packaging_citations
    draft["caption"] = "Reuters reports a 99 percent rise (Reuters, s0 evidence 4)."
    cleaned = clean_packaging_citations(draft, reports)
    assert cleaned["caption"] == "Reuters reports a 99 percent rise."
    assert "s0 evidence 4" in draft["caption"]  # Keep raw model output for diagnostics.
    with pytest.raises(ValueError, match="unsupported number"):
        validate_draft(cleaned, reports, DAY)
    for label in ("(Reuters, s0 evidence 999)", "(AP, s0 evidence 4)",
                  "(Reuters, s9 evidence 4)", "(Reuters, 4 percent)"):
        original = {"why_it_matters": "Reported consequence " + label + "."}
        assert clean_packaging_citations(original, reports) == original


@pytest.mark.parametrize("explicit_narration_issues", [True, False, "hook", "empty"])
@pytest.mark.parametrize("no_op", [False, True])
def test_failed_fact_review_repairs_spoken_claim_before_repackaging(draft, reports, tmp_path, monkeypatch, explicit_narration_issues, no_op):
    monkeypatch.delenv("EVENING_SCRIPT_MODEL", raising=False)
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    first, remainder = narration.split(". ", 1)
    corrected = "Borrowing costs weighed on stocks even as cheaper oil offered relief."
    metadata = copy.deepcopy(draft)
    for i, scene in enumerate(metadata["scenes"]):
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    good = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    good.update(issues=[], narration_issues=[])
    rejected = {**good, "supported": False, "issues": ["Correct the opening claim"],
                "narration_issues": ["Correct the opening claim"]}
    if explicit_narration_issues is not True:
        rejected.pop("narration_issues")
    if explicit_narration_issues == "empty":
        rejected["narration_issues"] = []
    if explicit_narration_issues == "hook":
        rejected["supported"] = True
        rejected["issues"] = ["Improve the opening hook narration"]
    responses = [{"narration": narration}, metadata, rejected,
                 {"replacements": [{"sentence": 1, "text": first + "." if no_op else corrected}]}]
    if no_op:
        responses.append({"narration": corrected + " " + remainder})
    responses.extend([copy.deepcopy(metadata), good])
    with patch("tools.openrouter_client.get_available_free_models", return_value=["capable/writer:free"]), \
         patch("tools.openrouter_client.generate_json", side_effect=responses) as generate:
        script = build_script(reports, DAY, tmp_path)
    assert script["narration"] == corrected + " " + remainder
    assert first not in script["narration"]
    assert generate.call_count == (7 if no_op else 6)
    repackaged = json.loads(generate.call_args_list[5 if no_op else 4].kwargs["user"])
    assert repackaged["approved_scenes"][0]["narration"].startswith(corrected)


def test_editorial_repair_cannot_repeat_rejected_copy(reports):
    narration = "Stocks finished lower as borrowing costs rose. Oil prices provided some relief."
    with patch("tools.openrouter_client.generate_json", return_value={"replacements": [
            {"sentence": 1, "text": "Stocks finished lower as borrowing costs rose."}]}):
        with pytest.raises(ValueError, match="repeated"):
            repair_narration(narration, reports, ["Wrong closing outcome"], "capable/writer:free")


def test_measured_duration_rewrite_cannot_accept_same_short_word_count(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    assert len(narration.split()) == 68
    with patch("tools.openrouter_client.generate_json", return_value={"narration": narration}) as generate:
        with pytest.raises(RuntimeError, match="required range 70–82"):
            build_script(reports, DAY, tmp_path, word_target=76)
    narratives = [json.loads(call.kwargs["user"]) for call in generate.call_args_list
                  if "minimum_words" in json.loads(call.kwargs["user"])]
    assert len(narratives) == 4
    assert all(call["minimum_words"] == 70 for call in narratives)


def test_copy_gate_counts_compounds_and_decimals_as_words(draft, reports):
    phrase = "The 10-year Treasury yield bounced back to 5.28 percent."
    assert len(copy_tokens(phrase)) == 9
    reports[0]["text"] += " " + phrase
    draft["scenes"][0]["narration"] = draft["scenes"][0]["narration"].replace("Investors watched government bonds closely.", phrase)
    validate_draft(draft, reports, DAY)
    copied = "Investors weighed the rising expense of loans against lower oil prices."
    reports[0]["text"] += " " + copied
    draft["scenes"][0]["narration"] = draft["scenes"][0]["narration"].replace(phrase, copied)
    warnings = []
    validate_draft(draft, reports, DAY, warnings=warnings)
    assert warnings and warnings[0]['check'] == 'copied_runs_advisory'


def test_small_overlap_passes_both_packaging_checks_with_recorded_warning(draft, reports):
    from tools.evening_script import draft_errors
    copied = 'The cost of borrowing affected the decision to invest in stocks.'
    assert len(copy_tokens(copied)) == 11
    reports[0]['text'] += ' ' + copied
    draft['scenes'][2]['narration'] = (copied + ' Meanwhile traders watched other signals across the market as companies considered '
        'the effect of cheaper energy on their operations and their next round of decisions.')
    warnings = []
    assert not draft_errors(draft, reports, warnings=warnings)
    validate_draft(draft, reports, DAY, warnings=warnings)
    assert len(warnings) == 3 and all(w['check'] == 'copied_runs_advisory' for w in warnings)


def test_long_overlap_blocks_both_packaging_checks(draft, reports):
    from tools.evening_script import draft_errors
    copied = ('Investors watched borrowing costs while companies considered market conditions and adjusted their spending plans '
              'as government yields changed and energy prices shifted during another difficult trading session for global equity markets.')
    assert len(copy_tokens(copied)) >= 25
    reports[0]['text'] += ' ' + copied
    draft['scenes'][2]['narration'] = copied
    assert any('copied phrasing' in issue for issue in draft_errors(draft, reports))
    with pytest.raises(ValueError, match='copied passages'):
        validate_draft(draft, reports, DAY)


def test_disjoint_overlap_over_forty_percent_blocks_both_packaging_checks(draft, reports):
    from tools.evening_script import draft_errors
    phrases = [
        'Investors weighed rising borrowing costs against cheaper oil prices yesterday.',
        'Oil prices fell during the session while stocks closed lower.',
        'Analysts considered how bond markets affected equity trading across sectors.',
        'Company executives assessed energy costs while reviewing future investment plans.',
    ]
    filler = 'Meanwhile other observers examined the broader effects on company decisions across several distinct financial markets.'
    for index, phrase in enumerate(phrases):
        assert len(copy_tokens(phrase)) == 10
        source = reports[1 if index == 1 else 0]
        source['text'] += ' ' + phrase
        draft['scenes'][index]['narration'] = phrase + ' ' + filler
    assert any('copied phrasing' in issue for issue in draft_errors(draft, reports))
    with pytest.raises(ValueError, match='copied passages'):
        validate_draft(draft, reports, DAY)


def test_writer_rejects_numeric_headline_list_before_tts(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    narration = narration.replace("Investors watched government bonds closely.",
                                  "Stocks gained 0.7%, oil fell 1.5%, yields reached 5.28%, gold rose 2%, and silver rose 3%.")
    with patch("tools.openrouter_client.generate_json", return_value={"narration": narration}) as generate:
        with pytest.raises(RuntimeError, match="numerical facts; maximum 4"):
            build_script(reports, DAY, tmp_path)
    assert generate.call_count == 4


def test_state_namespace_is_separate_from_tech_origins():
    assert EveningLedger._path(DAY) == "/contents/evening-briefing/2026-09-29.json"


@pytest.mark.parametrize("case", ["four_figures", "long_sentence", "word_margin"])
def test_supported_style_variation_reaches_review_without_writer_retry(case, draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    if case == "four_figures":
        narration += " The reported borrowing rates were 1%, 2%, 3% and 4%."
        for source in reports:
            source["text"] += " Reported rates: 1%, 2%, 3%, 4%."
    elif case == "long_sentence":
        # A clear sentence above the former 28-word ceiling should reach review.
        narration += (" Borrowing costs remained a concern for companies planning their next investments "
                      "because investors were still looking for evidence that cheaper energy would provide "
                      "enough relief for their businesses over the next few months.")
    else:
        narration += " Investors followed the market through the closing session." * 9
        assert 135 < len(narration.split()) <= 145
    metadata = copy.deepcopy(draft)
    for scene in metadata["scenes"]:
        scene["evidence"] = [{"source_id": source["id"], "evidence_id": "0"} for source in reports]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review["issues"] = []
    with patch("tools.openrouter_client.generate_json", side_effect=[
            {"narration": narration}, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    assert generate.call_count == 3  # Write, package, review; no style repair call.
    assert script["narration"] == narration
    audit = json.loads((tmp_path / "narration_quality.json").read_text())
    assert len(audit) == 1 and audit[0]["passed"] and audit[0]["warnings"]
    assert not audit[0]["issues"]


@pytest.fixture
def artifact(tmp_path, draft, reports, monkeypatch):
    monkeypatch.setattr("tools.publishing_window.in_window", lambda *a, **k: True)
    monkeypatch.setattr("tools.reel_pacing.ready_at", lambda *a, **k: None)
    monkeypatch.setattr("tools.reel_pacing.confirm", lambda *a, **k: None)
    # Fake-media unit fixture: full shared QA is covered by real renders and test_shared_brand.
    monkeypatch.setattr("tools.prepublish_qa.check_reel", lambda *a, **k: {"passed": True})
    script = validate_draft(draft, reports, DAY)
    script.update(pilot=True, fact_review={k: True for k in ["supported", "natural_spoken", "coherent", "visuals_relevant"]})
    dump(tmp_path / "script.json", script)
    (tmp_path / "evening-briefing.mp4").write_bytes(b"test-video")
    Image.new("RGB", (1080, 1920), "white").save(tmp_path / "reel_cover.jpg")
    Image.new("RGB", (1080, 1920), "white").save(tmp_path / "source_end_card.png")
    Image.new("RGB", (1080, 1920), "black").save(tmp_path / "series_end_card.png")
    (tmp_path / "caption.txt").write_text(build_caption(script))
    from tools.evening_script import VERSION
    from tools.tech_history_branding import BODY_LAYOUT
    quality = {"passed": True, "version": VERSION, "duration": 30, "body_layout": BODY_LAYOUT,
               "scene_visuals": [{"scene": i, "kind": "video", "stock_url": f"https://www.pexels.com/video/{i}",
                   "stock_author": "Camera operator", "stock_license": "Pexels License", "stock_license_url": "https://www.pexels.com/license/"} for i in range(4)],
               "sha256": digest(tmp_path / "evening-briefing.mp4"),
               "script_sha256": digest(tmp_path / "script.json"),
               "cover_sha256": digest(tmp_path / "reel_cover.jpg"),
               "caption_sha256": digest(tmp_path / "caption.txt")}
    quality["source_end_card"] = {"version": __import__("tools.reel_credits", fromlist=["VERSION"]).VERSION, "font_size": 36,
        "card_sha256": digest(tmp_path / "source_end_card.png"),
        "series_card": {"card_sha256": digest(tmp_path / "series_end_card.png"), "series": "After the Close"},
        "duration_seconds": 4, "video_sha256": quality["sha256"],
        "sources": [s["url"] for s in reports], "entries": ["Source and licence credits"]}
    dump(tmp_path / "video_quality.json", quality)
    return tmp_path


def test_receiver_rechecks_final_media_and_exact_pilot_label(artifact):
    with patch("tools.video_briefing.verify_media", return_value={"duration": 30}) as verify:
        result = validate_artifact(artifact, DAY, pilot=True)
        verify.assert_called_once()
        assert "PILOT — 2026-09-29" in result["caption"]
    with pytest.raises(ValueError, match="pilot mismatch"):
        validate_artifact(artifact, DAY, pilot=False)


def test_receiver_cannot_use_another_lane_to_change_the_runtime_limit(artifact):
    path = artifact / "video_quality.json"
    quality = json.loads(path.read_text())
    quality["source_end_card"]["series_card"]["series"] = "Tech Scandals"
    path.write_text(json.dumps(quality))
    with patch("tools.video_briefing.verify_media", return_value={"duration": 30}):
        with pytest.raises(ValueError, match="must match the script lane"):
            validate_artifact(artifact, DAY, pilot=True)


def test_upload_to_clean_receiver_carries_both_cards_for_actual_frame_rechecks(artifact, tmp_path):
    receiver = tmp_path / "receiver"
    receiver.mkdir()
    uploads = MultiDict([(key, Mock(stream=io.BytesIO((artifact / name).read_bytes()))) for key, (name, _) in FILES.items()])
    save_upload(uploads, receiver)
    def recheck(video, ffmpeg, ffprobe, *, end_card):
        # The original five-file upload failed here on Render: these reference
        # images existed on the worker but were absent from its fresh directory.
        assert digest(video.parent / "source_end_card.png") == end_card["card_sha256"]
        assert digest(video.parent / "series_end_card.png") == end_card["series_card"]["card_sha256"]
        return {"duration": 30}
    with patch("tools.video_briefing.verify_media", side_effect=recheck) as verify:
        assert validate_artifact(receiver, DAY, pilot=True)["script"]["date"] == DAY
        verify.assert_called_once()


@pytest.mark.parametrize("filename", ["source_end_card.png", "series_end_card.png"])
def test_uploaded_cards_cannot_be_replaced_without_invalidating_the_review(artifact, filename):
    (artifact / filename).write_bytes(b"replacement")
    with pytest.raises(ValueError, match="card digest mismatch"):
        validate_artifact(artifact, DAY, pilot=True)


@pytest.mark.parametrize("field", ["video", "cover", "caption", "script"])
def test_tampered_artifacts_are_rejected(artifact, field):
    path = artifact / FILES[field][0]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest"):
        validate_artifact(artifact, DAY, pilot=True)


def test_uncertain_publication_never_blindly_repeats(artifact):
    ledger = Mock()
    ledger.read.return_value = ({"date": DAY, "state": "publishing", "marker": "marker"}, "sha")
    with patch("tools.evening_publish.EveningLedger", return_value=ledger), \
         patch("tools.evening_publish.HotLedger", return_value=Mock(read=Mock(return_value=(None, None)))), \
         patch("tools.evening_publish.find_published", return_value=None), \
         patch("tools.instagram_graph.publish_reel") as post:
        with pytest.raises(RuntimeError, match="uncertain"):
            publish(artifact, DAY, "token", pilot=True)
        post.assert_not_called()


def test_upload_fixed_fields_and_size_limits(tmp_path, monkeypatch):
    uploads = MultiDict([(key, Mock(stream=io.BytesIO(b"data"), filename="../../evil")) for key in FILES])
    save_upload(uploads, tmp_path)
    assert set(p.name for p in tmp_path.iterdir()) == {n for n, _ in FILES.values()}
    uploads.add("video", Mock(stream=io.BytesIO(b"data")))
    with pytest.raises(ValueError, match="exactly one"):
        save_upload(uploads, tmp_path)


def test_preview_endpoint_cannot_publish(artifact, tmp_path, monkeypatch):
    import app
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "test-secret")
    monkeypatch.chdir(tmp_path)
    client = app.app.test_client()
    assert client.get("/api/evening-briefing-capabilities").status_code == 404
    assert client.post("/api/evening-briefing-artifact").status_code == 404
    uploads = {key: (io.BytesIO((artifact / name).read_bytes()), "ignored") for key, (name, _) in FILES.items()}
    with patch("tools.video_briefing.verify_media", return_value={"duration": 30}), patch.object(app.threading, "Thread") as thread:
        response = client.post(f"/api/evening-briefing-artifact?date={DAY}&pilot=true", data=uploads,
                              headers={"X-Scheduled-Post-Secret": "test-secret"})
        assert response.status_code == 200
        assert response.json["published"] is False
        thread.assert_not_called()


def test_editor_reviews_normalized_footage_subject_before_rendering(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    narration = " ".join(scene["narration"] for scene in draft["scenes"])
    metadata = copy.deepcopy(draft)
    metadata["cover_query"] = "laptop"
    metadata["scenes"][0]["visual_query"] = "oil refinery plant"
    for i, scene in enumerate(metadata["scenes"]):
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review.update(issues=[], narration_issues=[])
    with patch("tools.openrouter_client.generate_json", side_effect=[{"narration": narration}, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    reviewed = json.loads(generate.call_args.kwargs["user"])["script"]
    assert reviewed["scenes"][0]["visual_query"] == "oil refinery plant"
    assert script["scenes"][0]["visual_query"] == "oil refinery plant"
    assert reviewed["cover_query"] == script["cover_query"] == "oil refinery plant"


@pytest.mark.parametrize("query,subject", [
    ("smartphone screen showing Android Auto interface", "car infotainment screen"),
    ("smartphone screen connected to car infotainment system", "car infotainment screen"),
    ("smartphone screen displaying flight confirmation email", "smartphone email"),
    ("smartphone screen with a calendar application open", "smartphone screen"),
])
def test_descriptive_phone_queries_become_short_obtainable_video_subjects(query, subject):
    plan = query_plan(query)
    assert plan[0][0] == subject
    assert all(2 <= len(search.split()) <= 6 for search, _ in plan)
    assert query_plan(plan[0][0]) == plan


def test_oversized_number_heavy_recap_is_rewritten_before_packaging(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    approved = " ".join(scene["narration"] for scene in draft["scenes"])
    rejected = approved + " Markets briefly recorded 1%, 2%, 3%, 4%, and 5%." + (
        " Investors followed several unrelated developments across the wider market that day." * 11)
    assert len(rejected.split()) > 180
    metadata = copy.deepcopy(draft)
    for i, scene in enumerate(metadata["scenes"]):
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review["issues"] = []
    with patch("tools.openrouter_client.generate_json", side_effect=[
            {"narration": rejected}, {"narration": approved}, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    rewrite = generate.call_args_list[1].kwargs
    assert "Edit the supplied rejected narration" in rewrite["system"]
    feedback = json.loads(rewrite["user"])
    assert feedback["previous_narration"] == rejected
    assert any(f"{len(rejected.split())} words" in issue for issue in feedback["fix_all"])
    assert any("5 numerical facts" in issue for issue in feedback["fix_all"])
    assert feedback["maximum_numerical_facts"] == 4
    assert "Use ZERO" not in feedback["revision_instruction"]
    assert script["narration"] == approved
    audit = json.loads((tmp_path / "narration_quality.json").read_text())
    assert [item["passed"] for item in audit] == [False, True]
    assert audit[0]["numerical_facts"] == 5 and audit[1]["words"] == 68


@pytest.mark.parametrize("actual_model", [None, "groq/openai/gpt-oss-120b"])
def test_persistent_rewrite_failure_switches_auto_selected_free_writer(draft, reports, tmp_path, monkeypatch, actual_model):
    monkeypatch.delenv("EVENING_SCRIPT_MODEL", raising=False)
    approved = " ".join(scene["narration"] for scene in draft["scenes"])
    rejected = approved + " Investors followed several unrelated developments across the wider market that day." * 11
    metadata = copy.deepcopy(draft)
    for i, scene in enumerate(metadata["scenes"]):
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review["issues"] = []
    rejected_response = {"narration": rejected, **({"_review_model": actual_model} if actual_model else {})}
    approved_response = {"narration": approved, **({"_review_model": "groq/qwen/qwen3.8-27b"} if actual_model else {})}
    with patch("tools.openrouter_client.get_available_free_models", return_value=["qwen/writer:free", "other/writer:free"]), \
         patch("tools.openrouter_client.generate_json", side_effect=[
            rejected_response, rejected_response, approved_response, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    assert [call.kwargs["model"] for call in generate.call_args_list[:3]] == [
        "qwen/writer:free", "qwen/writer:free", "other/writer:free"]
    assert script["narration"] == approved and generate.call_count == 5
    quality = json.loads((tmp_path / "narration_quality.json").read_text())
    if actual_model:
        assert actual_model in generate.call_args_list[2].kwargs["exclude_models"]
        assert [item["model"] for item in quality] == [actual_model, actual_model, "groq/qwen/qwen3.8-27b"]
    else:
        assert all(item["model"].endswith(":free") for item in quality)


@pytest.mark.parametrize("response", [{"sentences": [123]}, {"sentences": []}, {"sentences": [" "]},
                                      {"narration": 123}, {}, ["A sentence."]])
def test_pydantic_rejects_malformed_narration(response):
    from pydantic import ValidationError
    from tools.evening_script import NarrationResponse
    with pytest.raises(ValidationError):
        NarrationResponse.model_validate(response)


def test_malformed_narration_is_retried_instead_of_crashing(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    approved = " ".join(scene["narration"] for scene in draft["scenes"])
    metadata = copy.deepcopy(draft)
    for i, scene in enumerate(metadata["scenes"]):
        scene["evidence"] = [{"source_id": "s1" if i == 1 else "s0", "evidence_id": "0"}]
    review = {key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review["issues"] = []
    malformed = {"sentences": [None]}
    with patch("tools.openrouter_client.generate_json", side_effect=[
            malformed, {"narration": approved}, metadata, review]) as generate:
        script = build_script(reports, DAY, tmp_path)
    feedback = json.loads(generate.call_args_list[1].kwargs["user"])
    assert feedback["previous_response"] == malformed
    assert any("schema" in issue for issue in feedback["fix_all"])
    assert script["narration"] == approved and generate.call_count == 4


def test_backup_accepts_large_public_report_and_updated_metadata(reports):
    from tools.evening_sources import read_public
    payload = b'x' * 2_100_000
    response = Mock(is_redirect=False)
    response.iter_content.return_value = [payload]
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    with patch('tools.evening_sources.requests.get', return_value=response):
        assert read_public('https://www.kiplinger.com/investing/stocks/test') == payload
    response.iter_content.return_value = [b'x' * 6_000_001]
    with patch('tools.evening_sources.requests.get', return_value=response):
        with pytest.raises(ValueError, match='download limit'):
            read_public('https://www.kiplinger.com/investing/stocks/test')
    source = {**reports[0], 'original_published_at': '2026-09-28T21:00:00+00:00'}
    with pytest.raises(ValueError, match='updated old report'):
        validate_source(source, DAY, now=datetime.fromisoformat('2026-09-30T01:00:00+00:00'))


def test_writer_focus_keeps_shared_tech_reporting_and_original_sources():
    from tools.evening_script import focus_reports
    reports = [
        {"newsroom": "AP", "text": "Bank earnings rose. Reports say CXMT advanced memory chips. These are reported claims, not verified performance. Oil fell."},
        {"newsroom": "Kiplinger", "text": "Stocks fell. Memory chips face new competition. Investors worry about margins. The dollar rose."}]
    original = copy.deepcopy(reports)
    topic, focused = focus_reports(reports)
    assert topic == "memory chips and competition"
    assert "Bank earnings" not in focused[0]["text"]
    assert "not verified performance" in focused[0]["text"]
    assert reports == original
    topic, same = focus_reports([reports[0], {**reports[1], "newsroom": "AP"}])
    assert topic == "one reported technology development"  # Syndication is not corroboration.


def test_unsupported_narration_number_is_rejected_before_packaging(draft, reports, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "capable/writer:free")
    narration = " ".join(s["narration"] for s in draft["scenes"]).replace("Oil fell", "Oil fell 9%")
    with patch("tools.openrouter_client.generate_json", return_value={"narration": narration}) as generate:
        with pytest.raises(RuntimeError, match="unsupported or rounded"):
            build_script(reports, DAY, tmp_path)
    assert generate.call_count == 4


def test_memory_company_queries_show_products_without_inventing_private_lab_access():
    for query in ["Micron Technology headquarters", "China CXMT chip design lab"]:
        plans = query_plan(query)
        assert len(plans) == 3
        assert plans[0][0] == "computer RAM memory modules"
        assert not any("headquarters" in q or "lab" in q for q, _ in plans)


def test_shared_focus_excludes_adjacent_unrelated_index_tape():
    from tools.evening_script import focus_reports
    reports = [{"newsroom": "AP", "text": "Reports say CXMT could challenge Micron. Micron fell 5.1%."},
               {"newsroom": "Kiplinger", "text": "CXMT memory chip progress weighed on competitors. At the close the Dow fell 0.4% to 51,670."}]
    _, narrowed = focus_reports(reports)
    assert "Micron fell 5.1%" in narrowed[0]["text"]
    assert "51,670" not in narrowed[1]["text"]


def test_wrong_numeric_source_feedback_repairs_evidence_not_immutable_speech(draft, reports):
    from tools.evening_script import draft_errors
    reports[0]["text"] += " Shares fell 5.1% at the close."
    draft["scenes"][1]["narration"] = "Shares fell 5.1% at the close. Investors watched borrowing costs closely."
    errors = draft_errors(draft, reports)
    assert any("Select exact evidence for each value" in e and "'s0'" in e for e in errors)


def test_ai_focus_retains_abbreviated_mechanism_after_market_lead(reports):
    from tools.evening_script import focus_reports
    mechanism = 'Higher borrowing costs can make funding data centers and AI chips more expensive.'
    sources = [{**r, 'text': 'Artificial intelligence stocks fell. Nvidia fell. Semiconductor shares weakened. ' + mechanism}
               for r in reports]
    topic, focused = focus_reports(sources)
    assert topic == 'AI computing and chips'
    assert all(mechanism in r['text'] for r in focused)


def test_typographic_changes_do_not_count_as_factual_repair(reports):
    from tools.evening_script import UnchangedNarrationError
    original = 'AI\u2011focused stocks fell as investors\u2019 worries grew. Oil prices provided relief.'
    with patch('tools.openrouter_client.generate_json', return_value={'replacements': [
            {'sentence': 1, 'text': "AI-focused stocks fell as investors' worries grew."}]}):
        with pytest.raises(UnchangedNarrationError):
            repair_narration(original, reports, ['Unsupported causal claim'], 'test:free')


def test_grounded_writer_can_repair_a_second_copied_passage_with_strict_config(draft, reports, tmp_path, monkeypatch):
    monkeypatch.delenv("EVENING_SCRIPT_MODEL", raising=False)
    for report in reports:
        report["edition"] = "daily_news"
    phrases = ["Agents found a way to communicate using the processor's cache.",
               "OpenAI built an offline world of indexed and cached web pages."]
    reports[0]["text"] += " " + " ".join(phrases)
    passages = [
        "Borrowing costs rose as cheaper oil offered investors some relief across the stock market.",
        "Investors watched bond yields because they affect borrowing costs for companies across the wider economy.",
        "Cheaper oil offered relief, but borrowing costs still worried investors.",
        "The next report could show whether borrowing costs change as investors assess the market.",
    ]
    valid = {"sentences": [{"text": text, "evidence": [{"source_id": f"s{i % 2}", "evidence_id": "0"}]}
                           for i, text in enumerate(passages)]}
    rejected = []
    for phrase in phrases:
        candidate = copy.deepcopy(valid)
        candidate["sentences"][2]["text"] = phrase
        candidate["sentences"][2]["evidence"] = [{"source_id": "s0", "evidence_id": "0"}]
        rejected.append(candidate)
    review = {k: True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")}
    review.update(issues=[], narration_issues=[])
    from tools.tech_video_editor import policy
    strict_policy = {**policy(), 'copied_run_block_tokens': 10}
    with patch('tools.tech_video_editor.policy', return_value=strict_policy), \
         patch("tools.openrouter_client.get_available_free_models", return_value=["qwen/writer:free", "other/writer:free"]), \
         patch("tools.openrouter_client.generate_json", side_effect=[*rejected, valid, draft, review]) as model:
        script = build_script(reports, DAY, tmp_path)
    assert model.call_count == 5
    assert model.call_args_list[2].kwargs["model"] == "other/writer:free"
    assert script["narration"] == " ".join(passages)
    assert all(phrase not in script["narration"] for phrase in phrases)
    quality = json.loads((tmp_path / "narration_quality.json").read_text())
    assert [attempt["passed"] for attempt in quality] == [False, False, True]
    with patch('tools.tech_video_editor.policy', return_value=strict_policy), \
         patch("tools.openrouter_client.get_available_free_models", return_value=["qwen/writer:free"]), \
         patch("tools.openrouter_client.generate_json", return_value=rejected[0]) as still_copied:
        with pytest.raises(RuntimeError, match="copied runs"):
            build_script(reports, DAY, tmp_path / "blocked")
    assert still_copied.call_count == 3


def test_limited_source_overlap_warns_without_rewriting(draft, reports, tmp_path, monkeypatch):
    monkeypatch.delenv("EVENING_SCRIPT_MODEL", raising=False)
    for report in reports:
        report['edition'] = 'daily_news'
    phrase = "Agents found a way to communicate using the processor's cache."
    reports[0]['text'] += ' ' + phrase
    passages = [
        'Borrowing costs rose as cheaper oil offered investors some relief across the stock market.',
        'Investors watched bond yields because they affect borrowing costs for companies across the wider economy.',
        phrase,
        'The next report could show whether borrowing costs change as investors assess the market.',
    ]
    candidate = {'sentences': [{'text': text, 'evidence': [{'source_id': f's{i % 2}', 'evidence_id': '0'}]}
                               for i, text in enumerate(passages)]}
    candidate['sentences'][2]['evidence'] = [{'source_id': 's0', 'evidence_id': '0'}]
    with patch('tools.openrouter_client.get_available_free_models', return_value=['qwen/writer:free']), \
         patch('tools.openrouter_client.generate_json', side_effect=[candidate, RuntimeError('stop after narration')]):
        with pytest.raises(RuntimeError, match='stop after narration'):
            build_script(reports, DAY, tmp_path)
    quality = json.loads((tmp_path / 'narration_quality.json').read_text())
    assert quality[0]['passed']
    assert any('copied runs' in warning for warning in quality[0]['warnings'])
    assert quality[0]['copied_run_diagnostics']['longest_run'] == 10


def test_eleven_word_overlap_passes_writer_and_packaging(draft, reports, tmp_path, monkeypatch):
    monkeypatch.delenv('EVENING_SCRIPT_MODEL', raising=False)
    for source in reports:
        source['edition'] = 'daily_news'
    phrase = 'The cost of borrowing affected the decision to invest in stocks.'
    assert len(copy_tokens(phrase)) == 11
    reports[0]['text'] += ' ' + phrase
    passages = [
        'Borrowing costs rose as cheaper oil offered investors some relief across the stock market.',
        'Investors watched bond yields because they affect borrowing costs for companies across the wider economy.',
        phrase[:-1] + ', while traders watched other signals across the market as companies considered the effect of cheaper energy on their operations and their next round of decisions.',
        'The next report could show whether borrowing costs change as investors assess the market.',
    ]
    candidate = {'sentences': [{'text': text, 'evidence': [{'source_id': 's1' if i == 1 else 's0', 'evidence_id': '0'}]}
                               for i, text in enumerate(passages)]}
    metadata = copy.deepcopy(draft)
    for scene in metadata['scenes']:
        scene['evidence'] = [{'source_id': 's1' if scene['role'] == 'development' else 's0', 'evidence_id': '0'}]
    review = {k: True for k in ('supported', 'natural_spoken', 'coherent', 'visuals_relevant')}
    review.update(issues=[], narration_issues=[])
    with patch('tools.openrouter_client.get_available_free_models', return_value=['qwen/writer:free']), \
         patch('tools.openrouter_client.generate_json', side_effect=[candidate, metadata, review]):
        script = build_script(reports, DAY, tmp_path)
    assert phrase[:-1] in script['narration']
    assert json.loads((tmp_path / 'narration_quality.json').read_text())[0]['passed']
    assert json.loads((tmp_path / 'packaging_warnings.json').read_text())


def test_duplicate_earlier_reel_remains_blocking(draft, reports, tmp_path, monkeypatch):
    monkeypatch.delenv('EVENING_SCRIPT_MODEL', raising=False)
    for source in reports:
        source['edition'] = 'daily_news'
    passages = [scene['narration'].split('. ')[0].rstrip('.') + '.' for scene in draft['scenes']]
    candidate = {'sentences': [{'text': text, 'evidence': [{'source_id': 's1' if i == 1 else 's0', 'evidence_id': '0'}]}
                               for i, text in enumerate(passages)]}
    with patch('tools.openrouter_client.get_available_free_models', return_value=['qwen/writer:free']), \
         patch('tools.openrouter_client.generate_json', return_value=candidate):
        with pytest.raises(RuntimeError, match='repeats the earlier daily reel'):
            build_script(reports, DAY, tmp_path, previous_reel=' '.join(passages))


def _whole_script_copy_diagnostic(draft, reports):
    from tools.evening_script import copied_run_diagnostics
    catalog = {source['id']: source for source in reports}
    spoken, runs, all_source = [], set(), []
    for scene in draft['scenes']:
        tokens = copy_tokens(' '.join(catalog[item['source_id']]['text'] for item in scene['evidence']))
        runs.update(tuple(tokens[i:i + 10]) for i in range(len(tokens) - 9))
        all_source.extend([*tokens, '\0'])
        spoken.extend(copy_tokens(scene['narration']))
    return copied_run_diagnostics(spoken, runs, all_source)


def test_short_scene_copy_uses_whole_script_fraction(draft, reports):
    from tools.evening_script import draft_errors, copied_run_diagnostics
    copied = 'The cost of borrowing affected the decision to invest in stocks.'
    reports[0]['text'] += ' ' + copied
    draft['scenes'][2]['narration'] = copied + ' Traders considered broader effects on the market.'
    local_tokens = copy_tokens(draft['scenes'][2]['narration'])
    source = copy_tokens(reports[0]['text'])
    runs = {tuple(source[i:i + 10]) for i in range(len(source) - 9)}
    assert copied_run_diagnostics(local_tokens, runs, source)['covered_fraction'] >= .35
    assert _whole_script_copy_diagnostic(draft, reports)['covered_fraction'] < .35
    warnings = []
    assert not any('copied phrasing' in error for error in draft_errors(draft, reports, warnings=warnings))
    validate_draft(draft, reports, DAY, warnings=warnings)
    assert any(w['check'] == 'copied_runs_advisory' and w['scene'] is None for w in warnings)


@pytest.mark.parametrize('tail,blocked', [('very carefully during deliberations', False), ('', True)])
def test_whole_script_fraction_straddles_threshold(draft, reports, tail, blocked):
    from tools.evening_script import draft_errors
    a = 'Investors weighed rising borrowing costs against cheaper oil prices yesterday.'
    b = 'Analysts considered how bond markets affected equity trading across sectors.'
    assert len(copy_tokens(a)) == len(copy_tokens(b)) == 10
    reports[0]['text'] += ' ' + a + ' ' + b
    speech = [
        'Markets ended lower after investors reconsidered their plans.',
        'Stocks and bonds traded amid uncertainty.',
        a + ' Meanwhile executives examined their strategies and discussed future investment decisions.',
        b + ' Meanwhile executives examined their strategies and discussed future investment decisions' + (' ' + tail if tail else '') + '.',
    ]
    for scene, narration in zip(draft['scenes'], speech):
        scene['narration'] = narration
    diagnostic = _whole_script_copy_diagnostic(draft, reports)
    assert (diagnostic['covered_fraction'] >= .35) is blocked
    warnings = []
    errors = draft_errors(draft, reports, warnings=warnings)
    assert any('copied phrasing' in error for error in errors) is blocked
    if blocked:
        with pytest.raises(ValueError, match='copied passages'):
            validate_draft(draft, reports, DAY)
    else:
        validate_draft(draft, reports, DAY, warnings=warnings)
        assert any(w['check'] == 'copied_runs_advisory' for w in warnings)


@pytest.mark.parametrize('edition', ['after_close', 'daily_news'])
def test_evening_slot_opener_and_short_source_overlap_are_advisory(draft, reports, edition):
    from tools.evening_script import draft_errors, news_copy_diagnostics

    for source in reports:
        source['edition'] = edition
    # 25-word opener (no special punctuation), plus several loose matches from
    # the reports. The simple whole-script match ratio exceeds the old floor.
    opener = ('Higher interest rates made loans more expensive for companies already watching their costs '
              'and gave investors another reason to wait before making any new decisions.')
    assert len(opener.split()) == 25
    phrases = [
        'Investors weighed rising borrowing costs against cheaper oil prices yesterday.',
        'Oil prices fell during the session while stocks closed lower.',
        'Analysts considered how bond markets affected equity trading across sectors.',
        'Company executives assessed energy costs while reviewing future investment plans.',
    ]
    for i, phrase in enumerate(phrases):
        reports[1 if i == 1 else 0]['text'] += ' Local filings add another perspective. ' + phrase
        draft['scenes'][i]['narration'] = (opener + ' ' if i == 0 else '') + phrase
    spoken = ' '.join(s['narration'] for s in draft['scenes'])
    diagnostics = news_copy_diagnostics(copy_tokens(spoken), reports)
    assert diagnostics['covered_fraction'] > .50
    assert diagnostics['passage_fraction'] == 0
    warnings = []
    assert not draft_errors(draft, reports, slot='news', warnings=warnings)
    assert validate_draft(draft, reports, DAY, slot='news')['narration'] == spoken
    assert {w['check'] for w in warnings} == {'spoken_opening_length_advisory', 'copied_runs_advisory'}
    if edition == 'daily_news':
        assert any('rewrite/split' in error for error in draft_errors(draft, reports, slot='hot'))
        with pytest.raises(ValueError, match='copied passages'):
            validate_draft(draft, reports, DAY, slot='hot')
    draft['scenes'][1]['narration'] += ' The report said 999 units sold.'
    with pytest.raises(ValueError, match='unsupported numbers'):
        validate_draft(draft, reports, DAY, slot='news')
    draft['scenes'][1]['narration'] = phrases[1]
    copied = ('Analysts said more expensive loans lowered the amount that companies could set aside for capital '
              'spending while investors considered how much longer the current conditions might last.')
    assert len(copy_tokens(copied)) >= 25
    reports[0]['text'] += ' ' + copied
    draft['scenes'][2]['narration'] = copied
    assert any('copied phrasing' in error for error in draft_errors(draft, reports, slot='news'))
    with pytest.raises(ValueError, match='copied passages'):
        validate_draft(draft, reports, DAY, slot='news')


def test_evening_slot_still_blocks_disjoint_substantial_passages():
    from tools.evening_script import classify_copied_runs, news_copy_diagnostics
    from tools.tech_video_editor import policy

    first = 'Investors considered how more expensive loans might affect new projects planned by several local companies.'
    second = 'Company leaders responded by delaying expansion plans and saving cash for higher expenses later this year.'
    spoken = f'{first} A smaller budget can also change what gets replaced. {second}'
    diagnostic = news_copy_diagnostics(copy_tokens(spoken), [{'text': first}, {'text': second}])
    assert diagnostic['longest_run'] < policy()['copied_run_block_tokens']
    assert diagnostic['passage_fraction'] >= policy()['copied_run_block_fraction']
    assert classify_copied_runs(diagnostic, policy())[0] == 'issue'
