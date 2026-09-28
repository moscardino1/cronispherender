from copy import deepcopy
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image, ImageDraw

from tools.reel_hook import experiment_status, apply_hook, render_cover, render_video_cover, _cover_headline, story_cover_spec
from tools.youtube_daily import DailyStory, _build_legacy_daily_script as build_daily_script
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


def test_cover_survives_expired_experiment_without_reordering():
    stories = [DailyStory("market_open", "Banks tighten lending", "Credit costs rise.", [], "2026-09-25T12:00:00+00:00")]
    script = build_daily_script(stories, "2026-09-25")
    original = deepcopy(script)
    apply_hook(script, stories, {"active": False, "trial_number": 4})
    spec = story_cover_spec(script, stories)
    assert spec == {"story_index": 0, "headline": "Banks tighten lending", "opening_seconds": 1.5}
    assert script == original


def test_legacy_multitopic_cover_and_caption_do_not_hide_second_story():
    from tools.youtube_daily import _instagram_reel_caption
    stories = [DailyStory("market_open", "Jobs and borrowing costs", "Borrowing costs may rise.", [], "2026-09-27T12:00:00+00:00"),
               DailyStory("ai_lunch", "Australia questions AI companies", "Rules could increase costs.", [], "2026-09-27T16:00:00+00:00")]
    script = build_daily_script(stories, "2026-09-27")
    cover = story_cover_spec(script, stories)
    caption = _instagram_reel_caption(script, "2026-09-27")
    assert "Jobs" in cover["headline"] and "Australia" in cover["headline"]
    assert "Borrowing costs" in caption and "Rules could increase costs" in caption


def test_publisher_requires_cover_even_outside_experiment(tmp_path):
    from tools.youtube_daily import publish_daily_video_to_instagram
    folder = tmp_path / "youtube" / "2026-09-25"
    folder.mkdir(parents=True)
    (folder / "cronisphere-daily.mp4").write_bytes(b"video fixture")
    with patch("tools.youtube_daily.OUTPUT_ROOT", tmp_path), \
         patch("tools.instagram_graph.publish_reel") as publish:
        result = publish_daily_video_to_instagram("2026-09-25")
    assert result["ok"] is False and "cover missing" in result["error"]
    publish.assert_not_called()


def test_publisher_sends_cover_without_experiment_metadata(tmp_path):
    from tools.youtube_daily import publish_daily_video_to_instagram
    folder = tmp_path / "youtube" / "2026-09-25"
    folder.mkdir(parents=True)
    (folder / "cronisphere-daily.mp4").write_bytes(b"video fixture")
    Image.new("RGB", (1080, 1920), "#79acbc").save(folder / "reel_cover.jpg")
    with patch("tools.youtube_daily.OUTPUT_ROOT", tmp_path), \
         patch("tools.instagram_graph.publish_reel", return_value={"reel_posted": True}) as publish, \
         patch("tools.instagram_graph.publish_video_story", return_value={"video_story_posted": True}):
        result = publish_daily_video_to_instagram("2026-09-25")
    assert result["reel_posted"] is True
    assert publish.call_args.kwargs["cover_path"] == str(folder / "reel_cover.jpg")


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


def test_video_cover_uses_separately_sourced_photo_and_post_style(tmp_path):
    story = DailyStory("ai_lunch", "OpenAI changes research access", "", [], "2026-09-27T16:00:00+00:00")
    photo = tmp_path / "new_photo.jpg"
    Image.new("RGB", (1080, 1320), "#789abc").save(photo)
    meta = {"context": "Archive photo", "author": "Photographer", "provider": "Source"}
    with patch("tools.reel_visuals.ensure_story_photo", return_value=(photo, meta)):
        cover = render_video_cover(story, "Who checks the AI researcher?", tmp_path / "reel_cover.jpg")
    with Image.open(cover) as image:
        assert image.size == (1080, 1920)
        assert image.getpixel((500, 900))[2] > 150
        assert max(image.getpixel((500, 1600))) < 5


def test_long_headline_fits_panel_without_clipping():
    headline = "THE FED'S FIRST RATE HIKE SINCE 2023 RAISES BORROWING COSTS AND FORCES BANKS TO TIGHTEN CREDIT"
    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
    wrapped, font = _cover_headline(draw, headline)
    box = draw.multiline_textbbox((110, 1080), wrapped, font=font, spacing=14)
    assert wrapped.replace("\n", " ") == headline
    assert box[2] <= 950 and box[3] <= 1505


def test_recycled_disk_restores_matching_story_photo():
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        slide = path / "slide_1.png"
        Image.new("RGB", (1080, 1350), "#000000").save(slide)
        photo = Image.new("RGB", (200, 300), "#79acbc")
        photo.save(path / "original.jpg")
        story = DailyStory("instagram_feed", "Fed story", "Fed caption", [slide], "2026-09-24T15:52:29+00:00")
        history = {"posts": [{"topic": "Fed story", "status": "published", "images": [{"path": str(path / "original.jpg")}]}]}
        with patch("tools.youtube_daily._read_json", return_value=history):
            output = render_cover(story, "Fed rates rise and borrowing costs follow", path / "cover.jpg")
        with Image.open(output) as image:
            assert image.getpixel((500, 300))[1] > 100  # actual photo, not black slide


def test_recycled_disk_downloads_matching_photo():
    from io import BytesIO
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        slide = path / "slide_1.png"
        Image.new("RGB", (1080, 1350), "#000000").save(slide)
        photo = Image.new("RGB", (200, 300), "#79acbc")
        content = BytesIO()
        photo.save(content, format="JPEG")
        story = DailyStory("instagram_feed", "Fed story", "Fed caption", [slide], "2026-09-24T15:52:29+00:00")
        history = {"posts": [{"topic": "Fed story", "status": "published", "images": [
            {"path": "/app/output/old/api/api_img_1.jpg", "url": "https://images.pexels.com/fed.jpg"}]}]}
        response = Mock(content=content.getvalue())
        with patch("tools.youtube_daily._read_json", return_value=history), \
             patch("tools.reel_hook.requests.get", return_value=response) as fetch:
            output = render_cover(story, "Fed rates rise", path / "cover.jpg")
        fetch.assert_called_once_with("https://images.pexels.com/fed.jpg", timeout=(5, 30))
        with Image.open(output) as image:
            assert image.getpixel((500, 300))[1] > 100


def test_recovered_caption_with_hashtags_matches_source_photo(tmp_path):
    slide = tmp_path / "slide.png"
    Image.new("RGB", (1080, 1350), "black").save(slide)
    photo = tmp_path / "original.jpg"
    Image.new("RGB", (200, 300), "#79acbc").save(photo)
    story = DailyStory("instagram_feed", "Published caption.", "Published caption.\n\n#AI #Markets", [slide], "2026-09-24T15:52:29+00:00")
    history = {"posts": [{"topic": "Different RSS title", "caption": "Published caption.", "status": "published", "images": [{"path": str(photo)}]}]}
    with patch("tools.youtube_daily._read_json", return_value=history):
        result = render_cover(story, "The actual story", tmp_path / "cover.jpg")
    with Image.open(result) as image:
        assert image.getpixel((500, 300))[1] > 100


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
    test_long_headline_fits_panel_without_clipping()
    test_recycled_disk_restores_matching_story_photo()
    test_recycled_disk_downloads_matching_photo()
    test_reel_publisher_receives_explicit_cover()
    print("Reel hook tests passed")
