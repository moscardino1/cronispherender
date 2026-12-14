import io
import json
from datetime import datetime, timedelta
from pathlib import Path
import shutil
import subprocess

import pytest

from tools import hot_white_canary as hot
from tools.evening_script import VERSION
from tools.publishing_window import TZ

NOW = datetime(2026, 12, 10, 11, 30, tzinfo=TZ)
DAY = NOW.date().isoformat()
LINES = [
    "Northstar unveils a pocket weather station.",
    "A display shows readings without opening a phone app.",
    "Its humidity sensor measures changes inside a room.",
    "The device stores readings locally when the connection drops.",
]
COVER = "Northstar launches its pocket weather station."
QUOTES = [
    "The new Northstar weather station is small enough to carry in one hand.",
    "Users can see the latest measurement on an integrated screen rather than using an app.",
    "Indoor moisture is tracked by a dedicated humidity sensor built into its casing.",
    "An internal buffer saves measurements during network outages.",
]


def saved_inputs(folder, *, spoken=False, short_headline=True, scene_seconds=1.7, progress=False):
    from tools.evening_render import dump
    from tools.reel_speech import save

    folder.mkdir(parents=True)
    lines = list(LINES)
    if progress:
        lines[2] += " The display shows indoor humidity. It tracks indoor moisture. Readings appear on the device."
    remainder = " The manufacturer described the portable sensor technology to reporters at an industry event."
    reports = [
        {"id": f"s{i}", "edition": "daily_news", "newsroom": outlet, "publisher": outlet, "author": "Synthetic",
         "url": f"https://{domain}/{i}/northstar-weather-station",
         "title": title, "published_at": f"{DAY}T09:12:00-05:00",
         "text": " ".join(QUOTES) + remainder * 12}
        for i, (outlet, domain, title) in enumerate([
            ("The Verge", "www.theverge.com", COVER.rstrip(".")),
            ("Ars Technica", "arstechnica.com", "Northstar weather station gets a local display"),
        ])
    ]
    scenes = [{"role": role, "narration": line, "headline": headline, "visual_query": "portable weather station",
               "evidence": [{"source_id": f"s{i % 2}", "quote": QUOTES[i]}]}
              for i, (role, line, headline) in enumerate(zip(
                  ("hook", "development", "explanation", "takeaway"), lines,
                  ("Northstar weather station", "A visible display", "Indoor humidity sensor", "Local storage buffer")))]
    script = {"date": DAY, "slot": "hot", "edition": "daily_news", "version": VERSION, "pilot": False,
              "title": LINES[0], "cover_query": "portable weather station", "narration": " ".join(lines),
              "caption": "Network interruptions need not erase the record.",
              "question": "Which room would you check first?", "sources": reports, "scenes": scenes,
              "fact_review": dict.fromkeys(("supported", "natural_spoken", "coherent", "visuals_relevant"), True)}
    if short_headline:
        from tools.post_contract import news_headline

        script.update(title=COVER, cover_headline_version="reviewed_short_v1")
        script["hot_headline_review_sha256"] = hot.headline_review_binding(script, news_headline(script))
    dump(folder / "script.json", script)
    dump(folder / "hot-history.json", {"hot": [], "news": []})
    audio = folder / "narration.wav"
    offsets = [i * scene_seconds for i in range(5)]
    if spoken:
        from tools.youtube_daily import _media_duration

        offsets = [0]
        for i, line in enumerate(lines):
            aiff, wav = folder / f"speech-{i}.aiff", folder / f"speech-{i}.wav"
            subprocess.run(["say", "-v", "Samantha", "-o", str(aiff), line], check=True)
            transcode("-i", str(aiff), "-ar", "24000", "-ac", "1", str(wav))
            offsets.append(offsets[-1] + _media_duration(wav, "ffprobe"))
        (folder / "concat.txt").write_text("".join(f"file 'speech-{i}.wav'\n" for i in range(4)))
        transcode("-f", "concat", "-safe", "1", "-i", str(folder / "concat.txt"), str(audio))
    else:
        transcode("-f", "lavfi", "-i", f"sine=frequency=510:d={offsets[-1]}", "-c:a", "pcm_s16le", str(audio))
    words = []
    for line, start, end in zip(lines, offsets, offsets[1:]):
        step = (end - start - .12) / len(line.split())
        words.extend({"text": word, "start": start + .04 + i*step, "end": start + .04 + (i+.85)*step}
                     for i, word in enumerate(line.split()))
    # Mechanical fixture audio is not Andrew. Only the cache interface is tested.
    save(folder, script["narration"], "edge/en-US-AndrewNeural/+0%/+0Hz/tail0.2", audio, words)
    dump(folder / "hot-input.json", hot.input_fingerprint(folder))
    return script


