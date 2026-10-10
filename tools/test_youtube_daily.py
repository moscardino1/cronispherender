import os
import pytest
from pathlib import Path
from unittest.mock import patch

from tools.instagram_graph import _public_media_url
from tools.youtube_daily import (
    DailyStory,
    _daily_video_segment_max_seconds,
    _download_daily_stock_clip,
    _fit_daily_video_narration,
    _instagram_cover_url,
    _parse_datetime,
    _pexels_video_file_url,
    _render_daily_brand_frame,
    _stock_video_queries,
    _search_stock_video_candidates,
    _video_subtitle,
    _write_daily_video_subtitles,
    _build_legacy_daily_script as build_daily_script,
)


def test_daily_script_is_a_short_continuous_explainer() -> None:
    stories = [
        DailyStory(
            slot="market_open",
            topic="Finance, story of the day: Nvidia changes the market - Reuters",
            caption="Compute demand changes margins and power across the supply chain.",
            slides=[],
            published_at="2026-06-23T08:00:00+00:00",
        ),
        DailyStory(
            slot="ai_lunch",
            topic="Artificial intelligence, story of the day: OpenAI prepares a new phase - The Verge",
            caption="Value moves from the model to distribution.",
            slides=[],
            published_at="2026-06-23T11:00:00+00:00",
        ),
    ]
    script = build_daily_script(stories, "2026-06-23")

    assert len(script["segments"]) == 2
    assert all(segment["kind"] == "story" for segment in script["segments"])
    assert "Nvidia" in script["segments"][0]["headline"]
    assert "OpenAI" in script["segments"][1]["headline"]
    assert "#Shorts" in script["description"]
    assert "Notizia 1" not in script["segments"][0]["narration"]
    assert "…" not in script["segments"][0]["narration"]
    assert script["segments"][0]["label"] == "MARKETS"
    assert len(script["segments"][0]["subtitle"]) <= 93
    assert script["video_mode"] == "stock"
    assert script["segments"][0]["format"] == "stock_daily"
    assert sum(segment["max_seconds"] for segment in script["segments"]) == 60
    assert script["segments"][0]["video_queries"]
    narrations = " ".join(segment["narration"] for segment in script["segments"])
    assert "Cronisphere" not in narrations
    assert "segnal" not in narrations.lower()
    assert "indizio" not in narrations.lower()
    assert "rumore" not in narrations.lower()
    assert "recap" not in narrations.lower()
    assert "we start" not in narrations.lower()
    assert "next," not in narrations.lower()
    assert "14/09/2026" not in script["title"]


def test_daily_briefing_groups_all_six_editorial_slots() -> None:
    slots = ["market_open", "ai_lunch", "tech_signal", "power_close", "night_dossier", "daily_editorial"]
    stories = [
        DailyStory(
            slot=slot,
            topic=f"{slot} concrete development",
            caption=f"{slot} adds a concrete implication for investors and operators.",
            slides=[],
            published_at="2026-06-23T20:00:00+00:00",
        )
        for slot in slots
    ]

    script = build_daily_script(stories, "2026-06-23")
    chapters = script["segments"]

    assert [chapter["label"] for chapter in chapters] == [
        "MARKETS",
        "AI",
        "BIG PICTURE",
    ]
    assert [chapter["story_index"] for chapter in chapters] == [0, 1, 5]
    assert all(chapter["max_seconds"] == 20 for chapter in chapters)
    assert sum(chapter["max_seconds"] for chapter in chapters) == 60


def test_video_subtitle_is_short_single_sentence() -> None:
    subtitle = _video_subtitle(
        "Compute demand changes margins and power across the supply chain. "
        "This second sentence should not reach the frame. #AI #Markets"
    )
    assert subtitle == "Compute demand changes margins and power across the supply chain."
    assert "#" not in subtitle


def test_instagram_carousel_uses_first_image_child() -> None:
    item = {
        "media_url": "https://example.com/fallback.jpg",
        "children": {
            "data": [
                {"media_type": "VIDEO", "media_url": "https://example.com/video.mp4"},
                {"media_type": "IMAGE", "media_url": "https://example.com/cover.jpg"},
            ]
        },
    }
    assert _instagram_cover_url(item) == "https://example.com/cover.jpg"


