from unittest.mock import Mock, patch

import pytest

from tools.reel_visuals import representative, reusable_license, commons_videos, ensure_story_photo
from tools.youtube_daily import DailyStory, _instagram_reel_caption


def test_subject_match_rejects_unrelated_and_synthetic_footage():
    assert representative("A container terminal in Cork", ("container", "cargo"))
    assert not representative("People shaking hands in an office", ("container", "cargo"))
    assert not representative("AI-generated container port animation", ("container",))
    assert not representative("Interview with a nude webcam model", ("webcam",))
    assert not representative("OCamgirl.com webcam interviews", ("webcam",))
    assert representative("Logitech USB webcam", ("webcam",))


def test_known_misidentified_landmark_is_excluded_from_licensed_search():
    from tools.reel_visuals import _pexels_photos
    photo = {"id": 6534073, "width": 1600, "height": 1000,
             "alt": "Federal Reserve building", "photographer": "Photographer",
             "src": {"large2x": "https://images.pexels.com/wrong.jpg"}}
    correct = {**photo, "id": 32688415, "alt": "US Federal Reserve seal on currency"}
    response = Mock(json=Mock(return_value={"photos": [photo, correct]}))
    with patch.dict("os.environ", {"PEXELS_API_KEY": "test-only"}), \
         patch("tools.reel_visuals.requests.get", return_value=response):
        assert [p["remote_id"] for p in _pexels_photos("Federal Reserve building")] == ["32688415"]


def test_known_synthetic_ipod_is_excluded_even_when_title_omits_animation():
    from tools.youtube_daily import _search_pexels_videos
    response = Mock(json=Mock(return_value={"videos": [
        {"id": 9558108, "url": "https://www.pexels.com/video/an-ipod-rotating-9558108/"},
        {"id": 3289546, "url": "https://www.pexels.com/video/a-computer-hard-drive-part-spinning-in-operation-3289546/"}]}))
    with patch.dict("os.environ", {"PEXELS_API_KEY": "test-only"}), \
         patch("tools.youtube_daily.requests.get", return_value=response), \
         patch("tools.youtube_daily._pexels_video_file_url", return_value="https://videos.pexels.com/clip.mp4"):
        assert [p["remote_id"] for p in _search_pexels_videos("Apple iPod", 12)] == ["3289546"]


def test_cached_misidentified_photo_cannot_bypass_the_exclusion(tmp_path):
    import hashlib
    import json
    story = DailyStory("evening_briefing", "Federal Reserve building", "", [], "2026-10-02",
                       visual_queries=[("Federal Reserve building", ("federal reserve",))])
    folder = tmp_path / "visuals" / hashlib.sha256(story.topic.encode()).hexdigest()[:16]
    folder.mkdir(parents=True)
    photo = folder / "photo.jpg"
    photo.write_bytes(b"previously downloaded image")
    (folder / "source.json").write_text(json.dumps({"provider": "Pexels", "remote_id": "6534073",
        "query": "Federal Reserve building", "description": "Federal Reserve building",
        "sha256": hashlib.sha256(photo.read_bytes()).hexdigest(), "license_url": "https://www.pexels.com/license/",
        "source_url": "https://www.pexels.com/photo/fed-building-facade-against-stairs-in-city-6534073/"}))
    with patch("tools.image_sources._recent_image_records", return_value=[]), \
         patch("tools.reel_visuals._commons_photos", return_value=[]), \
         patch("tools.reel_visuals._pexels_photos", return_value=[]):
        with pytest.raises(RuntimeError, match="relevant licensed photograph"):
            ensure_story_photo(story, tmp_path)


def test_credit_is_not_treated_as_a_reuse_license():
    assert reusable_license("https://creativecommons.org/licenses/by/4.0/")
    assert not reusable_license("https://example.com/credit-the-author")
    assert not reusable_license("https://creativecommons.org/licenses/by-nc/4.0/")
    assert not reusable_license("https://creativecommons.org/licenses/by-nd/4.0/")


def test_archive_video_requires_license_and_preserves_attribution():
    info = {"descriptionurl": "https://commons.wikimedia.org/wiki/File:Cargo.webm",
            "extmetadata": {"Artist": {"value": "<b>Camera operator</b>"},
                            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                            "LicenseShortName": {"value": "CC BY 4.0"}},
            "derivatives": [{"src": "https://upload.wikimedia.org/cargo.webm", "width": 1280,
                             "height": 720, "type": "video/webm"}]}
    response = Mock(json=Mock(return_value={"query": {"pages": {"1": {"pageid": 1,
        "title": "File:Cargo.webm", "videoinfo": [info]}}}}))
    with patch("tools.reel_visuals.requests.get", return_value=response):
        results = commons_videos("cargo")
        assert results[0]["author"] == "Camera operator"
        assert results[0]["source_url"].endswith("File:Cargo.webm")
        info["extmetadata"]["LicenseUrl"]["value"] = ""
        assert commons_videos("cargo") == []