def transcode(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True)


def cleared_fixture(folder, script):
    """Use a generated moving pattern only as mocked, local QA media."""
    clip = folder / "files-asset-0"
    transcode("-f", "lavfi", "-i", "testsrc2=size=384x216:rate=30:duration=3",
              "-c:v", "libx264", "-threads", "1", "-f", "mp4", str(clip))
    source = script["sources"][0]
    asset = {"file": clip.name, "kind": "cleared_subject_footage", "sha256": hot.digest(clip),
             "subject": "weather station", "identity_quote": QUOTES[0], "source_id": source["id"],
             "story_title": script["title"], "license": "cc0", "credit": "Synthetic QA motion",
             "rights_reviewed": True, "identity_reviewed": True, "literal_subject": True,
             "visible_credit_required": False, "source_url": "https://example.org/movie",
             "identity_url": source["url"], "rights_url": "https://example.org/license"}
    hot.dump(folder / "cleared_visuals.json", {"0": asset})
    return asset


def test_non_synthetic_hot_rejects_graphic_only_opening(tmp_path, monkeypatch):
    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
        monkeypatch.delenv(key, raising=False)
    saved = tmp_path / "saved"
    saved_inputs(saved)
    with pytest.raises(ValueError, match="cleared moving footage"):
        hot.prepare(saved, tmp_path / "out", NOW)


@pytest.fixture(scope="module")
def candidate(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    root = tmp_path_factory.mktemp("hot-white")
    with pytest.MonkeyPatch.context() as env:
        for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
            env.delenv(key, raising=False)
        saved_inputs(root / "saved", progress=True)
        artifact = hot.prepare(root / "saved", root / "candidate", NOW, synthetic=True)
    return root / "candidate", artifact


def test_illustrated_hot_exports_library_painting_and_credit(tmp_path, monkeypatch):
    from tools.news_card_plan import reviewed_cards
    from tools.news_card_visuals import library_backdrop

    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
        monkeypatch.delenv(key, raising=False)
    saved, out = tmp_path / "saved", tmp_path / "out"
    script = saved_inputs(saved, scene_seconds=5.25, progress=True)
    proposal = {"source_id": "s0", "premise": QUOTES[0],
                "text": 'Sensor: "I fit in one hand."\nScreen: "Same here."\nDesk: "Was I invited?"'}
    reviewed_cards(script, proposal, {"meme_supported": True, "meme_issues": []})
    assert script["cards"][1]["kind"] == "meme"
    hot.dump(saved / "script.json", script)
    hot.dump(saved / "hot-input.json", hot.input_fingerprint(saved))
    result = hot.prepare(saved, out, NOW, synthetic=True)
    backdrop = library_backdrop(result["script"])
    assert backdrop["credit"] in result["caption"]
    assert result["qa"]["artwork_credits"] == [backdrop["credit"]]
    painting = json.loads((out / "card_plan.json").read_text())[1]
    assert 4 <= painting["end"] - painting["parody_start"] <= 6
    assert result["qa"]["spoken_captions"]["frames_checked"] > 0
    assert result["script"]["white_meme"]["shown"] is True


def test_offline_hot_export_keeps_story_and_receipts(candidate):
    folder, artifact = candidate
    assert artifact["script"]["slot"] == "hot" and artifact["script"]["edition"] == "daily_news"
    assert artifact["manifest"]["synthetic"]
    assert artifact["qa"]["passed"] and not artifact["qa"]["publication_authorized"]
    assert len(artifact["qa"]["moving_cards"]) == 4
    assert "card_3_simplified_reveals" in artifact["qa"]["warnings"]
    assert (folder / "series_end_card.png").exists()
    end = artifact["quality"]["source_end_card"]
    assert end["white_follow"]["series"] == "Daily Brief"
    assert end["duration_seconds"] == 2.5 and "outro" not in end
    assert (folder / "source_end_card.png").read_bytes() == (folder / "series_end_card.png").read_bytes()
    opening = artifact["script"]["cards"][0]
    assert opening["text"] == LINES[0] and opening["sentence_indexes"] == [0]
    assert artifact["script"]["headline_claim"]["text"] == COVER
    rendered = json.loads((folder / "card_plan.json").read_text())[0]
    assert rendered["text"] == LINES[0] and rendered["display_text"] == COVER
    with pytest.raises(ValueError, match="exact current Toronto date"):
        hot.validate(folder, DAY, now=NOW + timedelta(days=1))


@pytest.mark.parametrize("field", ["caption.txt", "card_plan.json", "card_assets.json", "speech_timing.json"])
def test_hot_transport_binds_all_sidecars(candidate, tmp_path, field):
    folder, _ = candidate
    stage = tmp_path / "tampered"
    shutil.copytree(folder, stage)
    with (stage / field).open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="digest mismatch"):
        hot.validate(stage, DAY, now=NOW)


