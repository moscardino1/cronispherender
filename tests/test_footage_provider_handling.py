import json
from unittest.mock import Mock

import pytest
import requests

from tools import reel_visuals, tech_video_review as review, youtube_daily
from tools.openrouter_client import ReviewUnavailable
from tools.white_footage import FootageMetadataNoMatch
from tools.youtube_daily import DailyStory


def candidate(provider, ident):
    if provider == 'Wikimedia Commons':
        title = f'Coffee pot brewing {ident}.webm'
        name = title.replace(' ', '_')
        return {'provider': provider, 'remote_id': str(ident), 'title': title, 'author': 'Author',
                'source_url': 'https://commons.wikimedia.org/wiki/File:' + name,
                'video_url': f'https://upload.wikimedia.org/wikipedia/commons/transcoded/a/ab/{name}/720p.webm',
                'license': 'CC0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/'}
    return {'provider': 'pexels', 'remote_id': str(ident), 'title': f'coffee pot brewing {ident}', 'author': 'Author',
            'source_url': f'https://www.pexels.com/video/coffee-pot-brewing-{ident}/',
            'video_url': f'https://videos.pexels.com/video-files/{ident}/{ident}.mp4',
            'license': 'Pexels License', 'license_url': 'https://www.pexels.com/license/'}


@pytest.fixture
def setup_scene(monkeypatch):
    review.PROVIDER_COOLDOWN.clear()
    clock = [1000]
    monkeypatch.setattr(review.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(youtube_daily, '_recent_stock_video_keys', lambda *a: set())
    monkeypatch.setattr(youtube_daily, '_record_stock_video_use', lambda *a: None)
    monkeypatch.setattr(youtube_daily, '_media_duration', lambda *a: 10)
    monkeypatch.setattr(review, "review_frames", Mock(side_effect=AssertionError("Vision calls are forbidden")))
    monkeypatch.setattr(review, "sample_sheet", lambda _, times, path:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))
    story = DailyStory('tech_history', 'Coffee pot', 'A coffee pot was filmed.', [], '2026-11-22',
                       visual_queries=[('coffee brewing', ('coffee',))])
    scene = {'headline': 'Coffee pot', 'visual_queries': story.visual_queries}
    yield story, scene, clock
    review.PROVIDER_COOLDOWN.clear()


def select(tmp_path, setup_scene, index=0):
    story, scene, _ = setup_scene
    return review._select_reviewed_clip_once(story, scene, tmp_path, tmp_path / 'stock', index, 6, set())


def rate_limited(retry_after='120'):
    response = requests.Response()
    response.status_code = 429
    if retry_after is not None:
        response.headers['Retry-After'] = retry_after
    return requests.HTTPError(response=response)


def test_rate_limited_commons_falls_back_and_cools_down_next_scene(tmp_path, monkeypatch, setup_scene):
    commons, pexels = candidate('Wikimedia Commons', 1), candidate('pexels', 2)
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [commons, pexels])
    calls = []
    def download(url, path):
        calls.append(url)
        if 'wikimedia' in url:
            raise rate_limited()
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    assert select(tmp_path, setup_scene)[2]['stock_provider'] == 'pexels'
    assert review.PROVIDER_COOLDOWN['Wikimedia Commons'] == 1120
    assert select(tmp_path, setup_scene, 1)[2]['stock_provider'] == 'pexels'
    assert len([url for url in calls if 'wikimedia' in url]) == 1
    setup_scene[2][0] = 1121
    assert select(tmp_path, setup_scene, 2)[2]['stock_provider'] == 'pexels'
    assert len([url for url in calls if 'wikimedia' in url]) == 2


@pytest.mark.parametrize('header,seconds', [(None, 300), ('invalid', 300), ('5', 60), ('5000', 900), ('120', 120)])
def test_retry_after_defaults_and_clamps(monkeypatch, setup_scene, header, seconds):
    review._cooldown_provider('Wikimedia Commons', rate_limited(header).response)
    assert review.PROVIDER_COOLDOWN['Wikimedia Commons'] == 1000 + seconds


def test_oversize_does_not_spend_candidate_budget(tmp_path, monkeypatch, setup_scene):
    clips = [candidate('pexels', i) for i in range(1, 9)]
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: clips)
    def download(url, path):
        if not url.endswith('/8.mp4'):
            raise RuntimeError('stock video too large: 100 bytes')
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    assert select(tmp_path, setup_scene)[2]['stock_remote_id'] == '8'
    attempts = json.loads((tmp_path / 'visual_review/scene_0/attempts.json').read_text())
    assert sum(a.get('reason') == 'oversize' for a in attempts) == 7


