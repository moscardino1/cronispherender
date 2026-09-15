import os
from pathlib import Path

from tools.instagram_graph import _public_media_url
from tools.youtube_daily import (
    DailyStory,
    _daily_video_segment_max_seconds,
    _fit_daily_video_narration,
    _instagram_cover_url,
    _parse_datetime,
    _pexels_video_file_url,
    _render_daily_brand_frame,
    _stock_video_queries,
    _video_subtitle,
    _write_daily_video_subtitles,
    build_daily_script,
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
    assert script["segments"][0]["headline"] == "Markets and Capital"
    assert script["segments"][1]["headline"] == "AI and Infrastructure"
    assert "#Shorts" in script["description"]
    assert "Notizia 1" not in script["segments"][0]["narration"]
    assert "…" not in script["segments"][0]["narration"]
    assert script["segments"][0]["label"] == "MARKETS"
    assert len(script["segments"][0]["subtitle"]) <= 93
    assert script["video_mode"] == "stock"
    assert script["segments"][0]["format"] == "stock_daily"
    assert script["segments"][0]["max_seconds"] == 20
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


def test_daily_video_subtitles_are_ass_chunks(tmp_path) -> None:
    path = tmp_path / "subs.ass"
    _write_daily_video_subtitles(
        path,
        "OpenAI changes the relationship between security, capital, and enterprise trust.",
        6.0,
    )
    text = path.read_text(encoding="utf-8")

    assert "[V4+ Styles]" in text
    assert "Dialogue: 0,0:00:00.12" in text
    assert "OPENAI CHANGES THE RELATIONSHIP" in text


def test_daily_video_narration_is_capped_per_segment() -> None:
    text = " ".join(f"word{i}" for i in range(90))
    fitted = _fit_daily_video_narration(text, 8.0, 1.25)

    assert len(fitted.split()) <= 24
    assert fitted.endswith(".")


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


def test_pexels_video_file_prefers_reasonable_landscape_clip() -> None:
    video = {
        "video_files": [
            {"link": "https://example.com/vertical.mp4", "width": 720, "height": 1280, "file_size": 1000},
            {"link": "https://example.com/huge.mp4", "width": 1920, "height": 1080, "file_size": 100_000_000},
            {"link": "https://example.com/medium.mp4", "width": 1280, "height": 720, "file_size": 2_000_000},
        ]
    }

    assert _pexels_video_file_url(video) == "https://example.com/medium.mp4"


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