def test_hot_caption_revalidated_even_if_transport_hash_updated(candidate, tmp_path):
    folder, artifact = candidate
    stage = tmp_path / "tampered"
    shutil.copytree(folder, stage)
    (stage / "caption.txt").write_text("This is an unrelated caption.")
    record = hot.manifest_for(stage, artifact["script"], [], synthetic=True)
    (stage / "hot-candidate.json").write_text(json.dumps(record))
    with pytest.raises(ValueError, match="canonical English caption"):
        hot.validate(stage, DAY, now=NOW)


def test_only_automatic_same_day_independently_reviewed_inputs(candidate):
    _, artifact = candidate
    script = artifact["script"]
    for edits in ({"slot": "news"}, {"edition": "tech_files"}, {"replay": True}, {"forced": True},
                  {"single_source": True}, {"card_preview_only": True}, {"date": "2026-12-09"}):
        with pytest.raises(ValueError):
            hot.checked_script({**script, **edits}, DAY, NOW)
    with pytest.raises(ValueError, match="automatic, multi-source"):
        hot.checked_script({**script, "sources": [{**script["sources"][0], "single_source": True}]}, DAY, NOW)
    duplicate = {"state": "rejected", "title": script["sources"][1]["title"], "editorial_sources": []}
    with pytest.raises(ValueError, match="already published, queued or rejected"):
        hot.require_unique(script, {"hot": [], "news": [duplicate]})
    with pytest.raises(ValueError, match="Uncertain"):
        hot.require_unique(script, {"hot": [{"state": "publishing"}], "news": []})


def test_exact_server_pin_and_immutable_queue_resume(candidate):
    folder, artifact = candidate
    expected = {"format": hot.FORMAT, "date": DAY, "slot": "hot",
                "script_sha256": artifact["quality"]["script_sha256"],
                "video_sha256": artifact["quality"]["sha256"], "manifest_sha256": hot.digest(folder / "hot-candidate.json")}
    with pytest.raises(ValueError, match="Exact dated server approval"):
        hot.approved(folder, artifact, DAY, NOW, config=expected)
    # Exercise approval comparison with a simulated non-synthetic manifest.
    simulated = {**artifact, "manifest": {**artifact["manifest"], "synthetic": False}}
    queue = {"id": f"{DAY}-hot", "date": DAY, "slot": "hot", "state": "queued", "not_before": NOW.isoformat(),
             "script": artifact["script"], "hot_approval": expected}
    hot.approved(folder, simulated, DAY, NOW, config=expected, queued=queue)
    for changed in ({**queue, "state": "expired"}, {**queue, "hot_approval": {}},
                    {**queue, "script": {**queue["script"], "title": "Changed title"}}):
        with pytest.raises(ValueError, match="expired or differs"):
            hot.approved(folder, simulated, DAY, NOW, config=expected, queued=changed)
    with pytest.raises(ValueError, match="lacks the Hot white delivery"):
        hot.require_capability({"hot_white_format": hot.FORMAT, "hot_white_delivery": False})


def forbidden(*args, **kwargs):
    pytest.fail("No-delivery path crossed into network, state or publisher")


def rehash(stage, key, filename):
    from tools.evening_render import dump

    quality = json.loads((stage / "video_quality.json").read_text())
    quality[key] = hot.digest(stage / filename)
    dump(stage / "video_quality.json", quality)
    script = json.loads((stage / "script.json").read_text())
    dump(stage / "hot-candidate.json", hot.manifest_for(stage, script, [], synthetic=True))