def test_all_oversize_holds_for_metadata_match(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('pexels', 1)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', Mock(side_effect=RuntimeError('stock video exceeded max bytes: 10')))
    with pytest.raises(FootageMetadataNoMatch):
        select(tmp_path, setup_scene)


def test_unrelated_runtime_error_propagates(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('pexels', 1)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', lambda url, path: path.write_bytes(b'video'))
    monkeypatch.setattr(review, 'sample_sheet', Mock(side_effect=RuntimeError('unrelated')))
    with pytest.raises(RuntimeError, match='unrelated'):
        select(tmp_path, setup_scene)


def test_remaining_limited_candidate_raises_unavailable(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('Wikimedia Commons', 1), candidate('Wikimedia Commons', 2)])
    monkeypatch.setattr(youtube_daily, '_download_stock_video', Mock(side_effect=rate_limited()))
    with pytest.raises(ReviewUnavailable, match='rate limited'):
        select(tmp_path, setup_scene)


def test_limited_provider_and_unusable_other_media_leave_stock_retry(tmp_path, monkeypatch, setup_scene):
    monkeypatch.setattr(youtube_daily, '_search_stock_video_candidates', lambda *a, **k: [candidate('Wikimedia Commons', 1), candidate('pexels', 2)] if a[0] == 'coffee brewing' else [])
    def download(url, path):
        if 'wikimedia' in url:
            raise rate_limited()
        path.write_bytes(b'video')
    monkeypatch.setattr(youtube_daily, '_download_stock_video', download)
    monkeypatch.setattr(review, 'sample_sheet', Mock(side_effect=review.VisualPlanRejected('still image')))
    with pytest.raises(ReviewUnavailable, match='rate limited'):
        select(tmp_path, setup_scene)


def test_user_agent_default_and_config(monkeypatch):
    monkeypatch.delenv('FOOTAGE_CONTACT_URL', raising=False)
    assert 'https://github.com/moscardino1/cronispherender' in reel_visuals.footage_user_agent()
    monkeypatch.setenv('FOOTAGE_CONTACT_URL', 'https://example.org/contact')
    assert 'https://example.org/contact' in reel_visuals.footage_user_agent()


def test_desktop_selection_rejects_ambiguous_and_aviation_without_vision(tmp_path, monkeypatch, setup_scene):
    from tools.white_footage import require_evidence
    from tools.tech_video_query_plan import provenance

    story, scene, _ = setup_scene
    story.visual_queries = [("laptop screen", ("laptop", "computer")),
                            ("desktop workstation", ("desktop", "workstation"))]
    scene.update(start=0, end=6, visual_queries=story.visual_queries, metadata_subject="desktop_workflow",
                 visual_contract={"must_show": "A real desktop computer showing software use."})

    def pexels(label, ident):
        return {**candidate("pexels", ident), "title": f"{label} {ident}",
                "source_url": f"https://www.pexels.com/video/{label.replace(' ', '-')}-{ident}/",
                "video_url": f"https://videos.pexels.com/video-files/{ident}/{ident}.mp4",
                "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
                "context": "Illustrative footage"}

    ambiguous = pexels("a table near a window", 11)
    plane = pexels("a computer screen in a skydiving plane using software", 12)
    cleared = pexels("a laptop on a table", 13)
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates",
                        lambda query, **opts: [ambiguous, plane] if query == "laptop screen" else [cleared])
    vision = Mock(side_effect=ReviewUnavailable("all free vision models returned HTTP 429"))
    monkeypatch.setattr(review, "review_frames", vision)
    downloads = []
    def download(url, path):
        downloads.append(url)
        path.write_bytes(b"stock")
    monkeypatch.setattr(youtube_daily, "_download_stock_video", download)
    monkeypatch.setattr(review, "sample_sheet", lambda _, times, path:
                        (b"", [{"at_seconds": t, "frame_sha256": "a" * 64} for t in times]))

    _, _, meta = select(tmp_path, setup_scene)
    vision.assert_not_called()
    assert downloads == [cleared["video_url"]]
    assert meta["stock_remote_id"] == "13"
    assert require_evidence(scene, meta, 0)["matched_terms"] == ["laptop"]
    assert "verdict" not in meta["visual_review"]
    attempts = json.loads((tmp_path / "visual_review/scene_0/attempts.json").read_text())
    assert [item["reason"] for item in attempts] == ["missing_required_subject", "conflicting_metadata", "pass"]
    assert "skydiving" in attempts[1]["rejected_terms"]
    with pytest.raises(ValueError, match="Invalid .*?footage|Invalid White desktop"):
        require_evidence(scene, {**meta, "stock_description": "Parachute footage"}, 0)
    broken = {**meta, "visual_review": {**meta["visual_review"], "media_sha256": "b" * 64}}
    assert broken["query_provenance"] != provenance(scene, 0, meta["stock_query"], broken["visual_review"])
    with pytest.raises(ValueError, match="Invalid .*?footage|Invalid White desktop"):
        require_evidence(scene, broken, 0)

    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *a, **k: [plane])
    with pytest.raises(FootageMetadataNoMatch):
        select(tmp_path, setup_scene, index=1)
    vision.assert_not_called()
    assert plane["video_url"] not in downloads

    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *a, **k: [ambiguous])
    with pytest.raises(FootageMetadataNoMatch):
        select(tmp_path, setup_scene, index=2)
    vision.assert_not_called()


