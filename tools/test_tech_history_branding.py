import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from tools.tech_history import load_catalog, all_episodes
from tools.tech_history_branding import (
    cover_contract, outro_copy, render_series_outro, require_series_outro, require_cover_sequence,
)


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "topic.jpg"
    Image.new("RGB", (1200, 900), (40, 80, 120)).save(path)
    return path


def test_mouse_title_names_subject_and_question_is_only_subtitle():
    episode = next(e for e in load_catalog()["episodes"] if e["id"] == "engelbarts-demo")
    assert cover_contract(episode) == {"version": "subject_first_v1",
        "title": "The Origin of the Mouse", "subtitle": "How far ahead was this?", "series": "Tech Origins"}
    # Packaging must not convert the public debut into an invention-date claim.
    assert "public debut" in episode["scenes"][0]["narration"]


@pytest.mark.parametrize("title", [None, "How far ahead was this?", "The Origin of the", "The Mouse…"])
def test_hook_only_missing_or_truncated_title_is_rejected(title):
    with pytest.raises(ValueError, match="[Cc]over title"):
        cover_contract({"cover_title": title, "cover_subtitle": "An optional question?"})


def test_title_alone_is_valid_but_subtitle_alone_is_not():
    assert cover_contract({"cover_title": "The First Text Message"})["subtitle"] == ""
    with pytest.raises(ValueError):
        cover_contract({"cover_subtitle": "Who sent the first text?"})


def test_entire_catalog_renders_with_larger_subject_and_one_line_hook(tmp_path):
    from tools import compositor, reel_visuals
    original = compositor._draw_highlighted_lines
    for episode in all_episodes(load_catalog()):
        spec = cover_contract(episode)
        with patch.object(compositor, "_draw_highlighted_lines", wraps=original) as draw:
            image = reel_visuals.render_editorial_overlay(spec["title"], spec["series"].upper(), "",
                tmp_path / f"{episode['id']}.png", cover=True, story_layout=True,
                profile_title=True, factual_title=True, subtitle=spec["subtitle"])
        title_call, subtitle_call = draw.call_args_list
        assert " ".join(title_call.args[1].split()) == spec["title"]
        assert len(title_call.args[1].splitlines()) <= 2
        assert title_call.args[2].size >= 88
        assert title_call.kwargs["y"] >= 420  # Square centre crop safe.
        assert subtitle_call.args[1] == spec["subtitle"]
        assert len(subtitle_call.args[1].splitlines()) == 1
        assert 36 <= subtitle_call.args[2].size < title_call.args[2].size
        assert subtitle_call.kwargs["y"] < 980
        assert Image.open(image).size == (1080, 1920)


def test_overwide_subtitle_is_rejected_not_wrapped_or_clipped(tmp_path):
    from tools.reel_visuals import render_editorial_overlay
    with pytest.raises(ValueError, match="one readable line"):
        render_editorial_overlay("The First Text Message", "TECH ORIGINS", "", tmp_path / "cover.png",
            cover=True, profile_title=True, factual_title=True, subtitle="W" * 60)


@pytest.mark.parametrize("series", ["Tech Origins", "Tech Scandals"])
def test_series_ending_is_consistent_readable_and_separate(series, tmp_path, photo):
    card, report = render_series_outro(tmp_path, series, photo)
    require_series_outro(report, series=series)
    assert report["cta"] == "Follow @cronispherenews"
    assert report["duration_seconds"] == 2
    with Image.open(card) as image:
        assert image.size == (1080, 1920)
        assert image.getpixel((0, 0)) == Image.open(photo).getpixel((0, 0))
        assert len(image.getcolors(maxcolors=1000)) > 2  # Text, not a blank frame.
    assert report["style"] == "cover_photo_highlights_v1"