def test_flask_receiver_accepts_only_explicit_format_and_returns_before_delivery(candidate, tmp_path, monkeypatch):
    import app
    import requests
    from PIL import Image, ImageDraw
    from tools.evening_render import dump
    from tools.news_card_render import HEADLINE_BOX, _header
    from tools.post_contract import news_headline
    import tools.tech_history_state as history
    import tools.delivery_queue as queue
    import tools.evening_publish as publish
    import tools.instagram_graph as graph

    folder, _ = candidate
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app, "_scheduled_authorized", lambda _: True)
    monkeypatch.setattr(hot, "current_time", lambda: NOW)
    for module, function in [(app, "_update_job_status"), (app.threading.Thread, "start"),
                             (requests.sessions.Session, "request"), (history.HistoryLedger, "__init__"),
                             (queue.DeliveryQueue, "__init__"),
                             (queue, "defer"), (queue.DeliveryQueue, "write"), (graph, "publish_reel"),
                             (publish, "reconcile"), (publish, "publish")]:
        monkeypatch.setattr(module, function, forbidden)
    client = app.app.test_client()

    def send(suffix="", legacy=False, swap=None, publish_requested=False, stage=folder):
        fields = (publish.FILES if legacy else hot.files()).copy()
        query = f"?slot=hot&edition=daily_news&date={DAY}&publish={'true' if publish_requested else 'false'}"
        if not legacy:
            query += f"&format={hot.FORMAT}"
        files = {key: (io.BytesIO((stage / name).read_bytes() if name != swap else b"{}"), name)
                 for key, (name, _) in fields.items()}
        return client.post("/api/evening-briefing-artifact" + query + suffix,
                           data=files, content_type="multipart/form-data",
                           headers={"X-Content-History-Token": "fake"})

    monkeypatch.delenv("HOT_WHITE_CANARY", raising=False)
    assert send().status_code == 400
    assert "hot_white_format" not in client.get("/api/evening-briefing-capabilities?slot=hot").json
    monkeypatch.setenv("HOT_WHITE_CANARY", "1")
    response = send()
    assert response.status_code == 200 and response.json["published"] is False
    assert not list((tmp_path / "output/evening_briefing" / DAY).iterdir())
    assert send(publish_requested=True).status_code == 400
    assert send("&replay=true").status_code == 400
    assert send("&single_source=true").status_code == 400
    assert send(swap="script.json").status_code == 400
    assert send(legacy=True).status_code == 400
    assert client.get("/api/evening-briefing-capabilities?slot=news").json.get("hot_white_format") is None

    for mutation, message in (
        ("metadata", "Card display metadata differs"),
        ("duplicate", "same sentence appears twice"),
        ("claim", "metadata differs from its recomputed claim"),
        ("unsupported", "lacks direct support"),
        ("unreviewed", "differs from the reviewed script"),
        ("indexes", "Card sentence indexes must cover narration"),
        ("binding", "Card text must match its bound narration"),
        ("cover", "Rendered Hot headline differs"),
        ("graphic", "Hot cover does not match the encoded opening frame"),
    ):
        stage = tmp_path / mutation
        shutil.copytree(folder, stage)
        if mutation in ("metadata", "duplicate"):
            plan = json.loads((stage / "card_plan.json").read_text())
            if mutation == "metadata":
                plan[0]["display_text"] = LINES[0]
            else:
                plan[0]["visual"]["facts"][0]["value"] = COVER
            dump(stage / "card_plan.json", plan)
            rehash(stage, "plan_sha256", "card_plan.json")
        elif mutation in ("claim", "unsupported", "unreviewed", "indexes", "binding"):
            script = json.loads((stage / "script.json").read_text())
            if mutation == "unsupported":
                script["title"] = "Northstar recalls its pocket weather station."
                script["headline_claim"] = news_headline(script)
                script["hot_headline_review_sha256"] = hot.headline_review_binding(script, script["headline_claim"])
            elif mutation == "claim":
                script["headline_claim"]["text"] = LINES[0]
            elif mutation == "unreviewed":
                script.pop("hot_headline_review_sha256")
            elif mutation == "indexes":
                script["cards"][0]["sentence_indexes"] = [1]
            else:
                script["cards"][0]["text"] = COVER
            dump(stage / "script.json", script)
            rehash(stage, "script_sha256", "script.json")
        else:
            with Image.open(stage / "reel_cover.jpg") as source:
                cover = source.convert("RGB")
            if mutation == "cover":
                wrong_title = _header({"kind": "headline", "text": LINES[0]}, "", "HOT NEWS", illustrated=True)
                cover.paste(wrong_title.crop(HEADLINE_BOX), HEADLINE_BOX[:2])
            else:
                ImageDraw.Draw(cover).rectangle((80, 600, 150, 670), fill="black")
            cover.save(stage / "reel_cover.jpg", quality=96)
            rehash(stage, "cover_sha256", "reel_cover.jpg")
        response = send(stage=stage)
        assert response.status_code == 400 and message in response.json["error"]
        assert not list((tmp_path / "output/evening_briefing" / DAY).iterdir())

    # A wrong encoded opening and matching wrong cover are still rejected.
    from tools import news_card_render

    def wrong_opening(card, *args, **kwargs):
        return _header({**card, "text": LINES[0]} if card["kind"] == "headline" else card, *args, **kwargs)

    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(news_card_render, "_header", wrong_opening)
    stage = tmp_path / "wrong-video"
    # Disable only the local pixel comparison while creating the malformed
    # files. The receiver uses the real renderer and verifier below.
    with pytest.MonkeyPatch.context() as render:
        render.setattr(news_card_render, "verify_hot_opening_headline", lambda *args, **kwargs: None)
        hot.prepare(folder.parent / "saved", stage, NOW, synthetic=True)
    monkeypatch.setattr(news_card_render, "_header", _header)
    response = send(stage=stage)
    assert response.status_code == 400 and "Rendered Hot headline differs" in response.json["error"]
    assert not list((tmp_path / "output/evening_briefing" / DAY).iterdir())