def test_missing_relevant_photo_blocks_instead_of_using_abstract_art(tmp_path):
    story = DailyStory("ai_lunch", "OpenAI research", "", [], "2026-09-27T16:00:00+00:00")
    with patch("tools.image_sources._recent_image_records", return_value=[]), \
         patch("tools.reel_visuals._commons_photos", return_value=[]), \
         patch("tools.reel_visuals._pexels_photos", return_value=[]):
        with pytest.raises(RuntimeError, match="relevant licensed photograph"):
            ensure_story_photo(story, tmp_path)


def test_legacy_caption_keeps_credits_until_video_has_an_end_card():
    script = {"title": "Cargo and tariffs", "visual_credits": ["Camera operator / Source. https://example.com/clip | CC BY 4.0"]}
    caption = _instagram_reel_caption(script, "2026-09-27")
    assert script["visual_credits"][0] in caption
    script["visual_credits"] = ["x" * 2200]
    with pytest.raises(ValueError, match="attribution"):
        _instagram_reel_caption(script, "2026-09-27")


def test_new_instagram_caption_has_no_bibliography():
    script = {"title": "Cargo and tariffs", "visual_credits": ["x" * 4000],
              "source_end_card": {"version": "source_end_card_v1"}}
    caption = _instagram_reel_caption(script, "2026-09-27")
    assert "Cargo and tariffs" in caption and "#Cronisphere" in caption
    assert "Visual sources" not in caption and "xxxx" not in caption


def test_failed_new_render_cannot_publish_without_credits():
    with pytest.raises(ValueError, match="incomplete"):
        _instagram_reel_caption({"title": "Story", "credits_placement": "end_card"}, "2026-09-28")


def test_long_passage_uses_two_shots_without_looping(tmp_path):
    from tools.youtube_daily import _prepare_story_footage
    story = DailyStory("market_open", "Tariffs and trade", "", [], "2026-09-27T12:00:00+00:00")
    with patch("tools.youtube_daily._download_daily_stock_clip", side_effect=[
        (tmp_path / "one.mp4", {"stock_remote_id": "1"}),
        (tmp_path / "two.mp4", {"stock_remote_id": "2"})]) as fetch, \
         patch("tools.youtube_daily._media_duration", return_value=14), \
         patch("tools.youtube_daily.subprocess.run") as render:
        _, sources = _prepare_story_footage(story, {}, tmp_path, 0, 14, set(), "ffmpeg", "ffprobe")
    assert len(sources) == 2
    assert all(call.args[4] == 7 for call in fetch.call_args_list)
    command = render.call_args.args[0]
    assert "-stream_loop" not in command
    assert "concat=n=2:v=1:a=0" in command[command.index("-filter_complex") + 1]


def test_exact_subject_photo_precedes_broader_footage(tmp_path):
    from tools.reel_visuals import select_scene_visual
    story = DailyStory("tech_history", "The iPod wheel", "", [], "2026-10-15",
                       visual_queries=[("Apple iPod", ("ipod",)), ("headphones", ("headphones",))])
    used = set()
    with patch("tools.youtube_daily._download_daily_stock_clip", side_effect=RuntimeError("no exact footage")) as video, \
         patch("tools.reel_visuals.ensure_story_photo", return_value=(tmp_path / "ipod.jpg", {"source_url": "exact-ipod"})) as photo:
        kind, _, _ = select_scene_visual(story, {}, tmp_path, tmp_path, 0, 12, set(), used)
    assert kind == "photo" and used == {"exact-ipod"}
    assert video.call_count == 1 and photo.call_count == 1
    assert photo.call_args.args[0].visual_queries == [("Apple iPod", ("ipod",))]