def test_instagram_video_uses_thumbnail_not_media_url() -> None:
    item = {
        "media_type": "VIDEO",
        "media_url": "https://example.com/reel.mp4",
        "thumbnail_url": "https://example.com/reel-cover.jpg",
    }
    assert _instagram_cover_url(item) == "https://example.com/reel-cover.jpg"


def test_instagram_video_without_thumbnail_is_skipped() -> None:
    item = {"media_type": "VIDEO", "media_url": "https://example.com/reel.mp4"}
    assert _instagram_cover_url(item) == ""


def test_meta_timestamp_without_colon_is_supported() -> None:
    parsed = _parse_datetime("2026-06-23T13:30:35+0000")
    assert parsed is not None
    assert parsed.isoformat() == "2026-06-23T13:30:35+00:00"


def test_youtube_video_public_media_url_keeps_youtube_prefix() -> None:
    os.environ["PUBLIC_URL"] = "https://example.com"
    os.environ["PUBLIC_MEDIA_SECRET"] = "secret"
    path = Path("output/youtube/2026-06-24/cronisphere-daily.mp4").resolve()

    url = _public_media_url(str(path), "output/youtube/2026-06-24")

    assert "/media/youtube/2026-06-24/cronisphere-daily.mp4" in url


def test_stock_video_queries_follow_story_topic() -> None:
    story = DailyStory(
        slot="night_dossier",
        topic="Artificial intelligence, story of the day: EU in talks with OpenAI after rogue AI agent hacks - Reuters",
        caption="Agent security becomes bargaining power for OpenAI and Anthropic.",
        slides=[],
        published_at="2026-06-24T19:00:00+00:00",
    )

    queries = _stock_video_queries(story, "Sicurezza AI sotto pressione", "Agent security becomes market trust")

    assert "artificial intelligence data center" in queries
    assert "cybersecurity operations center" in queries
    assert len(queries) <= 8


def test_finance_query_does_not_trigger_ai_footage() -> None:
    story = DailyStory("market_open", "Financial markets test bank margins", "", [], "2026-09-27T12:00:00+00:00")
    queries = _stock_video_queries(story, "Banks test margins", "Funding costs rise")
    assert "financial markets trading floor" in queries
    assert "artificial intelligence data center" not in queries


def test_daily_video_subtitles_are_ass_chunks(tmp_path) -> None:
    path = tmp_path / "subs.ass"
    spoken = "OpenAI changes the relationship between security, capital, and enterprise trust."
    words = [{"text": word, "start": 0.3 + i * 0.4, "end": 0.6 + i * 0.4}
             for i, word in enumerate(spoken.split())]
    _write_daily_video_subtitles(
        path,
        spoken,
        6.0,
        words=words,
    )
    text = path.read_text(encoding="utf-8")

    assert "[V4+ Styles]" in text
    assert "Dialogue: 0,0:00:00.30" in text
    assert "OpenAI changes the relationship" in text


def test_daily_video_narration_is_capped_per_segment() -> None:
    text = "Chip demand is rising. " + " ".join(f"word{i}" for i in range(90)) + "."
    fitted = _fit_daily_video_narration(text, 8.0, 1.25)

    assert fitted == "Chip demand is rising."


def test_narration_rejects_empty_and_truncated_scripts() -> None:
    for text in ("", "The next change will…", "The next change will.", "Wil.."):
        with pytest.raises(ValueError):
            _fit_daily_video_narration(text, 30, 1)


def test_spoken_copy_does_not_use_visual_character_limits() -> None:
    from tools.youtube_daily import _daily_briefing_point
    story = DailyStory("ai_lunch", "Chip demand is rising",
        "Infrastructure investment is changing the economics of computing across the entire global semiconductor supply chain.\nWill margins improve?",
        [], "2026-09-16T16:00:00+00:00")
    point = _daily_briefing_point(story)
    assert not point.startswith("Chip demand is rising")
    assert point.endswith("global semiconductor supply chain.")
    assert "Will" not in point
    assert "…" not in point


