import os
from pathlib import Path

from tools.instagram_graph import _public_media_url
from tools.youtube_daily import DailyStory, _instagram_cover_url, _parse_datetime, _video_subtitle, build_daily_script


def test_daily_script_has_intro_stories_and_outro() -> None:
    stories = [
        DailyStory(
            slot="market_open",
            topic="Finanza, notizia del giorno: Nvidia cambia il mercato - Reuters",
            caption="La domanda di calcolo modifica margini e potere nella filiera.",
            slides=[],
            published_at="2026-06-23T08:00:00+00:00",
        ),
        DailyStory(
            slot="ai_lunch",
            topic="OpenAI prepara una nuova fase - The Verge",
            caption="Il valore si sposta dal modello alla distribuzione.",
            slides=[],
            published_at="2026-06-23T11:00:00+00:00",
        ),
    ]
    script = build_daily_script(stories, "2026-06-23")

    assert len(script["segments"]) == 4
    assert script["segments"][0]["kind"] == "intro"
    assert script["segments"][1]["headline"] == "Nvidia cambia il mercato"
    assert script["segments"][-1]["kind"] == "outro"
    assert "#Shorts" in script["description"]
    assert "Notizia 1" not in script["segments"][1]["narration"]
    assert "…" not in script["segments"][1]["narration"]
    assert script["segments"][1]["label"] == "MARKET OPEN"
    assert len(script["segments"][1]["subtitle"]) <= 93
    narrations = " ".join(segment["narration"] for segment in script["segments"])
    assert narrations.count("Cronisfére") == 1


def test_video_subtitle_is_short_single_sentence() -> None:
    subtitle = _video_subtitle(
        "La domanda di calcolo modifica margini e potere nella filiera. "
        "Questa seconda frase non deve finire nel frame. #AI #Mercati"
    )
    assert subtitle == "La domanda di calcolo modifica margini e potere nella filiera."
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


if __name__ == "__main__":
    test_daily_script_has_intro_stories_and_outro()
    test_video_subtitle_is_short_single_sentence()
    test_instagram_carousel_uses_first_image_child()
    test_instagram_video_uses_thumbnail_not_media_url()
    test_instagram_video_without_thumbnail_is_skipped()
    test_meta_timestamp_without_colon_is_supported()
    test_youtube_video_public_media_url_keeps_youtube_prefix()
    print("youtube daily tests passed")
