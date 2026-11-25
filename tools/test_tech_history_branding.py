import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from tools.tech_history import load_catalog, all_episodes
from tools import brand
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
        "title": "The computer mouse made its public debut in a 1968 demo.", "subtitle": "", "series": "Tech Origins"}
    # Packaging must not convert the public debut into an invention-date claim.
    assert "public debut" in episode["scenes"][0]["narration"]


@pytest.mark.parametrize("title", [None, "How far ahead was this?", "The Origin of the", "The Mouse…"])
def test_hook_only_missing_or_truncated_title_is_rejected(title):
    with pytest.raises(ValueError, match="[Cc]over title"):
        cover_contract({"scenes": [{"narration": title or ""}]})


def test_title_alone_is_valid_but_subtitle_alone_is_not():
    assert cover_contract({"scenes": [{"narration": "The first text message greeted its recipient."}]})["subtitle"] == ""
    with pytest.raises(ValueError):
        cover_contract({"cover_subtitle": "Who sent the first text?"})


@pytest.mark.parametrize("series", ["Tech Origins", "Tech Scandals", "Tech Files", "Daily Brief", "After the Close"])
def test_every_series_uses_the_same_cover_layout_without_teasers(tmp_path, photo, series):
    from tools.tech_history_branding import render_reel_cover
    with patch("tools.reel_visuals.render_photo_cover") as render:
        render_reel_cover(photo, "The USB Connector", tmp_path / "cover.jpg", series=series)
    assert render.call_args.kwargs == {"label": series.upper(), "credit_on_end_card": True,
                                       "story_layout": True, "profile_title": True, "factual_title": True}


def test_entire_catalog_renders_source_first_sentences_in_shared_template(tmp_path, photo):
    from tools.tech_history_branding import render_reel_cover
    for episode in all_episodes(load_catalog()):
        spec = cover_contract(episode)
        image = render_reel_cover(photo, spec["title"], tmp_path / f"{episode['id']}.jpg", series=spec["series"])
        report = brand.manifest(image)
        brand.validate_card(image, report)
        assert " ".join(t["text"] for t in report["text"] if t.get("highlight")) == spec["title"]
        assert spec["subtitle"] == ""


def test_hyphenated_title_fits_without_clipping(tmp_path, photo):
    image = brand.render_cover(photo, "Xbox Cloud Gaming launches a pay-as-you-go plan.", tmp_path / "cover.jpg")
    brand.validate_card(image, brand.manifest(image))


def test_legacy_cover_overlay_cannot_bypass_the_shared_template(tmp_path):
    from tools.reel_visuals import render_editorial_overlay
    with pytest.raises(ValueError, match="retired"):
        render_editorial_overlay("The first text message.", "TECH ORIGINS", "", tmp_path / "old.png", cover=True)


@pytest.mark.parametrize("series", ["Tech Origins", "Tech Scandals"])
def test_series_ending_is_consistent_readable_and_separate(series, tmp_path, photo):
    card, report = render_series_outro(tmp_path, series, photo)
    require_series_outro(report, series=series)
    assert report["cta"] == "follow @cronispherenews"
    assert report["duration_seconds"] == 2
    with Image.open(card) as image:
        assert image.size == (1080, 1920)
        assert image.getpixel((0, 1000)) != Image.new("RGB", (1, 1), brand.BACKGROUND).getpixel((0, 0))
        assert len(image.getcolors(maxcolors=100000)) > 2  # Text, not a blank frame.
    assert report["style"] == brand.VERSION


def test_export_preserves_narration_then_credits_then_series_message(tmp_path, photo):
    from tools.reel_credits import apply_end_card, require_end_card
    video = tmp_path / "video.mp4"
    video.write_bytes(b"original")
    outro = render_series_outro(tmp_path, "Tech Origins", photo)
    cover = brand.render_cover(photo, "A camera captures a useful image.", tmp_path / "cover.jpg")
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
    assert "adelay=0:all=1" in filters
    assert "start_duration=0.0" in filters
    assert "apad=pad_dur=6.0" in filters
    assert command[command.index("-t") + 1] == "62.0"
    assert report["duration_seconds"] == 4
    require_series_outro(report["outro"], series="Tech Origins", start=60)
    require_end_card(video, report)
    require_cover_sequence(report, cover)
    report["opening_cover"]["duration_seconds"] = 1
    with pytest.raises(ValueError, match="opening"):
        require_cover_sequence(report, cover)