def test_runner_off_uses_established_path_and_on_skips_before_state(monkeypatch, candidate):
    from tools import run_evening_briefing_job as job

    monkeypatch.setenv("REEL_SLOT", "hot")
    monkeypatch.setenv("REEL_EDITION", "daily_news")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    for key in ("CRONISPHERE_PUBLIC_URL", "NEWS_SOURCE_URLS", "DELIVERY_QUEUE_ID", "EDITORIAL_DATE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("HOT_WHITE_CANARY", raising=False)
    monkeypatch.setattr(job, "datetime", type("Clock", (), {"now": staticmethod(lambda _: NOW)}))
    monkeypatch.setattr(job, "upload_artifact", forbidden)
    monkeypatch.setattr(job, "wait_for_deployment", forbidden)
    monkeypatch.setattr(job, "build_script", forbidden)
    with pytest.raises(KeyError, match="CRONISPHERE_PUBLIC_URL"):
        job.main()  # The ordinary path still reaches the original credentials boundary.
    monkeypatch.setenv("HOT_WHITE_CANARY", "1")
    monkeypatch.setenv("HOT_WHITE_CANDIDATE_DIR", str(candidate[0]))
    monkeypatch.setattr(hot, "current_time", lambda: NOW)
    with pytest.raises(KeyError, match="CRONISPHERE_PUBLIC_URL"):
        job.main()  # A disabled canary falls through to ordinary Hot.


def test_opted_in_writer_narrows_before_model_call(candidate, tmp_path, monkeypatch):
    from tools import openrouter_client

    _, artifact = candidate
    scripts = artifact["script"]
    competing = {**scripts["sources"][0], "id": "other",
                 "title": "Google unveils its latest cloud chips",
                 "url": "https://www.theverge.com/google-cloud-chip"}
    sources = [*scripts["sources"], competing]
    with pytest.raises(ValueError, match="writing is disabled"):
        hot.write_candidate(sources, {"hot": [], "news": []}, DAY, tmp_path, now=NOW)
    monkeypatch.setenv("HOT_WHITE_CANARY", "1")
    monkeypatch.setenv("EVENING_SCRIPT_MODEL", "synthetic/model:free")
    monkeypatch.setattr(openrouter_client, "get_available_free_models", forbidden)
    calls = []

    def writer(**kwargs):
        payload = json.loads(kwargs["user"])
        calls.append(payload)
        return {"sentences": []}

    monkeypatch.setattr(openrouter_client, "generate_json", writer)
    from tools.evening_script import EditorialRejected
    with pytest.raises(EditorialRejected):
        hot.write_candidate(sources, {"hot": [], "news": []}, DAY, tmp_path, now=NOW)
    assert len(calls) == 1
    assert [source["id"] for source in calls[0]["reports"]] == ["s0", "s1"]
    assert set(calls[0]["source_evidence"][i]["source_id"] for i in (0, 1)) == {"s0", "s1"}
