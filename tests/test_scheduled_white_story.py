from PIL import Image
import pytest

from tools import white_spoken, white_story


def test_only_three_scheduled_lanes_can_select_new_presentation(monkeypatch):
    monkeypatch.setenv("SCHEDULED_WHITE_STORY", "1")
    for slot, edition in (("tech_files", "tech_files"), ("hot", "daily_news"),
                          ("news", "after_close"), ("news", "daily_news")):
        assert white_story.scheduled(slot, edition, publish=True, override=False)
        assert not white_story.scheduled(slot, edition, publish=False, override=False)
        assert not white_story.scheduled(slot, edition, publish=True, override=True)
    assert not white_story.scheduled("origins", "tech_backup", publish=True, override=False)
    assert not white_story.scheduled("tech_drawn", "tech_drawn", publish=True, override=False)
    monkeypatch.delenv("SCHEDULED_WHITE_STORY")
    assert not white_story.scheduled("hot", "daily_news", publish=True, override=False)


def test_illustration_is_selected_from_reviewed_passage_and_numbers_stay_grounded():
    script = {"date": "2026-12-14", "edition": "daily_news",
              "headline_claim": {"text": "Two Watch features stay in beta"},
              "scenes": [
                  {"narration": "The watch stays in beta."},
                  {"narration": "Live Rewind covers fifteen seconds.",
                   "evidence": [{"quote": "The always-listening audio feature stays in beta."}]},
                  {"narration": "Siri Recap summarizes conversations."},
                  {"narration": "There is no release date."}],
              "scene_timing": [{"start": n, "end": n + 4} for n in (0, 4, 8, 12)]}
    panels, meme = white_story.story_panels(script, 16)
    assert len(panels) == 3
    assert panels[1][0:2] == (4, 7)
    assert meme[0]["path"].endswith("eavesdropper.jpg")
    assert "public domain" in meme[0]["credit"]
    script["scenes"][1]["evidence"] = []
    factual, omitted = white_story.story_panels(script, 16)
    assert len(factual) == 2
    assert omitted is None


def test_both_kinds_of_caption_are_rgba_to_preserve_ffmpeg_clock():
    empty = white_story.caption_plate()
    cue = white_story.caption_plate("Does your entire dinner table get a settings menu?")
    assert empty.mode == cue.mode == "RGBA"
    assert empty.size == cue.size == white_spoken.SIZE
    assert empty.getbbox() is None
    assert cue.getchannel("A").getextrema() == (255, 255)


def test_white_follow_keeps_ink_on_full_screen_moving_background():
    image = white_story.follow_plate("After the Close", ["The Verge", "TechCrunch"])
    assert image.size == (1080, 1920)
    assert image.getpixel((22, 1500))[3] == 151
    assert image.getpixel((90, 1100))[3] == 255


def test_pixel_validation_catches_changed_title():
    box = white_story.HEADLINE_BOX
    plate = white_story.headline_plate("Apple delays Watch features", cover=True)
    frame = Image.alpha_composite(Image.new("RGBA", white_story.SIZE, "white"), plate)
    white_story.required_text_pixels(frame, plate, box)
    with pytest.raises(ValueError, match="pixels"):
        white_story.required_text_pixels(Image.new("RGB", white_story.SIZE, "white"), plate, box)


def test_scheduled_export_encodes_full_story_subtitles_and_follow(tmp_path):
    """Exercise the new scheduled layout against this runner's FFmpeg."""
    import shutil

    from tools.news_card_render import encoder
    from tools.reel_credits import decoded_frame
    from tools.video_briefing import verify_media

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe required")
    lines = [
        "Apple held back two features.",
        "Live Rewind captures fifteen seconds.",
        "Siri Recap summarizes conversations.",
        "Both features are still in beta.",
    ]
    seconds = 12.0
    words = [{"text": word, "start": 3 * i + .12 + j * .35, "end": 3 * i + .4 + j * .35}
             for i, line in enumerate(lines) for j, word in enumerate(line.split())]
    video = tmp_path / "evening-briefing.mp4"
    encoder(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=25", "-f", "lavfi", "-i", "sine=f=440",
            "-t", seconds, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-threads", 2,
            "-c:a", "aac", video)
    cover_frame = tmp_path / "reviewed-frame.jpg"
    decoded_frame(video, ffmpeg, .6).save(cover_frame)
    script = {
        "date": "2026-12-14", "edition": "daily_news", "slot": "hot",
        "headline_claim": {"text": "Apple delays two Watch listening features"},
        "white_spoken": white_spoken.VERSION, "narration": " ".join(lines),
        "scenes": [{"narration": line, "evidence": [{"quote": "Two always-listening features were delayed."}]}
                   for line in lines],
        "scene_timing": [{"start": 3 * i, "end": 3 * (i + 1)} for i in range(4)],
        "sources": [{"newsroom": "First", "url": "https://example.com/first", "published_at": "2026-12-14T16:00:00+00:00"},
                    {"newsroom": "Second", "url": "https://example.org/second", "published_at": "2026-12-14T17:00:00+00:00"}],
    }
    end = white_story.finish(video, tmp_path, script, cover_frame, words, seconds, ffmpeg)
    script["visual_credits"] = end["caption_credits"]
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end, allow_white=True)
    report = white_story.validate_presentation(video, tmp_path, script,
        {**quality, "source_end_card": end, "white_words": words}, ffmpeg)
    assert report["frames_checked"] == 360
    assert quality["duration"] == pytest.approx(14.5, abs=.05)
    assert end["caption_credits"]  # The matched, labeled painting was encoded.


def test_proper_noun_is_not_an_aviation_subject_for_desktop_software():
    from tools.evening_render import footage_scene_plan
    from tools.tech_video_review import known_subject_mismatch

    script = {"title": "OpenAI launches Skydive for macOS",
              "narration": "Skydive controls your computer on macOS.",
              "date": "2026-12-15"}
    for query in ("Skydive available Pro users", "SkyJump agent", "OpenAI Skydive desktop feature"):
        scene = {"visual_query": query, "narration": "The feature is available to eligible subscribers."}
        story, planned = footage_scene_plan(script, scene, 3)
        assert "MacBook" in story.visual_queries[0][0]
        assert all("skydive" not in alternative.casefold() for alternative, _ in story.visual_queries)
        assert known_subject_mismatch(planned, {"stock_title": "people getting off a small plane",
            "visual_review": {"verdict": {"evidence": [{"observation": "Skydivers in parachute harnesses"}]}}})
        assert not known_subject_mismatch(planned, {"stock_title": "Hands controlling a MacBook"})


def test_white_story_normalizes_nonbreaking_hyphen_and_refuses_missing_glyphs():
    assert white_story.display_text("computer‑control – 15‑second") == "computer-control - 15-second"
    for font_mode in ({"cover": True}, {"bold": False}, {}):
        assert white_story.display_text("computer‑control", **font_mode) == "computer-control"
        with pytest.raises(ValueError, match=r"U\+10FFFF"):
            white_story.display_text(chr(0x10FFFF), **font_mode)
    cover = white_story.headline_plate("macOS computer‑control", cover=True)
    caption = white_story.caption_plate("macOS computer‑control")
    assert cover.tobytes() == white_story.headline_plate("macOS computer-control", cover=True).tobytes()
    assert caption.tobytes() == white_story.caption_plate("macOS computer-control").tobytes()