def test_measured_audio_overflow_removes_whole_sentence(monkeypatch, tmp_path) -> None:
    from tools import youtube_daily as daily
    spoken = []
    async def speech(text, path):
        spoken.append(text)
        path.write_bytes(b"audio")
        return [{"text": word, "start": i * .2, "end": (i + 1) * .2} for i, word in enumerate(text.split())]
    monkeypatch.setattr("tools.video_briefing.synthesize", speech)
    durations = iter([12.0, 4.0])
    monkeypatch.setattr(daily, "_media_duration", lambda *args: next(durations))
    text, duration, words = daily._prepare_daily_narration(
        "Demand is rising. Supply remains constrained.", 10, 1,
        tmp_path / "audio.mp3", tmp_path / "fast.mp3", "ffmpeg", "ffprobe")
    assert spoken == ["Demand is rising. Supply remains constrained.", "Demand is rising."]
    assert text == "Demand is rising."
    assert duration == 4.35


def test_single_sentence_audio_overflow_blocks_render(monkeypatch, tmp_path) -> None:
    from tools import youtube_daily as daily
    async def speech(text, path):
        path.write_bytes(b"audio")
        return [{"text": word, "start": i * .2, "end": (i + 1) * .2} for i, word in enumerate(text.split())]
    monkeypatch.setattr("tools.video_briefing.synthesize", speech)
    monkeypatch.setattr(daily, "_media_duration", lambda *args: 12)
    with pytest.raises(RuntimeError, match="refusing to cut off"):
        daily._prepare_daily_narration("Demand is rising.", 10, 1,
            tmp_path / "audio.mp3", tmp_path / "fast.mp3", "ffmpeg", "ffprobe")


def test_speech_failure_cannot_reuse_old_audio_or_publish_silence(monkeypatch, tmp_path) -> None:
    import sys
    from types import SimpleNamespace
    from tools import youtube_daily as daily
    def fail(*args, **kwargs):
        raise RuntimeError("TTS unavailable")
    monkeypatch.setenv("YOUTUBE_USE_MACOS_SAY", "0")
    monkeypatch.setattr(daily.shutil, "which", lambda name: name)
    monkeypatch.setattr(daily, "_log_youtube", lambda *args: None)
    monkeypatch.setitem(sys.modules, "edge_tts", SimpleNamespace(Communicate=fail))
    destination = tmp_path / "audio.mp3"
    destination.write_bytes(b"stale speech")
    with pytest.raises(RuntimeError, match="refusing to publish silent"):
        daily._create_narration("Demand is rising.", destination)
    assert not destination.exists()


def test_recovery_does_not_recycle_reel_captions(monkeypatch, tmp_path) -> None:
    from datetime import date
    from zoneinfo import ZoneInfo
    from tools import youtube_daily as daily
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "test")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "test")
    monkeypatch.setattr(daily, "OUTPUT_ROOT", tmp_path)
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"data": [{"media_type": "VIDEO", "timestamp": "2026-09-16T16:00:00+0000",
                "caption": "The thread of the day in under a minute", "thumbnail_url": "https://example.com/reel.jpg"}]}
    monkeypatch.setattr(daily.requests, "get", lambda *args, **kwargs: Response())
    assert daily._collect_instagram_stories(date(2026, 9, 16), ZoneInfo("America/New_York")) == []


def test_story_segments_default_to_fifteen_seconds() -> None:
    previous_story = os.environ.get("YOUTUBE_DAILY_MAX_SECONDS_PER_STORY")
    previous_intro = os.environ.get("YOUTUBE_DAILY_MAX_SECONDS_INTRO_OUTRO")
    os.environ.pop("YOUTUBE_DAILY_MAX_SECONDS_PER_STORY", None)
    os.environ.pop("YOUTUBE_DAILY_MAX_SECONDS_INTRO_OUTRO", None)
    try:
        assert _daily_video_segment_max_seconds({"kind": "story"}) == 15.0
        assert _daily_video_segment_max_seconds({"kind": "intro"}) == 6.0
    finally:
        if previous_story is not None:
            os.environ["YOUTUBE_DAILY_MAX_SECONDS_PER_STORY"] = previous_story
        if previous_intro is not None:
            os.environ["YOUTUBE_DAILY_MAX_SECONDS_INTRO_OUTRO"] = previous_intro