def test_scene_visual_missing_every_subject_uses_neutral_frame(tmp_path):
    from tools.reel_visuals import select_scene_visual
    story = DailyStory("tech_history", "iPod", "", [], "2026-10-15", visual_queries=[("iPod", ("ipod",))])
    with patch("tools.youtube_daily._download_daily_stock_clip", side_effect=RuntimeError("none")), \
         patch("tools.reel_visuals.ensure_story_photo", side_effect=RuntimeError("none")):
        kind, path, meta = select_scene_visual(story, {}, tmp_path, tmp_path, 0, 12, set(), set())
    assert kind == "photo" and path.exists() and meta["generated_neutral"]
    assert '"tier": "neutral_text"' in (tmp_path / "visual_fallbacks.jsonl").read_text()
    assert not list(tmp_path.glob("visuals/*/source.json"))


def test_story_overlay_keeps_lower_picture_visible(tmp_path):
    from PIL import Image
    from tools.reel_visuals import render_editorial_overlay
    path = render_editorial_overlay("The machine behind the promise", "TECH SCANDALS / 2018", "Illustrative photo", tmp_path / "overlay.png", story_layout=True)
    with Image.open(path) as frame:
        assert frame.size == (1080, 1920)
        assert frame.getpixel((1000, 1350))[3] < 100
        assert frame.getpixel((1000, 1800))[3] < 255


def test_apollo_broadens_before_neutral(tmp_path):
    from tools.reel_visuals import select_scene_visual
    story = DailyStory("tech_history", "Apollo landing computer", "", [], "2026-10-05",
                       visual_queries=[("Apollo guidance computer", ("apollo",))])
    def photo(focused, *args, **kwargs):
        if focused.visual_queries[0][0] == "moon":
            return tmp_path / "moon.jpg", {"source_url": "licensed-moon"}
        raise RuntimeError("no exact photo")
    with patch("tools.youtube_daily._download_daily_stock_clip", side_effect=RuntimeError("none")), \
         patch("tools.reel_visuals.ensure_story_photo", side_effect=photo):
        kind, path, meta = select_scene_visual(story, {}, tmp_path, tmp_path, 0, 12, set(), set())
    assert path.name == "moon.jpg" and meta["source_url"] == "licensed-moon"
    assert '"tier": "broader"' in (tmp_path / "visual_fallbacks.jsonl").read_text()


def test_cover_outage_never_publishes_a_blank_frame(tmp_path):
    import requests
    from tools.reel_visuals import ensure_cover_visual
    story = DailyStory("tech_history", "Apollo", "", [], "2026-10-05")
    with patch("tools.reel_visuals.ensure_story_photo", side_effect=requests.Timeout("offline")):
        with pytest.raises(RuntimeError, match="refusing a blank"):
            ensure_cover_visual(story, tmp_path)
    assert not (tmp_path / "neutral_cover.png").exists()


