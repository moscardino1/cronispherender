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


def test_mouse_cover_has_one_factual_title_without_a_teaser_subtitle():
    episode = next(e for e in load_catalog()["episodes"] if e["id"] == "engelbarts-demo")
    assert cover_contract(episode) == {"version": "subject_first_v2",
        "title": "The Origin of the Mouse", "subtitle": "", "series": "Tech Origins"}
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


@pytest.mark.parametrize("series", ["Tech Origins", "Tech Scandals", "Tech Files", "Daily Brief", "After the Close"])
def test_every_series_uses_the_same_cover_layout_without_teasers(tmp_path, photo, series):
    from tools.tech_history_branding import render_reel_cover
    with patch("tools.reel_visuals.render_photo_cover") as render:
        render_reel_cover(photo, "The USB Connector", tmp_path / "cover.jpg", series=series)
    assert render.call_args.kwargs == {"label": series.upper(), "credit_on_end_card": True,
                                       "story_layout": True, "profile_title": True, "factual_title": True}


def test_entire_catalog_renders_with_one_large_subject_title(tmp_path):
    from tools import compositor, reel_visuals
    original = compositor._draw_highlighted_lines
    for episode in all_episodes(load_catalog()):
        spec = cover_contract(episode)
        with patch.object(compositor, "_draw_highlighted_lines", wraps=original) as draw:
            image = reel_visuals.render_editorial_overlay(spec["title"], spec["series"].upper(), "",
                tmp_path / f"{episode['id']}.png", cover=True, story_layout=True,
                profile_title=True, factual_title=True, subtitle=spec["subtitle"])
        assert draw.call_count == 1
        title_call = draw.call_args
        assert " ".join(title_call.args[1].split()) == spec["title"]
        assert len(title_call.args[1].splitlines()) <= 2
        assert title_call.args[2].size >= 88
        assert title_call.kwargs["y"] >= 420  # Square centre crop safe.
        assert spec["subtitle"] == ""
        assert Image.open(image).size == (1080, 1920)


def test_hyphenated_cover_title_can_use_three_readable_lines(tmp_path):
    from tools import compositor, reel_visuals
    original = compositor._draw_highlighted_lines
    with patch.object(compositor, "_draw_highlighted_lines", wraps=original) as draw:
        reel_visuals.render_editorial_overlay("Xbox Cloud Gaming Launches Pay‑as‑You‑Go", "TECH FILES", "",
            tmp_path / "cover.png", cover=True, story_layout=True, profile_title=True, factual_title=True)
    call = draw.call_args
    assert len(call.args[1].splitlines()) == 3
    assert call.args[2].size >= 88
    assert " ".join(call.args[1].split()) == "Xbox Cloud Gaming Launches Pay‑as‑You‑Go"


def test_overwide_subtitle_is_rejected_not_wrapped_or_clipped(tmp_path):
    from tools.reel_visuals import render_editorial_overlay
    with pytest.raises(ValueError, match="one readable line"):
        render_editorial_overlay("The First Text Message", "TECH ORIGINS", "", tmp_path / "cover.png",
            cover=True, profile_title=True, factual_title=True, subtitle="W" * 60)


@pytest.mark.parametrize("series", ["Tech Origins", "Tech Scandals"])
def test_series_ending_is_consistent_readable_and_separate(series, tmp_path, photo):
    card, report = render_series_outro(tmp_path, series, photo)
    require_series_outro(report, series=series)
    assert report["cta"] == "follow @cronispherenews"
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


def test_episode_wires_video_only_with_three_second_cover_hold(tmp_path, photo):
    from tools.tech_history import render_episode
    from tools.tech_history_branding import require_video_sequence
    episode = load_catalog()["episodes"][0]
    scenes = [{**scene, "start": i * 8, "end": (i + 1) * 8}
              for i, scene in enumerate(episode["scenes"])]
    def select(story, scene, folder, stock, i, *args, **kwargs):
        return "video", tmp_path / f"clip_{i}.mp4", {
            "stock_url": f"https://www.pexels.com/video/{i}/", "stock_author": "Camera operator",
            "stock_license": "Pexels License", "stock_license_url": "https://www.pexels.com/license/",
            "stock_query": scene["visual_queries"][0][0],
            "visual_review": {"verdict": {"evidence": [{"subject_box": [.2, .2, .8, .8]}]}}}
    def export(command, **kwargs):
        if command[-1].endswith(".jpg"):
            Image.open(photo).save(command[-1])
        else:
            Path(command[-1]).write_bytes(b"render fixture")
    def cards(video, folder, sources, ffmpeg, ffprobe, **kwargs):
        import hashlib
        from tools.tech_history_branding import opening_cover_report, CARD_STYLE
        background = hashlib.sha256(kwargs["background_photo"].read_bytes()).hexdigest()
        return {"opening_cover": opening_cover_report(kwargs["opening_cover"]),
            "style": CARD_STYLE, "background_sha256": background,
            "series_card": {"background_sha256": background}}
    with patch("tools.tech_history.shutil.which", side_effect=lambda name: name), \
         patch("tools.tech_video_editor.prepare_episode", return_value=(episode, {"passed": True})), \
         patch("tools.tech_video_review.review_final_cut", return_value=[{"passed": True}]) as frame_review, \
         patch("tools.tech_history.synthesize_episode", return_value=(tmp_path / "voice.wav", [])), \
         patch("tools.video_briefing.align_scenes", return_value=scenes), \
         patch("tools.video_briefing.write_captions"), \
         patch("tools.video_briefing.verify_media", return_value={"passed": True}), \
         patch("tools.youtube_daily._media_duration", return_value=24), \
         patch("tools.reel_credits.apply_end_card", side_effect=cards) as card, \
         patch("tools.tech_video_review.select_reviewed_clip", side_effect=select) as selection, \
         patch("tools.youtube_daily._render_daily_stock_segment") as scene_render, \
         patch("tools.tech_history.subprocess.run", side_effect=export):
        result = render_episode(episode, "2026-09-28", tmp_path)
    assert selection.call_count == 3
    frame_review.assert_called_once()
    assert result["quality"]["automated_review"]["passed"]
    assert all(c.kwargs["source_credit"] == c.kwargs["headline"] == c.kwargs["label"] == ""
               for c in scene_render.call_args_list)
    assert card.call_args.kwargs["series"] == "Tech Origins"
    assert card.call_args.kwargs["opening_cover"] == tmp_path / "reel_cover.jpg"
    require_video_sequence(result["quality"]["source_end_card"], episode["scenes"])
    require_cover_sequence(result["quality"]["source_end_card"], tmp_path / "reel_cover.jpg")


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


