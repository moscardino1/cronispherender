from copy import deepcopy
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image

from tools.reel_hook import experiment_status, apply_hook, render_cover
from tools.youtube_daily import DailyStory, build_daily_script
from tools.instagram_graph import publish_reel


def test_count_uses_published_reels_only():
    items = [{"id": str(i), "timestamp": "2026-09-17T00:00:00+0000", "media_product_type": "REELS"} for i in range(3)]
    items.append({"id": "post", "timestamp": "2026-09-17T00:00:00+0000", "media_product_type": "FEED"})
    with patch.dict("os.environ", {"IG_GRAPH_ACCESS_TOKEN": "test", "IG_GRAPH_USER_ID": "test"}), \
         patch("tools.reel_hook.requests.get", return_value=Mock(status_code=200, json=Mock(return_value={"data": items}))):
        assert experiment_status()["active"] is False
        items.pop(0)
        result = experiment_status()
        assert result["active"] is True and result["trial_number"] == 3


def test_hook_preserves_narration_and_duration():
    stories = [DailyStory("market_open", "Market earnings change expectations", "Margins improve with demand.", [], "2026-09-16T12:00:00+00:00"),
               DailyStory("ai_lunch", "OpenAI expands its research tools", "Research access changes distribution.", [], "2026-09-16T16:00:00+00:00")]
    script = build_daily_script(stories, "2026-09-16")
    before = deepcopy(script)
    with patch("tools.youtube_daily._read_json", return_value={"posts": [{"status": "published", "topic": stories[1].topic, "selected_source": {"score": 99}}]}):
        result = apply_hook(script, stories, {"active": True, "trial_number": 1})
    assert result["segments"][0]["story_index"] == 1
    assert sorted(s["narration"] for s in result["segments"]) == sorted(s["narration"] for s in before["segments"])
    assert sum(s["max_seconds"] for s in result["segments"]) == sum(s["max_seconds"] for s in before["segments"])
    assert "$1.2T" not in result["hook_experiment"]["headline"]
    assert apply_hook(before, stories, {"active": False}) == before


def test_cover_renders_and_requires_source_image():
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        picture = path / "slide_1.png"
        Image.new("RGB", (1080, 1350), "#7ca9c0").save(picture)
        story = DailyStory("ai_lunch", "OpenAI expands research access", "", [picture], "2026-09-16T12:00:00+00:00")
        result = render_cover(story, story.topic, path / "cover.jpg")
        with Image.open(result) as image:
            assert image.size == (1080, 1920)
        story.slides = []
        try:
            render_cover(story, story.topic, path / "cover.jpg")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Unrelated placeholder image must not replace source photo")


def test_reel_publisher_receives_explicit_cover():
    with patch.dict("os.environ", {"IG_GRAPH_ACCESS_TOKEN": "test", "IG_GRAPH_USER_ID": "test"}), \
         patch("tools.instagram_graph._public_media_url", side_effect=lambda p, _: "https://example.com/" + Path(p).name), \
         patch("tools.instagram_graph._ensure_jpeg", side_effect=lambda p: p), \
         patch("tools.instagram_graph._create_media_container", return_value="container") as create, \
         patch("tools.instagram_graph.requests.post"), \
         patch("tools.instagram_graph._json_or_error", return_value={"id": "published"}):
        result = publish_reel("video.mp4", "unchanged caption", "output", cover_path="reel_cover.jpg")
    assert create.call_args.args[2]["cover_url"] == "https://example.com/reel_cover.jpg"
    assert result["reel_posted"] is True


if __name__ == "__main__":
    test_count_uses_published_reels_only()
    test_hook_preserves_narration_and_duration()
    test_cover_renders_and_requires_source_image()
    test_reel_publisher_receives_explicit_cover()
    print("Reel hook tests passed")
