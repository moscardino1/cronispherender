import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from tools.reel_credits import apply_end_card, render_end_card, require_end_card, visual_credit_lines


def put_photo(folder, name, **overrides):
    path = folder / "visuals" / name / "source.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"provider": "Wikimedia Commons", "author": "Camera Person", "title": "Camera in a laboratory",
            "source_url": "https://commons.wikimedia.org/wiki/File:Camera.jpg", "remote_id": "123",
            "license": "CC BY 3.0", "license_url": "https://creativecommons.org/licenses/by/3.0/"}
    path.write_text(json.dumps(meta | overrides))


@pytest.mark.parametrize("photographic", [False, True])
def test_card_preserves_required_cc_attribution_and_readable_layout(tmp_path, photographic):
    put_photo(tmp_path, "cover")
    background = tmp_path / "photo.jpg" if photographic else None
    if background:
        Image.new("RGB", (1000, 1000), "teal").save(background)
    source = "University of Cambridge\nhttps://www.cl.cam.ac.uk/coffee/qsf/coffee.html"
    path, report = render_end_card(tmp_path, [source, source], background_photo=background)
    text = "\n".join(report["entries"])
    for expected in [source, "Camera Person", "Camera in a laboratory", "?curid=123", "CC BY 3.0",
                     "https://creativecommons.org/licenses/by/3.0/", "original audio replaced"]:
        assert expected in text
    assert report["sources"] == [source]
    assert report["font_size"] >= 32 and report["body_bottom"] <= 1510
    assert Image.open(path).size == (1080, 1920)
    if photographic:
        assert report["style"] == "cover_photo_highlights_v1"
        assert Image.open(path).getpixel((0, 0)) == Image.open(background).getpixel((0, 0))


def test_stock_credits_are_compact_but_do_not_lose_creator_names(tmp_path):
    for i, author in enumerate(["Alice", "Bob", "Alice"]):
        put_photo(tmp_path, str(i), provider="Pexels", author=author, source_url=f"https://www.pexels.com/photo/{i}/",
                  license="Pexels License", license_url="https://www.pexels.com/license/")
    lines = visual_credit_lines(tmp_path)
    assert "Pexels: Alice, Bob" in lines
    assert "Pexels License: https://www.pexels.com/license/" in lines
    assert not any("/photo/" in line for line in lines)


def test_video_and_cover_credits_deduplicate(tmp_path):
    put_photo(tmp_path, "cover")
    (tmp_path / "video_sources.json").write_text(json.dumps([{
        "stock_provider": "Wikimedia Commons", "stock_author": "Camera Person",
        "stock_url": "https://commons.wikimedia.org/wiki/File:Camera.jpg",
        "stock_license_url": "https://creativecommons.org/licenses/by/3.0/"}]))
    assert "\n".join(visual_credit_lines(tmp_path)).count("Camera Person") == 1


def test_overfull_card_fails_without_truncating_credits(tmp_path):
    put_photo(tmp_path, "cover", author="Very long credit " * 500)
    with pytest.raises(ValueError, match="readable end card"):
        render_end_card(tmp_path, ["A factual source"])


def test_missing_licence_cannot_be_hidden_by_clean_caption(tmp_path):
    put_photo(tmp_path, "cover", license_url="")
    with pytest.raises(ValueError, match="licence"):
        render_end_card(tmp_path, ["A factual source"])


def test_end_card_appends_silence_after_narration_and_binds_report_to_video(tmp_path):
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"original")
    def export(command, **kwargs):
        Path(command[-1]).write_bytes(b"credited")
    with patch("tools.youtube_daily._media_duration", side_effect=[59.2, 63.2]), \
         patch("tools.reel_credits.subprocess.run", side_effect=export) as ffmpeg:
        report = apply_end_card(video, tmp_path, ["A factual source"], "ffmpeg", "ffprobe")
    command = ffmpeg.call_args.args[0]
    assert command[command.index("-c:a") + 1] == "aac"
    assert command[command.index("-map") + 1] == "[v]"
    assert command[command.index("-t") + 1] == "63.2"
    assert report["placement"] == "after_narration" and report["narration_duration"] == 59.2
    assert "gte(t,59.200000)" in command[command.index("-filter_complex") + 1]
    assert report["video_sha256"] == hashlib.sha256(b"credited").hexdigest()
    require_end_card(video, report)
    video.write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        require_end_card(video, report)


def test_news_publisher_blocks_stale_end_card_before_clean_caption_publish(tmp_path):
    from tools.youtube_daily import publish_daily_video_to_instagram
    folder = tmp_path / "youtube/2026-09-28"
    folder.mkdir(parents=True)
    (folder / "cronisphere-daily.mp4").write_bytes(b"video")
    Image.new("RGB", (1080, 1920)).save(folder / "reel_cover.jpg")
    (folder / "script.json").write_text(json.dumps({"title": "Story", "source_end_card": {"version": "old"}}))
    with patch("tools.youtube_daily.OUTPUT_ROOT", tmp_path), patch("tools.instagram_graph.publish_reel") as publish:
        with pytest.raises(ValueError, match="source end card"):
            publish_daily_video_to_instagram("2026-09-28")
    publish.assert_not_called()