def test_bare_product_name_or_conflicting_metadata_cannot_clear_clip():
    from tools.white_footage import metadata_decision

    clip = candidate("pexels", 22)
    fruit = {**clip, "title": "apple fruit in hand 22",
             "source_url": "https://www.pexels.com/video/apple-fruit-in-hand-22/"}
    _, reason = metadata_decision({"visual_queries": [("Apple", ("apple",))]}, fruit)
    assert reason == "missing_required_subject"
    proof, reason = metadata_decision({"visual_queries": [("coffee brewing", ("coffee",))]},
                                      {**clip, "description": "Coffee is not visible in the footage"})
    assert reason == "conflicting_metadata" and proof["rejected_terms"] == ["coffee"]


@pytest.mark.parametrize("query,narration,first,anchor", [
    ("Google launched Titanium", "Google launched a dedicated cybersecurity frontier model.",
     "hacker computer code", "hacker"),
    ("security tasks including vulnerability discovery", "The software supports vulnerability discovery.",
     "hacker computer code", "keyboard"),
    ("Fairwind Beacon tier", "Access is limited to approved infrastructure operators and red-team providers.",
     "hacker computer code", "security"),
    ("Google benchmark scores", "The company compared its results with those of another Gemini model.",
     "computer software code", "server"),
    ("chip benchmark performance", "The prototype contains a new semiconductor processor.",
     "semiconductor chip", "circuit"),
])
def test_concrete_stock_queries_use_scene_local_concept(query, narration, first, anchor):
    from tools.evening_render import footage_scene_plan
    from tools.white_footage import concrete_subject_plan

    script = {"title": "A technology release", "date": "2026-12-16", "narration": narration}
    _, scene = footage_scene_plan(script, {"narration": narration, "visual_query": query}, 0)
    searches = concrete_subject_plan(scene)
    assert searches[0][0] == first
    assert query not in {text for text, _ in searches}
    assert all(anchor in terms for _, terms in searches)


def test_abstract_plan_without_a_grounded_category_stops_before_stock_search(tmp_path, monkeypatch, capsys):
    from tools.footage_probe import probe_all

    title = "availability tiers and benchmark scores"
    story = DailyStory("tech_history", title, "The result changes the evaluation.", [], "2026-12-16",
                       visual_queries=[(title, ("availability", "tiers", "scores"))])
    scene = {"narration": story.caption, "visual_queries": story.visual_queries, "start": 0, "end": 6}
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", search := Mock())
    with pytest.raises(review.VisualPlanRejected, match="no concrete stock subject"):
        probe_all([story], [scene], tmp_path)
    search.assert_not_called()
    assert '"required_subjects": []' in capsys.readouterr().out