def test_daily_brand_frame_uses_cronisphere_logo_layout(tmp_path) -> None:
    destination = tmp_path / "brand.jpg"
    story = DailyStory(
        slot="tech_signal",
        topic="Artificial intelligence, story of the day: OpenAI changes compute - Reuters",
        caption="Compute becomes the bottleneck of the AI market.",
        slides=[],
        published_at="2026-06-23T13:00:00+00:00",
    )

    path = _render_daily_brand_frame(
        segment={
            "kind": "intro",
            "slot": "daily",
            "label": "CRONISPHERE DAILY",
            "headline": "The stories that matter",
        },
        stories=[story],
        destination=destination,
        background_path=None,
        date_label="23/06/2026",
    )

    assert path == destination
    assert destination.exists()


def test_pexels_video_file_prefers_reasonable_portrait_clip() -> None:
    video = {
        "video_files": [
            {"link": "https://example.com/vertical.mp4", "width": 720, "height": 1280, "file_size": 1000},
            {"link": "https://example.com/huge.mp4", "width": 1920, "height": 1080, "file_size": 100_000_000},
            {"link": "https://example.com/medium.mp4", "width": 1280, "height": 720, "file_size": 2_000_000},
        ]
    }

    assert _pexels_video_file_url(video) == "https://example.com/vertical.mp4"


def test_stock_clips_rotate_by_day_and_do_not_repeat_within_video(tmp_path) -> None:
    story = DailyStory("ai_lunch", "AI research changes work", "", [], "2026-09-26T16:00:00+00:00")
    segment = {"headline": "AI research changes work", "summary": "Research tools"}
    candidates = [
        {"provider": "pexels", "remote_id": str(i), "video_url": f"https://example.com/{i}.mp4",
         "source_url": f"https://example.com/{i}", "title": "Data center servers", "author": "Camera operator", "license": "Pexels License", "license_url": "https://www.pexels.com/license/"}
        for i in range(2)
    ]
    def download(url, destination):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"video" * 25_000)

    with patch("tools.youtube_daily._search_stock_video_candidates", return_value=candidates), \
         patch("tools.youtube_daily._media_duration", return_value=20), \
         patch("tools.youtube_daily._recent_stock_video_keys", return_value=set()), \
         patch("tools.youtube_daily._record_stock_video_use"), \
         patch("tools.youtube_daily._download_stock_video", side_effect=download):
        used = set()
        _, first = _download_daily_stock_clip(story, segment, tmp_path / "2026-09-26" / "stock", 0, 8, used)
        _, second = _download_daily_stock_clip(story, segment, tmp_path / "2026-09-26" / "stock", 1, 8, used)
        _, next_day = _download_daily_stock_clip(story, segment, tmp_path / "2026-09-27" / "stock", 0, 8)
    assert first["stock_remote_id"] != second["stock_remote_id"]
    assert first["stock_remote_id"] != next_day["stock_remote_id"]


def test_stock_search_includes_both_configured_providers(monkeypatch) -> None:
    monkeypatch.setenv("VIDEO_PROVIDERS", "pexels,pixabay")
    with patch("tools.youtube_daily._search_pexels_videos", return_value=[{"remote_id": "1"}]) as pexels, \
         patch("tools.youtube_daily._search_pixabay_videos", return_value=[{"remote_id": "2"}]) as pixabay:
        candidates = _search_stock_video_candidates("finance trading", 8)
    assert [candidate["remote_id"] for candidate in candidates] == ["1", "2"]
    pexels.assert_called_once()
    pixabay.assert_called_once()


if __name__ == "__main__":
    test_daily_script_is_a_short_continuous_explainer()
    test_daily_briefing_groups_all_six_editorial_slots()
    test_video_subtitle_is_short_single_sentence()
    test_instagram_carousel_uses_first_image_child()
    test_instagram_video_uses_thumbnail_not_media_url()
    test_instagram_video_without_thumbnail_is_skipped()
    test_meta_timestamp_without_colon_is_supported()
    test_youtube_video_public_media_url_keeps_youtube_prefix()
    test_stock_video_queries_follow_story_topic()
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        test_daily_video_subtitles_are_ass_chunks(Path(tmp))
    test_daily_video_narration_is_capped_per_segment()
    test_story_segments_default_to_fifteen_seconds()
    with TemporaryDirectory() as tmp:
        test_daily_brand_frame_uses_cronisphere_logo_layout(Path(tmp))
    test_pexels_video_file_prefers_reasonable_landscape_clip()
    print("youtube daily tests passed")
