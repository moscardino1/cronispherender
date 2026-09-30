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

from tools.evening_sources import validate_source, collect_reports, article_body
from tools.evening_script import short_title, validate_draft, build_script
from tools.evening_publish import publication_guard, EveningLedger, FILES, save_upload, validate_artifact, publish, reconcile
from tools.evening_render import build_caption, dump, digest

DAY = "2026-09-29"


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
        "Oil fell, but stocks still struggled as borrowing grew more expensive. Investors watched government bonds closely because their rising yields offered a competing home for money. That pressure mattered today.",
        "Cheaper oil offered some relief after a difficult stretch for businesses. But that relief did not remove the pressure from bonds, leaving the stock market facing two different forces at once.",
        "When new bonds offer higher returns, investors can become less willing to pay steep prices for shares. That comparison helps explain why a better day for oil was not enough.",
        "The important distinction is between some relief and a lasting improvement. Today's close does not settle that question. Watch whether the pressure from borrowing costs eases before treating this as a turning point."]
    return {"title": "Why stocks fell anyway", "caption": "Oil offered relief while borrowing costs weighed on shares.",
            "question": "Which pressure are you watching?", "cover_query": "Federal Reserve building",
            "scenes": [{"role": role, "headline": "Borrowing costs matter", "narration": speech,
                        "visual_query": "Federal Reserve building", "evidence": [{"source_id": "s1" if i == 1 else "s0",
                        "quote": "Oil prices fell during the session" if i == 1 else "Bond yields weighed on stocks"}]}
                       for i, (role, speech) in enumerate(zip(["hook", "development", "explanation", "takeaway"], passages))]}


def test_titles_are_written_not_truncated():
    assert short_title("Why stocks fell anyway") == "Why stocks fell anyway"
    for title in ["Stocks fell because…", "Stocks fell because...", "What happened in all the global markets today", "Stocks fell with"]:
        with pytest.raises(ValueError):
            short_title(title)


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
    assert 110 <= len(script["narration"].split()) <= 140
    assert script["title"] == "Why stocks fell anyway"
    reports[1]["newsroom"] = "Reuters"
    with pytest.raises(ValueError, match="independent"):
        validate_draft(draft, reports, DAY)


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


def test_state_namespace_is_separate_from_tech_origins():
    assert EveningLedger._path(DAY) == "/contents/evening-briefing/2026-09-29.json"


@pytest.fixture
def artifact(tmp_path, draft, reports):
    script = validate_draft(draft, reports, DAY)
    script.update(pilot=True, fact_review={k: True for k in ["supported", "natural_spoken", "coherent", "visuals_relevant"]})
    dump(tmp_path / "script.json", script)
    (tmp_path / "evening-briefing.mp4").write_bytes(b"test-video")
    Image.new("RGB", (1080, 1920), "white").save(tmp_path / "reel_cover.jpg")
    (tmp_path / "caption.txt").write_text(build_caption(script))
    quality = {"passed": True, "version": "after_close_v1", "duration": 55,
               "sha256": digest(tmp_path / "evening-briefing.mp4"),
               "script_sha256": digest(tmp_path / "script.json"),
               "cover_sha256": digest(tmp_path / "reel_cover.jpg"),
               "caption_sha256": digest(tmp_path / "caption.txt")}
    quality["source_end_card"] = {"version": "source_end_card_v1", "font_size": 36,
        "duration_seconds": 4, "video_sha256": quality["sha256"],
        "sources": [s["url"] for s in reports], "entries": ["Source and licence credits"]}
    dump(tmp_path / "video_quality.json", quality)
    return tmp_path


def test_receiver_rechecks_final_media_and_exact_pilot_label(artifact):
    with patch("tools.video_briefing.verify_media", return_value={"duration": 55}) as verify:
        result = validate_artifact(artifact, DAY, pilot=True)
        verify.assert_called_once()
        assert "PILOT — 2026-09-29" in result["caption"]
    with pytest.raises(ValueError, match="pilot mismatch"):
        validate_artifact(artifact, DAY, pilot=False)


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
    with patch("tools.video_briefing.verify_media", return_value={"duration": 55}), patch.object(app.threading, "Thread") as thread:
        response = client.post(f"/api/evening-briefing-artifact?date={DAY}&pilot=true", data=uploads,
                              headers={"X-Scheduled-Post-Secret": "test-secret"})
        assert response.status_code == 200
        assert response.json["published"] is False
        thread.assert_not_called()
