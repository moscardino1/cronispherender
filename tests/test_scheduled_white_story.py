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