@pytest.mark.parametrize("duration,repair_scene", [(21, None), (85, None), (21, 1), (21, 0)])
def test_episode_wires_video_from_frame_zero_at_natural_duration(tmp_path, photo, duration, repair_scene):
    from tools.tech_history import render_episode
    from tools.tech_history_branding import require_video_sequence
    episode = {**load_catalog()["episodes"][0], "share_reason": "The camera made it possible to check coffee from a desk."}
    scenes = [{**scene, "start": i * duration / 3, "end": (i + 1) * duration / 3}
              for i, scene in enumerate(episode["scenes"])]
    selected, counts = {}, {}
    def select(story, scene, folder, stock, i, *args, **kwargs):
        from tools.tech_video_editor import digest
        counts[i] = counts.get(i, 0) + 1
        media_hash = str(counts[i] if i == repair_scene else 0) * 64
        meta = {
            "stock_url": f"https://www.pexels.com/video/{i}-{counts[i] if i == repair_scene else 0}/", "stock_author": "Camera operator",
            "stock_provider": "pexels", "stock_remote_id": f"{i}-{counts[i] if i == repair_scene else 0}",
            "stock_license": "Pexels License", "stock_license_url": "https://www.pexels.com/license/",
            "stock_query": scene["visual_queries"][0][0],
            "visual_review": {"scene_sha256": digest(scene), "media_sha256": media_hash, "verdict": {"evidence": [{"subject_box": [.2, .2, .8, .8]}]}}}
        if i == repair_scene:
            from tools.tech_video_attempts import SceneAttempts
            ledger = SceneAttempts(folder, scene, i, scene['end'] - scene['start'])
            assert ledger.begin(meta, meta['stock_query'], False)
            ledger.finish(meta, 'source_approved', media_sha256=media_hash)
        selected[i] = meta
        return "video", tmp_path / f"clip_{i}.mp4", meta
    def export(command, **kwargs):
        if command[-1].endswith(".jpg"):
            Image.open(photo).save(command[-1])
        else:
            Path(command[-1]).write_bytes(b"render fixture")
    def extract(media, review, destination):
        Image.open(photo).save(destination)
        return {"reviewed": True}
    def cards(video, folder, sources, ffmpeg, ffprobe, **kwargs):
        import hashlib
        from tools.tech_history_branding import opening_cover_report, CARD_STYLE
        background = hashlib.sha256(kwargs["background_photo"].read_bytes()).hexdigest()
        brand.render_end(folder / "source_end_card.png", "TECH ORIGINS", "Source: Archive")
        return {"opening_cover": opening_cover_report(kwargs["opening_cover"]),
            "style": CARD_STYLE, "background_sha256": background,
            "series_card": {"background_sha256": background}}
    def final_review(video, scene_list, folder, sources):
        from tools.tech_video_review import FinalSceneRejected
        from tools.tech_video_editor import digest
        if repair_scene is not None and counts.get(repair_scene) == 1:
            raise FinalSceneRejected(repair_scene, selected[repair_scene], digest(scene_list[repair_scene]), 'export', 'hidden', [])
        return [{"passed": True}]
    with patch("tools.tech_history.shutil.which", side_effect=lambda name: name), \
         patch("tools.tech_video_editor.prepare_episode", return_value=(episode, {"passed": True})), \
         patch("tools.tech_video_review.review_final_cut", side_effect=final_review) as frame_review, \
         patch("tools.tech_video_review.extract_reviewed_cover", side_effect=extract) as cover_extract, \
         patch("tools.post_evidence.historical_source", return_value={"text": "Fixture primary document"}), \
         patch("tools.post_evidence.bind_headline", return_value={"reviewed": True}), \
         patch("tools.prepublish_qa.check_reel"), \
         patch("tools.tech_history.synthesize_episode", return_value=(tmp_path / "voice.wav", [{"text": "A", "start": .1, "end": .3}])), \
         patch("tools.video_briefing.align_scenes", return_value=scenes), \
         patch("tools.video_briefing.write_captions", side_effect=lambda words, path, **kwargs: path.write_text('caption fixture')), \
         patch("tools.video_briefing.verify_media", return_value={"passed": True}), \
         patch("tools.youtube_daily._media_duration", return_value=duration), \
         patch("tools.reel_credits.apply_end_card", side_effect=cards) as card, \
         patch("tools.tech_video_review.select_reviewed_clip", side_effect=select) as selection, \
         patch("tools.youtube_daily._render_daily_stock_segment", side_effect=lambda **kwargs: kwargs['destination'].write_bytes(b'scene fixture')) as scene_render, \
         patch("tools.tech_history.subprocess.run", side_effect=export):
        result = render_episode(episode, "2026-09-28", tmp_path)
    assert selection.call_count == (6 if repair_scene is not None else 3)
    assert frame_review.call_count == (2 if repair_scene is not None else 1)
    assert scene_render.call_count == (4 if repair_scene is not None else 3)
    assert cover_extract.call_count == (2 if repair_scene is not None else 1)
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
    (30,36,True), (44,50,True), (53.8,59.8,True), (54.1,60.1,True), (73.8,79.8,True), (74.1,80.1,True),
    (24,26,False), (24,31,False)])