@pytest.mark.parametrize("outcome", ["pass", "metadata_miss", "outage"])
@pytest.mark.parametrize("preflight", [False, True])
def test_search_errors_only_override_zero_returned_candidates(
        tmp_path, monkeypatch, setup_scene, capsys, outcome, preflight):
    from tools.footage_probe import probe_all

    story, scene, _ = setup_scene
    scene.update(start=0, end=6)
    coffee = candidate("pexels", 2)
    returned = {"pass": [coffee], "metadata_miss": [{**coffee, "description": "Coffee is absent"}], "outage": []}

    def search(query, limit, *, errors):
        errors.append("HTTPError")
        return returned[outcome] if query == "coffee brewing" else []

    monkeypatch.setenv("VIDEO_PROVIDERS", "commons")
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", search)
    monkeypatch.setattr(youtube_daily, "_download_stock_video",
                        download := Mock(side_effect=lambda url, path: path.write_bytes(b"moving")))
    if preflight:
        probe_all([story], [scene], tmp_path)
    if outcome == "pass":
        assert select(tmp_path, setup_scene)[2]["stock_remote_id"] == "2"
        download.assert_called_once()
    elif outcome == "metadata_miss":
        with pytest.raises(FootageMetadataNoMatch):
            select(tmp_path, setup_scene)
        download.assert_not_called()
    else:
        with pytest.raises(ReviewUnavailable, match="Footage search temporarily unavailable"):
            select(tmp_path, setup_scene)
        download.assert_not_called()
    logs = capsys.readouterr().out
    assert "FOOTAGE_SEARCH_ERROR" in logs and "HTTPError" in logs
    if outcome != "outage":
        assert '"required_subjects": ["coffee"]' in logs


def test_failed_query_does_not_override_candidates_from_another_query(tmp_path, monkeypatch, setup_scene, capsys):
    from tools.footage_probe import probe_all

    story, scene, _ = setup_scene
    scene.update(start=0, end=6)
    coffee = {**candidate("pexels", 3), "description": "Coffee is absent"}
    monkeypatch.setenv("VIDEO_PROVIDERS", "commons")

    def search(query, limit, *, errors):
        if query == "coffee brewing":
            raise requests.HTTPError("stock provider offline")
        return [coffee]

    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", search)
    probe_all([story], [scene], tmp_path)
    with pytest.raises(FootageMetadataNoMatch):
        select(tmp_path, setup_scene)
    assert "FOOTAGE_SEARCH_ERROR" in capsys.readouterr().out


def test_legacy_approved_metadata_keeps_its_original_query_binding():
    from tools.tech_video_editor import policy_digest
    from tools.tech_video_query_plan import provenance, validate_provenance
    from tools.white_footage import LEGACY_METADATA_METHOD, metadata_decision, require_evidence

    scene = {"visual_queries": [("coffee brewing", ("coffee",))], "start": 0, "end": 6}
    clip = candidate("pexels", 3)
    proof, reason = metadata_decision(scene, clip, legacy=True)
    assert reason == "pass" and proof["method"] == LEGACY_METADATA_METHOD and "required_subjects" not in proof
    source = {"stage": "source", "scene": 0, "scene_sha256": review.digest(scene),
              "policy_sha256": policy_digest(), "media_sha256": "a" * 64,
              "frames": [{"at_seconds": round(6 * fraction, 3), "frame_sha256": "b" * 64}
                         for fraction in (.12, .5, .88)], "metadata_evidence": proof}
    record = {**clip, "visual_review": source, "stock_query": "coffee brewing"}
    record["query_provenance"] = provenance(scene, 0, record["stock_query"], source)
    assert require_evidence(scene, record, 0)["matched_terms"] == ["coffee"]
    assert validate_provenance(record, scene, 0)


@pytest.mark.parametrize("name,industry,expected", [
    ("jabil raised", "", {"factory", "manufacturing", "assembly", "warehouse", "electronics", "robotics"}),
    ("acmeworks fell", "electronics manufacturing", {"factory", "manufacturing", "assembly", "warehouse", "electronics", "robotics"}),
    ("acmeworks launched", "", {"computer", "laptop", "server", "data"}),
    ("nvidia surged", "", {"chip", "circuit", "computer", "semiconductor"}),
    ("xiaomi launched", "", {"phone", "smartphone", "store"}),
])
def test_company_and_action_rewrite_to_stock_category_nouns(name, industry, expected):
    from tools.white_footage import concrete_subject_plan, metadata_decision

    scene = {"visual_query": name, "visual_queries": [(name, tuple(name.split()))], "stock_industry": industry}
    plan = concrete_subject_plan(scene)
    assert all(set(terms) == expected for _, terms in plan)
    assert all(name not in query for query, _ in plan)
    if "factory" in expected:
        clip = {**candidate("pexels", 31), "title": "workers in electronics factory 31",
                "source_url": "https://www.pexels.com/video/workers-in-electronics-factory-31/"}
        proof, reason = metadata_decision(scene, clip)
        assert reason == "pass" and proof["matched_terms"] == ["electronics", "factory"]
        assert set(proof["required_subjects"]) == expected