@pytest.mark.parametrize("tampered", [False, True])
def test_tech_scene_reuses_credited_episode_photo_instead_of_blank(tmp_path, tampered):
    import hashlib
    from PIL import Image
    from tools.reel_visuals import select_scene_visual
    from tools.reel_credits import visual_credit_lines
    photo = tmp_path / "episode.jpg"
    Image.new("RGB", (1080, 1920), "navy").save(photo)
    meta = {"provider": "Pexels", "author": "Photographer", "license": "Pexels License",
        "license_url": "https://www.pexels.com/license/", "source_url": "https://www.pexels.com/photo/1/",
        "sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}
    if tampered:
        meta["sha256"] = "0" * 64
    story = DailyStory("tech_history", "iPod", "", [], "2026-10-15", visual_queries=[("iPod", ("ipod",))])
    with patch("tools.youtube_daily._download_daily_stock_clip", side_effect=RuntimeError("none")), \
         patch("tools.reel_visuals.ensure_story_photo", side_effect=RuntimeError("none")):
        def select():
            return select_scene_visual(story, {}, tmp_path, tmp_path, 0, 12, set(), set(),
                fallback_photo=(photo, meta), allow_neutral=False)
        if tampered:
            with pytest.raises(ValueError, match="verified image"):
                select()
            return
        kind, path, result = select()
    assert kind == "photo" and path == photo and result == meta
    assert not (tmp_path / "neutral_0.png").exists()
    assert "episode_photo_reuse" in (tmp_path / "visual_fallbacks.jsonl").read_text()
    assert "Pexels: Photographer" in visual_credit_lines(tmp_path)


def test_topic_adjacent_license_search_follows_broader_queries(tmp_path):
    from tools.reel_visuals import select_scene_visual
    story = DailyStory("tech_history", "Apollo", "", [], "2026-10-05", visual_queries=[("Apollo", ("apollo",))])
    queries = []
    def photo(focused, *args, **kwargs):
        query = focused.visual_queries[0][0]
        queries.append(query)
        if query == "NASA spacecraft":
            return tmp_path / "space.jpg", {"source_url": "licensed-space"}
        raise RuntimeError("no photo")
    with patch("tools.reel_visuals.ensure_story_photo", side_effect=photo):
        select_scene_visual(story, {"visual_kind": "photo"}, tmp_path, tmp_path, 0, 12, set(), set())
    assert queries == ["Apollo", "moon", "1960s computer", "NASA spacecraft"]
    assert '"tier": "topic_adjacent"' in (tmp_path / "visual_fallbacks.jsonl").read_text()


def test_video_only_retries_scene_alternatives_without_any_photo_or_broad_fallback(tmp_path):
    from tools.youtube_daily import DailyStory
    from tools.reel_visuals import select_scene_visual
    story = DailyStory('tech_history', 'Emoji', '', [], '', visual_queries=[
        ('emoji phone screen', ('emoji',)), ('emoji text message', ('emoji',))])
    clip = tmp_path / 'emoji.mp4'
    with patch('tools.youtube_daily._download_daily_stock_clip', side_effect=[RuntimeError('missing'), (clip, {})]) as download, \
         patch('tools.reel_visuals.ensure_story_photo') as photo:
        result = select_scene_visual(story, {}, tmp_path, tmp_path, 0, 5, set(), set(),
                                     video_only=True, fallback_photo=(clip, {}))
    assert result[0] == 'video'
    assert [c.args[0].visual_queries[0][0] for c in download.call_args_list] == ['emoji phone screen', 'emoji text message']
    photo.assert_not_called()
    with patch('tools.youtube_daily._download_daily_stock_clip', side_effect=RuntimeError('missing')), \
         patch('tools.reel_visuals.ensure_story_photo') as photo:
        with pytest.raises(RuntimeError, match='no relevant licensed video'):
            select_scene_visual(story, {}, tmp_path, tmp_path, 0, 5, set(), set(), video_only=True)
    photo.assert_not_called()


def test_unavailable_video_queries_record_scene_and_timing_without_credentials(tmp_path):
    from tools.reel_visuals import select_scene_visual
    import json
    story = DailyStory('tech_history', 'Blood samples', '', [], '', visual_queries=[
        ('blood collection tubes', ('blood',)), ('blood sample laboratory', ('blood',))])
    with patch('tools.youtube_daily._download_daily_stock_clip',
               side_effect=RuntimeError('Provider failed at https://example.com?key=private-secret')):
        with pytest.raises(RuntimeError, match='no relevant licensed video'):
            select_scene_visual(story, {}, tmp_path, tmp_path, 2, 8.58, set(), set(), video_only=True)
    payload = (tmp_path / 'visual_fallbacks.jsonl').read_text()
    records = [json.loads(line) for line in payload.splitlines()]
    assert [r['query'] for r in records] == ['blood collection tubes', 'blood sample laboratory']
    assert all(r['scene'] == 2 and r['required_seconds'] == 8.58 and r['status'] == 'unavailable' for r in records)
    assert 'private-secret' not in payload


def test_emoji_scene_queries_cannot_match_a_skyscraper():
    from tools.tech_history import load_catalog
    from tools.reel_visuals import representative
    episode = next(e for e in load_catalog()['episodes'] if e['id'] == 'emoji-pixels')
    for query, anchors in episode['scenes'][0]['visual_queries']:
        assert representative('Hands typing emoji on a phone screen', tuple(anchors))
        assert not representative('Skyscraper office building smartphone technology', tuple(anchors))


@pytest.mark.parametrize('title', ['Animated emoji on a phone', 'A green screen with many different emoticons',
                                   'Okay emoji on a black background', 'GIF of an okay hand emoji'])
def test_emoji_queries_reject_animation_and_compositing_assets(title):
    assert not representative(title, ('emoji','emoticons'))


def test_short_video_scene_keeps_exact_narration_timing(tmp_path):
    from unittest.mock import patch
    from tools.youtube_daily import _render_daily_stock_segment
    with patch("tools.reel_visuals.render_editorial_overlay", return_value=tmp_path / "overlay.png"), patch("tools.youtube_daily.subprocess.run") as run:
        _render_daily_stock_segment(ffmpeg="ffmpeg", clip=tmp_path / "clip.mp4", audio=tmp_path / "voice.wav", subtitles=tmp_path / "captions.ass", destination=tmp_path / "scene.mp4", duration=2.8, label="News", headline="Memory chips", date_label="", story_layout=True)
    command = run.call_args.args[0]
    assert command[command.index("-t") + 1] == "2.800"