def test_reel_gate_preserves_full_narration_and_cards_at_any_duration(tmp_path, narration, total, passes):
    from tools.video_briefing import verify_media
    video = tmp_path / 'video.mp4'; video.write_bytes(b'fixture')
    report = {'placement': 'after_narration', 'narration_duration': narration,
        'start_seconds': narration + 2, 'series_card': {**outro_copy('Tech Origins'),
        'card_sha256': '0'*64, 'start_seconds': narration},
        'opening_cover': {'version': 'motion_title_v1', 'duration_seconds': 0.0,
            'start_seconds': 0, 'narration_starts_at': 0, 'cover_sha256': '1'*64},
        'opening_title': {'text': 'A factual opening title.', 'duration_seconds': 3.0},
        'opening_frame': {'version': 'motion_title_v1'}, 'series_frame': {'card_sha256': '0'*64},
        'card_sha256': '2'*64, 'final_frame': {'card_sha256': '2'*64}}
    info = {'format': {'duration': total}, 'streams': [
        {'codec_type': 'video', 'width': 1080, 'height': 1920}, {'codec_type': 'audio'}]}
    with patch('tools.video_briefing.subprocess.run', return_value=Mock(stdout=json.dumps(info))), \
         patch('tools.reel_credits.require_end_card'), patch('tools.reel_credits.require_final_frame'), \
         patch('tools.reel_credits.require_card_frame'), \
         patch('tools.reel_opening.require_title'), \
         patch('tools.video_briefing.assert_audible'):
        if passes:
            assert verify_media(video, 'ffmpeg', 'ffprobe', end_card=report)['duration'] == total
        else:
            with pytest.raises((ValueError, RuntimeError)):
                verify_media(video, 'ffmpeg', 'ffprobe', end_card=report)