def test_action_is_removed_from_a_concrete_stock_search():
    from tools.white_footage import concrete_subject_plan

    assert concrete_subject_plan({"visual_queries": [("dollar surged", ("dollar", "surged"))]}) == [
        ("dollar", ("dollar",))]


@pytest.mark.parametrize("title,description,reason", [
    ("warehouse shelves", "", "missing_manufacturing_context"),
    ("warehouse shelves", "Electronics assembly", "missing_manufacturing_context"),
    ("electronics assembly", "", "pass"),
    ("warehouse with robotics assembly", "", "pass"),
])
def test_manufacturing_category_needs_context_in_cleared_title(title, description, reason):
    from tools.white_footage import CATEGORY_METADATA_METHOD, metadata_decision

    scene = {"visual_queries": [("jabil raised", ("jabil", "raised"))]}
    stock = {**candidate("pexels", 31), "title": f"{title} 31", "description": description,
             "source_url": f"https://www.pexels.com/video/{title.replace(' ', '-')}-31/"}

    proof, decision = metadata_decision(scene, stock)
    assert decision == reason
    assert bool(proof["context_cues"]) == (reason == "pass")
    old_proof, old_decision = metadata_decision(scene, stock, method=CATEGORY_METADATA_METHOD)
    assert old_decision == "pass" and "context_cues" not in old_proof


@pytest.mark.parametrize("title,expected", [
    ("hacker working on computer code", "pass"),
    ("laptop sitting on a desk", "missing_security_context"),
    ("ordinary office interior", "missing_required_subject"),
])
def test_white_titanium_stock_requires_security_context(title, expected):
    from tools.white_footage import WHITE_METADATA_METHOD, metadata_decision

    scene = {"visual_queries": [("security tasks including vulnerability discovery", ("vulnerability",))]}
    stock = {**candidate("pexels", 31), "title": f"{title} 31",
             "source_url": f"https://www.pexels.com/video/{title.replace(' ', '-')}-31/"}
    assert metadata_decision(scene, stock, method=WHITE_METADATA_METHOD)[1] == expected


def test_short_video_opening_cue_is_required_in_cleared_metadata_and_provenance(tmp_path, monkeypatch, setup_scene):
    from tools.evening_render import footage_scene_plan
    from tools.tech_video_query_plan import provenance
    from tools.white_footage import WHITE_METADATA_METHOD, metadata_decision, require_evidence
    from tools.white_opening_preflight import prepare_white_opening, valid_white_opening

    speech = "The app plays short videos in an infinite scroll."
    script = {"date": "2026-12-17", "title": "Regulator fines a platform", "narration": speech,
              "sources": [{"id": "1", "text": speech}], "scenes": [{"visual_query": "Regulator fines platform",
              "narration": speech, "evidence": [{"source_id": "1", "quote": speech}]}]}
    assert not valid_white_opening(script)
    repaired = prepare_white_opening(script, tmp_path, slot="tech_files")
    assert repaired["scenes"][0]["evidence"] == script["scenes"][0]["evidence"]
    assert prepare_white_opening(script, tmp_path, slot="tech_files") == repaired
    story, scene = footage_scene_plan(repaired, {**repaired["scenes"][0], "start": 0, "end": 6}, 0,
                                     metadata_method=WHITE_METADATA_METHOD)

    def clip(title, ident, **fields):
        return {**candidate("pexels", ident), "title": f"{title} {ident}", "context": "Illustrative footage",
                "source_url": f"https://www.pexels.com/video/{title.replace(' ', '-')}-{ident}/", **fields}

    bad = [clip("person using phone", 1, description="Short video feed"), clip("laptop video feed", 2),
           clip("city at night", 3), clip("still photo of smartphone short videos", 4),
           clip("tiktok app smartphone short video feed", 5), clip("smartphone short video feed", 6, license=""),
           clip("smartphone short video feed", 8, context="Actual event footage")]
    good = clip("smartphone scrolling short videos", 7)
    assert metadata_decision(scene, clip("scrolling through social media on smartphone", 10))[1] == "pass"
    assert metadata_decision(scene, clip("person checking smartphone", 11))[1] == "missing_short_video_context"
    assert all(metadata_decision(scene, item)[1] != "pass" for item in bad)
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", Mock(return_value=[*bad, good]))
    download = Mock(side_effect=lambda url, path: path.write_bytes(b"reviewed fixture"))
    monkeypatch.setattr(youtube_daily, "_download_stock_video", download)
    _, _, meta = select(tmp_path, (story, scene, setup_scene[2]))
    assert download.call_args.args[0] == good["video_url"]
    assert require_evidence(scene, meta, 0)["context_cues"] == ["short videos"]
    assert meta["query_provenance"] == provenance(scene, 0, meta["stock_query"], meta["visual_review"])
    with pytest.raises(ValueError, match="missing_short_video_context"):
        require_evidence(scene, {**meta, "stock_url": bad[0]["source_url"].replace("-1/", "-7/"),
                                 "stock_title": "person using phone 7"}, 0)