@pytest.mark.parametrize('narration,total,passes', [(24,30,True), (27.8,33.8,True),
    (30,36,True), (44,50,True), (53.8,59.8,True), (54.1,60.1,False),
    (24,26,False), (24,31,False)])
def test_reel_gate_reserves_follow_and_credits_inside_sixty(tmp_path, narration, total, passes):
    from tools.video_briefing import verify_media
    video = tmp_path / 'video.mp4'; video.write_bytes(b'fixture')
    report = {'placement': 'after_narration', 'narration_duration': narration,
        'start_seconds': narration + 2, 'series_card': {**outro_copy('Tech Origins'),
        'card_sha256': '0'*64, 'start_seconds': narration},
        'opening_cover': {'version': 'spoken_cover_hold_v1', 'duration_seconds': 3,
            'start_seconds': 0, 'narration_starts_at': 0, 'cover_sha256': '1'*64},
        'opening_frame': {'card_sha256': '1'*64}, 'series_frame': {'card_sha256': '0'*64},
        'card_sha256': '2'*64, 'final_frame': {'card_sha256': '2'*64}}
    info = {'format': {'duration': total}, 'streams': [
        {'codec_type': 'video', 'width': 1080, 'height': 1920}, {'codec_type': 'audio'}]}
    with patch('tools.video_briefing.subprocess.run', return_value=Mock(stdout=json.dumps(info))), \
         patch('tools.reel_credits.require_end_card'), patch('tools.reel_credits.require_final_frame'), \
         patch('tools.reel_credits.require_card_frame'), \
         patch('tools.video_briefing.assert_audible'):
        if passes:
            assert verify_media(video, 'ffmpeg', 'ffprobe', end_card=report)['duration'] == total
        else:
            with pytest.raises((ValueError, RuntimeError)):
                verify_media(video, 'ffmpeg', 'ffprobe', end_card=report)


@pytest.mark.parametrize('narration_seconds', [4, 44])
def test_real_export_holds_cover_then_follow_card_then_final_credits(tmp_path, photo, narration_seconds):
    import shutil, subprocess
    from tools.reel_credits import apply_end_card, require_final_frame, decoded_final_frame, decoded_frame
    from tools.reel_visuals import render_photo_cover
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('ffmpeg required for actual MP4 verification')
    video = tmp_path / 'actual.mp4'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=1080x1920:rate=30',
        '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000', '-t', str(narration_seconds), '-c:v', 'libx264',
        '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(video)], check=True)
    cover = render_photo_cover(photo, 'The First Emoji', {}, tmp_path / 'reel_cover.jpg',
        credit_on_end_card=True, story_layout=True, profile_title=True, factual_title=True)
    report = apply_end_card(video, tmp_path, ['Historical source: Cambridge University'], ffmpeg, ffprobe,
                            series='Tech Origins', background_photo=photo, opening_cover=cover)
    assert report['series_card']['tagline'] == 'new story every day.'
    assert report['series_card']['start_seconds'] == narration_seconds
    assert report['start_seconds'] == narration_seconds + 2
    assert report['opening_frame']['passed'] and report['series_frame']['passed']
    # Verify the hold ends: footage must be visible again before narration ends.
    from PIL import ImageChops, ImageStat
    assert sum(ImageStat.Stat(ImageChops.difference(decoded_frame(video, ffmpeg, 3.2),
        Image.open(cover).convert('RGB'))).mean) / 3 > 8
    assert report['final_frame']['passed']
    require_final_frame(video, report, ffmpeg)
    require_cover_sequence(report, cover)
    from tools.video_briefing import verify_media
    assert verify_media(video, ffmpeg, ffprobe, end_card=report)['duration'] == pytest.approx(narration_seconds + 6, abs=.1)
    assert decoded_final_frame(video, ffmpeg).size == (1080,1920)
    # Decoders can differ by a few RGB values across platforms; compare to the
    # uploaded card instead of requiring the runner's pixel-identical decode.
    report['final_frame']['pixel_sha256'] = '0'*64
    require_final_frame(video, report, ffmpeg)
    Image.new('RGB', (1080,1920), 'red').save(tmp_path / 'source_end_card.png')
    report['final_frame']['card_sha256'] = __import__('hashlib').sha256((tmp_path / 'source_end_card.png').read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='final rendered'):
        require_final_frame(video, report, ffmpeg)