@pytest.mark.parametrize('narration_seconds', [4, 44, pytest.param(6.08, id='mixed-colours-25fps')])
def test_real_export_holds_opening_and_ends_on_series_card(tmp_path, photo, narration_seconds):
    import shutil, subprocess
    from tools.reel_credits import apply_end_card, require_final_frame, decoded_final_frame, decoded_frame
    from tools.reel_visuals import render_photo_cover
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('ffmpeg required for actual MP4 verification')
    video = tmp_path / 'actual.mp4'
    from tools.video_briefing import write_captions
    subtitles = tmp_path / 'opening.ass'
    write_captions([{'text': 'FIRST', 'start': 0, 'end': .8},
                    {'text': 'SPOKEN', 'start': .8, 'end': 1.5},
                    {'text': 'WORDS', 'start': 1.5, 'end': 2.5}], subtitles,
                   post_style=True, story_layout=True)
    if narration_seconds == 6.08:
        # Real production concatenates 25fps stock clips with different colour
        # metadata. Stateful filters must not restart at that scene boundary.
        clips = []
        for i, (seconds, matrix) in enumerate([(2.44, 'smpte170m'), (3.64, 'bt709')]):
            clip = tmp_path / f'part_{i}.mp4'
            subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                'testsrc2=size=1080x1920:rate=25', '-t', str(seconds),
                '-vf', f'subtitles={subtitles}', '-c:v', 'libx264', '-preset', 'ultrafast',
                '-threads', '1', '-pix_fmt', 'yuv420p', '-colorspace', matrix, str(clip)], check=True)
            clips.append(clip)
        listing = tmp_path / 'clips.txt'
        listing.write_text(''.join(f"file '{clip}'\n" for clip in clips))
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(listing),
            '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=96000', '-t', str(narration_seconds),
            '-c:v', 'copy', '-c:a', 'aac', str(video)], check=True)
    else:
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=1080x1920:rate=30',
            '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000', '-t', str(narration_seconds), '-c:v', 'libx264',
            '-vf', f'subtitles={subtitles}', '-preset', 'ultrafast', '-threads', '1', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(video)], check=True)
    cover = render_photo_cover(photo, 'The first emoji brought pictures into messages.', {}, tmp_path / 'reel_cover.jpg',
        credit_on_end_card=True, story_layout=True, profile_title=True, factual_title=True)
    expected_first_caption = decoded_frame(video, ffmpeg, .2)
    report = apply_end_card(video, tmp_path, ['Historical source: Cambridge University'], ffmpeg, ffprobe,
                            series='Tech Origins', background_photo=photo, opening_cover=cover)
    assert report['series_card']['tagline'] == 'new story every day'
    assert report['series_card']['start_seconds'] == pytest.approx(narration_seconds, abs=.02)
    assert report['start_seconds'] == pytest.approx(narration_seconds + 2, abs=.02)
    assert report['series_frame']['passed']
    assert report['opening_cover']['duration_seconds'] == 0
    assert report['opening_cover']['narration_starts_at'] == 0
    from tools.reel_opening import require_title
    require_title(video, 'The first emoji brought pictures into messages.', tmp_path, ffmpeg)
    # The separate grid cover is not the first rendered frame.
    from PIL import ImageChops, ImageStat
    assert sum(ImageStat.Stat(ImageChops.difference(decoded_frame(video, ffmpeg, .2),
        Image.open(cover).convert('RGB'))).mean) / 3 > 8
    # The caption region survives in place under the upper title strip.
    assert sum(ImageStat.Stat(ImageChops.difference(decoded_frame(video, ffmpeg, .2).crop((0, 1050, 1080, 1600)),
        expected_first_caption.crop((0, 1050, 1080, 1600)))).mean) / 3 < 8
    import array, math
    raw = subprocess.run([ffmpeg, '-v', 'error', '-i', str(video), '-vn', '-ac', '1',
        '-ar', '8000', '-f', 'f32le', 'pipe:1'], check=True, capture_output=True).stdout
    samples = array.array('f', raw)
    def rms(start, end):
        section = samples[round(start * 8000):round(end * 8000)]
        return math.sqrt(sum(x*x for x in section) / len(section))
    assert rms(.05, .45) > .03  # Narration begins immediately with footage.
    assert rms(narration_seconds + .15, narration_seconds + 1) < .0001
    assert report['final_frame']['passed']
    assert (tmp_path / 'source_end_card.png').read_bytes() == (tmp_path / 'series_end_card.png').read_bytes()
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


def test_three_second_silent_cover_from_queued_media_remains_valid(tmp_path):
    from tools.tech_history_branding import opening_cover_report, opening_frame_time, require_cover_sequence
    cover = tmp_path / 'cover.jpg'
    cover.write_bytes(b'previous approved cover')
    opening = {**opening_cover_report(cover), 'version': 'silent_cover_intro_v4',
               'duration_seconds': 3.0, 'narration_starts_at': 3.0}
    report = {'opening_cover': opening, 'style': brand.VERSION, 'background_sha256': 'a' * 64,
              'series_card': {'background_sha256': 'a' * 64}}
    assert opening_frame_time(opening) == 2.9
    require_cover_sequence(report, cover)