def test_unmapped_white_company_does_not_inherit_generic_tech():
    from tools.white_footage import WHITE_METADATA_METHOD, concrete_subject_plan, require_concrete_subject_plan

    scene = {"visual_queries": [("acmeworks launched", ("acmeworks", "launched"))],
             "metadata_method": WHITE_METADATA_METHOD}
    assert concrete_subject_plan(scene)  # Earlier proof versions retain their original planning rules.
    with pytest.raises(FootageMetadataNoMatch, match="no_filmable_subject"):
        require_concrete_subject_plan(scene, 1)


def test_stock_search_records_each_provider_without_exposing_response(monkeypatch):
    import requests
    from tools.footage_probe import StockSearchErrors

    monkeypatch.setenv("VIDEO_PROVIDERS", "commons,pexels,pixabay")
    monkeypatch.setenv("PEXELS_API_KEY", "fixture")
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    response = requests.Response()
    response.status_code = 503
    monkeypatch.setattr(reel_visuals, "commons_videos", Mock(side_effect=requests.HTTPError(response=response)))
    monkeypatch.setattr(youtube_daily, "_search_pexels_videos", Mock(return_value=[]))
    reports = StockSearchErrors()
    assert youtube_daily._search_stock_video_candidates("electronics assembly", 12, errors=reports) == []
    assert reports.coverage == [{"provider": "commons", "status": "errored", "error": "HTTPError", "http_status": 503},
                                {"provider": "pexels", "status": "empty"}, {"provider": "pixabay", "status": "skipped"}]


@pytest.mark.parametrize("outcome", ["empty", "rejected", "incomplete", "valid"])
def test_white_stock_distinguishes_primary_coverage_from_optional_errors(tmp_path, monkeypatch, setup_scene, outcome):
    from tools.footage_probe import probe_all
    from tools.white_footage import WHITE_METADATA_METHOD

    story, scene, _ = setup_scene
    scene.update(start=0, end=6, metadata_method=WHITE_METADATA_METHOD)
    coffee = candidate("pexels", 2)

    def search(query, limit, *, errors):
        primary = query == "coffee brewing"
        if outcome != "empty":
            errors.append("HTTPError")
            errors.coverage.append({"provider": "commons", "status": "errored", "http_status": 503})
        if primary and outcome == "incomplete":
            return []
        errors.coverage.append({"provider": "pexels", "status": "completed" if primary and outcome != "empty" else "empty"})
        if not primary or outcome == "empty":
            return []
        return [coffee if outcome == "valid" else {**coffee, "description": "Coffee is absent"}]

    monkeypatch.setenv("VIDEO_PROVIDERS", "commons")
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", search)
    monkeypatch.setattr(youtube_daily, "_download_stock_video", lambda url, path: path.write_bytes(b"moving"))
    probe_all([story], [scene], tmp_path)
    if outcome == "valid":
        assert select(tmp_path, setup_scene)[2]["stock_remote_id"] == "2"
    elif outcome == "incomplete":
        with pytest.raises(ReviewUnavailable, match="incomplete for the primary"):
            select(tmp_path, setup_scene)
    else:
        with pytest.raises(FootageMetadataNoMatch):
            select(tmp_path, setup_scene)