def test_export_preserves_narration_then_credits_then_series_message(tmp_path, photo):
    from tools.reel_credits import apply_end_card, require_end_card
    video = tmp_path / "video.mp4"
    video.write_bytes(b"original")
    outro = render_series_outro(tmp_path, "Tech Origins", photo)
    cover = tmp_path / "cover.jpg"
    Image.new("RGB", (1080, 1920), "blue").save(cover)
    def export(command, **kwargs):
        Path(command[-1]).write_bytes(b"final")
    with patch("tools.youtube_daily._media_duration", side_effect=[56, 62]), \
         patch("tools.reel_credits.subprocess.run", side_effect=export) as run:
        report = apply_end_card(video, tmp_path, ["Source fixture"], "ffmpeg", "ffprobe",
            outro=outro, background_photo=photo, opening_cover=cover)
    command = run.call_args.args[0]
    filters = command[command.index("-filter_complex") + 1]
    assert "gte(t,56.000000)" in filters
    assert "gte(t,60.000000)" in filters
    assert "lt(t,3.000000)" in filters
    assert "adelay" not in filters  # Narration starts immediately under the cover.
    assert "apad=pad_dur=6.0" in filters
    assert command[command.index("-t") + 1] == "62.0"
    assert report["duration_seconds"] == 4
    require_series_outro(report["outro"], series="Tech Origins", start=60)
    require_end_card(video, report)
    require_cover_sequence(report, cover)
    report["opening_cover"]["duration_seconds"] = 2
    with pytest.raises(ValueError, match="three-second"):
        require_cover_sequence(report, cover)


def test_episode_wires_photo_fallback_clean_frames_and_complete_branding(tmp_path, photo):
    import hashlib
    from tools.tech_history import render_episode
    episode = load_catalog()["episodes"][0]
    scenes = [{**scene, "start": i * 12.5, "end": (i + 1) * 12.5}
              for i, scene in enumerate(episode["scenes"])]
    meta = {"source_url": "https://www.pexels.com/photo/1/", "author": "Photographer",
            "license": "Pexels License", "license_url": "https://www.pexels.com/license/",
            "sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}
    def export(command, **kwargs):
        Path(command[-1]).write_bytes(b"render fixture")
    with patch("tools.tech_history.shutil.which", side_effect=lambda name: name), \
         patch("tools.tech_history.synthesize_episode", return_value=(tmp_path / "voice.wav", [])), \
         patch("tools.video_briefing.align_scenes", return_value=scenes), \
         patch("tools.video_briefing.write_captions"), \
         patch("tools.video_briefing.verify_media", return_value={"passed": True}), \
         patch("tools.youtube_daily._media_duration", side_effect=[50, 50, 56]), \
         patch("tools.reel_visuals.ensure_cover_visual", return_value=(photo, meta)), \
         patch("tools.reel_visuals.select_scene_visual", return_value=("photo", photo, meta)) as select, \
         patch("tools.youtube_daily._render_daily_image_segment") as scene_render, \
         patch("tools.tech_history.subprocess.run", side_effect=export):
        result = render_episode(episode, "2026-09-28", tmp_path)
    assert select.call_count == 4
    assert all(c.kwargs["fallback_photo"] == (photo, meta) and not c.kwargs["allow_neutral"]
               for c in select.call_args_list)
    assert all(c.kwargs["source_credit"] == "" for c in scene_render.call_args_list)
    require_cover_sequence(result["quality"]["source_end_card"], Path(result["cover"]))


@pytest.mark.parametrize("start,total,passes", [(60,62,True),(58,62,False),(60,60,False),(60,64,False)])
def test_duration_gate_includes_exactly_two_seconds_after_credits(tmp_path, start, total, passes):
    from tools.video_briefing import verify_media
    info = {"format": {"duration": total}, "streams": [
        {"codec_type": "video", "width": 1080, "height": 1920}, {"codec_type": "audio"}]}
    video = tmp_path / "video.mp4"
    video.write_bytes(b"test")
    report = {"placement": "after_narration", "narration_duration": 56, "start_seconds": 56,
        "outro": {**outro_copy("Tech Origins"), "card_sha256": "0" * 64, "start_seconds": start}}
    with patch("tools.video_briefing.subprocess.run", return_value=Mock(stdout=json.dumps(info))), \
         patch("tools.video_briefing.assert_audible"), patch("tools.reel_credits.require_end_card"):
        if passes:
            assert verify_media(video, "ffmpeg", "ffprobe", end_card=report)["narration_duration"] == 56
        else:
            with pytest.raises((ValueError, RuntimeError), match="Credits|ending"):
                verify_media(video, "ffmpeg", "ffprobe", end_card=report)
