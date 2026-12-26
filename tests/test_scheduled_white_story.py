from PIL import Image, ImageChops
import pytest

from tools import white_spoken, white_story, white_story_meme


def test_scheduled_news_and_explainer_lanes_select_white_presentation(monkeypatch):
    monkeypatch.setenv("SCHEDULED_WHITE_STORY", "1")
    for slot, edition in (("tech_files", "tech_files"), ("hot", "daily_news"),
                          ("news", "after_close"), ("news", "daily_news"), ("origins", "tech_backup")):
        assert white_story.scheduled(slot, edition, publish=True, override=False)
        assert not white_story.scheduled(slot, edition, publish=False, override=False)
        assert not white_story.scheduled(slot, edition, publish=True, override=True)
    assert not white_story.scheduled("tech_drawn", "tech_drawn", publish=True, override=False)
    monkeypatch.delenv("SCHEDULED_WHITE_STORY")
    assert not white_story.scheduled("hot", "daily_news", publish=True, override=False)


def test_illustration_is_selected_from_reviewed_passage_and_numbers_stay_grounded():
    script = {"date": "2026-12-14", "edition": "daily_news",
              "headline_claim": {"text": "Always-listening Watch audio stays in beta"},
              "scenes": [
                  {"narration": "The watch stays in beta."},
                  {"narration": "Live Rewind covers fifteen seconds.",
                   "evidence": [{"quote": "The always-listening audio feature stays in beta."}]},
                  {"narration": "Siri Recap summarizes conversations."},
                  {"narration": "There is no release date."}],
              "scene_timing": [{"start": n, "end": n + 4} for n in (0, 4, 8, 12)]}
    plan = white_story.plan_meme(script, 16)
    panels, art = white_story.story_panels(script, plan)
    assert len(panels) == 3
    assert panels[1][:2] == (4, 7)
    assert plan["angle"] == "privacy"
    assert art["id"] in {"eavesdropper", "met_744466"}
    assert art["license"] in {"cc0", "public_domain"}
    assert plan == white_story.plan_meme(script, 16)

    # Keep a full meme beat even when the last scene is much shorter.
    script["scene_timing"][-2]["end"] = script["scene_timing"][-1]["start"] = 15.1
    panels, _ = white_story.story_panels(script, white_story.plan_meme(script, 16))
    start, stop, _ = panels[-1]
    assert start == pytest.approx(13.3) and stop == 16
    assert start < script["scene_timing"][-1]["start"]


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


def test_illustrative_footage_badge_is_omitted_on_covers_and_hot_meme():
    title = "Apple delays Watch features"
    box = white_story.FOOTAGE_BADGE_BOX
    opening = white_story.headline_plate(title)
    cover = white_story.headline_plate(title, cover=True)
    drawn_cover = white_story.headline_plate(title, cover=True, drawn=True)
    drawn_opening = white_story.headline_plate(title, drawn=True)
    assert cover.crop(box).getchannel("A").getbbox() is None
    assert opening.crop(box).getchannel("A").getbbox()
    assert white_story.headline_plate(title, hot_meme=True).crop(box).getchannel("A").getbbox() is None
    assert drawn_cover.crop(box).tobytes() == drawn_opening.crop(box).tobytes()
    assert drawn_cover.crop(box).getchannel("A").getbbox()
    assert drawn_cover.crop(box).tobytes() != opening.crop(box).tobytes()


def test_hot_meme_omits_stock_still_badge_but_keeps_archive_labels_and_photo_credit():
    from tools.manual_reel_still import KIND

    stock = {"kind": KIND, "stock_context": "Illustrative photo", "stock_author": "Photographer",
             "stock_url": "https://example.com/photo", "stock_license_url": "https://example.com/license"}
    archive = {**stock, "stock_context": "Archive photo"}
    locked = {**stock, "locked_archive": "fixture"}
    footage = [{"kind": "video"}, stock, archive, locked]
    hot = {"one_button_hot": white_story.HOT_MEME}
    assert list(white_story.labeled_stills(hot, footage)) == [archive, locked]
    assert list(white_story.labeled_stills({}, footage)) == [stock, archive, locked]
    art = {"credit": "Painting", "source_url": "https://example.com/art"}
    assert white_story.visual_credits(art, [stock]) == [
        "Painting / https://example.com/art",
        "Photo: Photographer / https://example.com/photo / https://example.com/license",
    ]


def test_pixel_validation_catches_changed_title():
    box = white_story.HEADLINE_BOX
    plate = white_story.headline_plate("Apple delays Watch features", cover=True)
    frame = Image.alpha_composite(Image.new("RGBA", white_story.SIZE, "white"), plate)
    white_story.required_text_pixels(frame, plate, box)
    with pytest.raises(ValueError, match="pixels"):
        white_story.required_text_pixels(Image.new("RGB", white_story.SIZE, "white"), plate, box)


@pytest.mark.parametrize("slot,edition,title,angle", [
    ("tech_files", "tech_files", "OpenAI launches Skydive for macOS", "agent_launch"),
    ("hot", "daily_news", "Always-listening Watch audio stays in beta", "privacy"),
    ("news", "after_close", "Apple delays two Watch releases", "fallback"),
])
def test_scheduled_export_encodes_full_story_subtitles_and_follow(tmp_path, monkeypatch, slot, edition, title, angle):
    """Exercise the new scheduled layout against this runner's FFmpeg."""
    import shutil

    from tools.news_card_render import encoder
    from tools.reel_credits import decoded_frame
    from tools.video_briefing import verify_media

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe required")
    lines = [
        "Apple held back two releases.",
        "Live Rewind captures fifteen seconds.",
        "Siri Recap summarizes conversations.",
        "Both are still in beta.",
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
        "date": "2026-12-14", "edition": edition, "slot": slot,
        "headline_claim": {"text": title},
        "white_spoken": white_spoken.VERSION, "narration": " ".join(lines),
        "scenes": [{"narration": line, "evidence": [{"quote": "Two releases were delayed."}]}
                   for line in lines],
        "scene_timing": [{"start": 3 * i, "end": 3 * (i + 1)} for i in range(4)],
        "sources": [{"newsroom": "First", "url": "https://example.com/first", "published_at": "2026-12-14T16:00:00+00:00"},
                    {"newsroom": "Second", "url": "https://example.org/second", "published_at": "2026-12-14T17:00:00+00:00"}],
    }
    script["white_story_meme"] = white_story.plan_meme(script, seconds)
    assert script["white_story_meme"]["angle"] == angle
    stock = {"stock_author": "Fixture camera operator", "stock_license_url": "https://example.com/license"}
    end = white_story.finish(video, tmp_path, script, cover_frame, words, seconds, ffmpeg, footage=[stock])
    original = Image.open(cover_frame).convert("RGB")
    cover = Image.open(tmp_path / "reel_cover.jpg").convert("RGB")
    from PIL import ImageChops, ImageStat
    # JPEG re-encoding can introduce rounding noise. The photo behind the old
    # badge should otherwise be unchanged, while the real encoded reel keeps it.
    badge_box = white_story.FOOTAGE_BADGE_BOX
    difference = ImageChops.difference(original.crop(badge_box), cover.crop(badge_box))
    assert max(ImageStat.Stat(difference).mean) < 5
    white_story.required_text_pixels(decoded_frame(video, ffmpeg, .6), white_story.headline_plate(title), badge_box)
    script["visual_credits"] = end["caption_credits"]
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end, allow_white=True)
    report = white_story.validate_presentation(video, tmp_path, script,
        {**quality, "source_end_card": end, "white_words": words, "scene_visuals": [stock]}, ffmpeg)
    assert report["frames_checked"] == 360
    assert quality["duration"] == pytest.approx(14.5, abs=.05)
    art, _, _ = white_story_meme.asset_for(script["white_story_meme"]["art"], white_story.ROOT)
    assert end["caption_credits"] == [art["credit"] + " / " + art["source_url"],
                                      "Footage: Fixture camera operator / https://example.com/license"]
    if slot == "tech_files":
        omitted = {k: v for k, v in script.items() if k != "white_story_meme"}
        with pytest.raises(white_story_meme.MemeMissing, match="missing_or_changed_bound_meme_plan"):
            white_story.validate_presentation(video, tmp_path, omitted,
                {**quality, "source_end_card": end, "white_words": words, "scene_visuals": [stock]}, ffmpeg)

        from PIL import ImageDraw
        def erase_punchline(path, encoder, instant):
            frame = decoded_frame(path, encoder, instant)
            if seconds - 2.7 <= instant < seconds:
                x, y, right, bottom = white_story.MEME_COPY_BOX
                ImageDraw.Draw(frame).rectangle((x + 18, y + 18, right - 18, bottom - 18), fill=white_story.YELLOW)
            return frame

        monkeypatch.setattr(white_story, "decoded_frame", erase_punchline)
        with pytest.raises(white_story_meme.MemeMissing, match="punchline_pixels_differ"):
            white_story.validate_presentation(video, tmp_path, script,
                {**quality, "source_end_card": end, "white_words": words, "scene_visuals": [stock]}, ffmpeg)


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


def test_meme_rotation_covers_every_angle_and_each_line_fits():
    from datetime import date, timedelta

    headlines = {
        "privacy": "Eavesdropping complaint",
        "empire": "Antitrust hearing",
        "cope": "Server outage",
        "detention": "New account suspensions",
        "layoffs": "Tech layoffs",
        "chips_export": "New chip sanctions",
        "regulator": "Congress hearing",
        "safety": "A safety guardrail",
        "money": "Subscription price rises",
        "founder": "The CEO pitches a mission",
        "agent_launch": "Microsoft launches a new assistant",
        "fallback": "A change in the calendar",
    }
    for angle, headline in headlines.items():
        script = {"edition": "tech_files", "headline_claim": {"text": headline},
                  "scenes": [{"narration": headline}]}
        picks = []
        for advance in range(7):
            script["date"] = (date(2026, 12, 15) + timedelta(days=advance)).isoformat()
            pick = white_story.plan_meme(script, 20.0)
            assert pick["angle"] == angle
            assert pick == white_story.plan_meme(script, 20.0)
            white_story.meme_plate(pick)
            picks.append((pick["art"], pick["punchline"]))
        assert len({art for art, _ in picks}) >= 2
        assert all(a != b for a, b in zip(picks, picks[1:]))


def test_missing_meme_art_fails_closed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(white_story, "ROOT", tmp_path)
    script = {"date": "2026-12-15", "edition": "tech_files",
              "headline_claim": {"text": "OpenAI launches Skydive for macOS"},
              "scenes": [{"narration": "OpenAI announced desktop computer use."}]}
    with pytest.raises(white_story_meme.MemeMissing, match="unavailable_or_uncleared_art"):
        white_story.plan_meme(script, 45)
    assert "WHITE_STORY meme_missing reason=" in capsys.readouterr().out


def test_white_caption_keeps_reviewed_headline_source_and_art_credit():
    from tools.evening_render import build_caption

    script = {"date": "2026-12-15", "edition": "tech_files", "presentation": white_story.FORMAT,
              "headline_claim": {"text": "OpenAI launches Skydive for macOS."},
              "scenes": [{"narration": line} for line in (
                  "OpenAI released Skydive on macOS.", "It can control the open application.",
                  "The first release is restricted to eligible subscribers.", "It uses a live screen feed.")],
              "sources": [{"newsroom": "The Verge"}, {"newsroom": "TechCrunch"}],
              "why_it_matters": "The rollout gives browser extensions another competitor.",
              "question": "Would you use it?",
              "visual_credits": ["Public-domain artwork / https://example.com/art"]}
    caption = build_caption(script)
    assert caption.startswith(script["headline_claim"]["text"] + "\n\n")
    assert script["scenes"][0]["narration"] in caption
    assert script["visual_credits"][0] in caption
    assert caption.endswith("Source: The Verge; TechCrunch")


def synthesize_fixture_words(lines, folder, ffmpeg):
    """Generate dated smoke-test speech without depending on the live TTS service."""
    from array import array
    import shutil
    import subprocess
    import wave

    rate = 22050
    audio = folder / "fixture-voiced-narration.wav"
    word_audio = folder / "fixture-word.wav"
    output_frames = bytearray()
    timings = []
    for line in lines:
        for word in line.split():
            if voice := shutil.which("espeak-ng"):
                subprocess.run([voice, "-s", "160", "-w", word_audio, word], check=True, capture_output=True)
            else:
                spoken = folder / "fixture-word.aiff"
                subprocess.run(["say", "-o", spoken, word], check=True, capture_output=True)
                subprocess.run([ffmpeg, "-y", "-i", spoken, "-ac", "1", "-ar", str(rate),
                                "-c:a", "pcm_s16le", word_audio], check=True, capture_output=True)
            with wave.open(str(word_audio), "rb") as handle:
                assert handle.getparams()[:3] == (1, 2, rate)
                samples = array("h", handle.readframes(handle.getnframes()))
            audible = [i for i, sample in enumerate(samples) if abs(sample) > 40]
            assert audible, f"Fixture word produced no speech: {word}"
            start, stop = max(0, audible[0] - 120), min(len(samples), audible[-1] + 180)
            begin = len(output_frames) / (2 * rate)
            output_frames.extend(samples[start:stop].tobytes())
            timings.append({"text": word, "start": begin, "end": len(output_frames) / (2 * rate)})
            output_frames.extend(bytes(round(.10 * rate) * 2))
        output_frames.extend(bytes(round(.22 * rate) * 2))
    with wave.open(str(audio), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(output_frames)
    return audio, timings


@pytest.mark.parametrize("slot,edition,merge,manual,hot_meme,hot_still,diagnostic,photo_scene,editorial", [
    *((slot, edition, merge, manual, False, False, False, None, False) for manual in (False, True) for slot, edition, merge in (
        ("news", "tech_files", False), ("hot", "daily_news", True), ("news", "after_close", False))),
    pytest.param("hot", "daily_news", False, True, True, False, False, None, False, id="one-button-hot-meme"),
    pytest.param("hot", "daily_news", False, True, True, True, False, None, False, id="one-button-hot-photo"),
    pytest.param("hot", "daily_news", False, True, True, False, True, None, False, id="private-hot-diagnostic"),
    pytest.param("hot", "daily_news", False, True, True, False, False, 1, False, id="one-button-hot-scene-photo"),
    pytest.param("hot", "daily_news", False, True, True, False, False, None, True, id="fresh-hot-editorial"),
    pytest.param("hot", "daily_news", False, True, True, True, False, None, True, id="fresh-hot-editorial-photo"),
    pytest.param("hot", "daily_news", False, True, True, False, False, None, "v2", id="fresh-hot-editorial-v2"),
    pytest.param("hot", "daily_news", False, True, True, True, False, None, "v2", id="fresh-hot-editorial-v2-photo"),
    pytest.param("hot", "daily_news", False, True, True, False, False, None, "v2-new", id="fresh-hot-new-ending"),
])
def test_complete_white_render_uses_only_cleared_metadata(tmp_path, monkeypatch, capfd, slot, edition, merge, manual, hot_meme, hot_still, diagnostic, photo_scene, editorial):
    from datetime import datetime
    import json
    import os
    import shutil
    from unittest.mock import Mock

    from tools import evening_render, openrouter_client, tech_video_review, youtube_daily
    from tools.news_card_render import encoder

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe required")
    fixture = tmp_path / "stock-source.mp4"
    audio = tmp_path / "narration.wav"
    encoder(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=720x1280:r=25", "-t", "8",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-threads", 2, fixture)
    encoder(ffmpeg, "-f", "lavfi", "-i", "sine=f=440", "-t", "12.2", "-c:a", "pcm_s16le", audio)
    lines = ["OpenAI says Skydive controls computers on macOS.", "Two million users can try the desktop interface.",
             "The computer workflow starts with a command.", "Early access is limited to subscribers."]
    v2 = editorial in ("v2", "v2-new")
    new_ending = editorial == "v2-new"
    if editorial and not v2:
        lines[1] = "Up to 2 million users can try it."
    elif v2:
        lines[1] = "The keyboard lets users start the desktop workflow. The interface processes the command."
    words = [{"text": word, "start": i * 3 + .12 + j * .34, "end": i * 3 + .4 + j * .34}
             for i, line in enumerate(lines) for j, word in enumerate(line.split())]
    if v2:
        words = [{"text": word, "start": i * 3 + .10 + j * 2.7 / len(line.split()),
                  "end": i * 3 + .06 + (j+1) * 2.7 / len(line.split())}
                 for i, line in enumerate(lines) for j, word in enumerate(line.split())]
    from tools.publishing_window import TZ
    voice_fixture = manual and os.getenv("REEL_FIXTURE_VOICE") == "1"
    day = datetime.now(TZ).date().isoformat() if voice_fixture or diagnostic else "2026-12-16"
    report = {"id": "a", "newsroom": "Fixture Outlet", "url": "https://example.org/report",
              "text": " ".join(lines), "published_at": day + "T14:00:00+00:00"}
    script = {"date": day, "edition": edition, "slot": slot, "version": "fixture",
              "presentation": white_story.FORMAT, "title": lines[0], "narration": " ".join(lines),
              "sources": [report], "fact_review": {"supported": True},
              "why_it_matters": "The release adds a new way to interact with a Mac.",
              "question": "Would you try it?",
              "scenes": [{"narration": line, "visual_query": "Skydive desktop feature",
                          "evidence": [{"source_id": "a", "quote": line}]} for line in lines]}

    def stock(asset, title):
        slug = title.replace(" ", "-")
        return {"provider": "pexels", "remote_id": str(asset), "title": f"{title} {asset}",
                "source_url": f"https://www.pexels.com/video/{slug}-{asset}/",
                "video_url": f"https://videos.pexels.com/video-files/{asset}/{asset}.mp4",
                "duration": 8, "author": "Synthetic fixture operator", "license": "Pexels License",
                "license_url": "https://www.pexels.com/license/", "context": "Illustrative footage"}

    clips = [stock(1, "a skydiver using laptop on an airplane"), stock(2, "laptop on table"),
             *(stock(asset, "operator using a laptop with keyboard") for asset in range(3, 7))]
    monkeypatch.setenv("VIDEO_PROVIDERS", "pexels")
    monkeypatch.setenv("PEXELS_API_KEY", "fixture")
    monkeypatch.setenv("YOUTUBE_FFMPEG_THREADS", "2")
    if voice_fixture:
        audio, words = synthesize_fixture_words(lines, tmp_path, ffmpeg)
    monkeypatch.setattr(evening_render, "cache_narration", lambda *args: (audio, words))
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *args, **kwargs: clips)
    def download(url, path):
        if not hot_meme:
            return shutil.copyfile(fixture, path)
        asset = int(url.split("/")[-1].split(".")[0])
        encoder(ffmpeg, "-i", fixture, "-vf", f"hue=h={asset * 40}", "-c:v", "libx264",
                "-preset", "ultrafast", "-threads", 2, path)
        return path

    monkeypatch.setattr(youtube_daily, "_download_stock_video", download)
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda *args: set())
    monkeypatch.setattr(youtube_daily, "_record_stock_video_use", lambda *args: None)
    monkeypatch.setattr(openrouter_client, "review_json", image_api := Mock(
        side_effect=AssertionError("The slot must not call an image reviewer")))
    if merge or hot_still or photo_scene is not None:
        from tools.white_footage import FootageMetadataNoMatch
        select = tech_video_review.select_reviewed_clip

        def exhausted_one_scene(story, scene, folder, stock, index, seconds, used, **options):
            if index == (photo_scene if photo_scene is not None else 0 if manual or hot_still else 2):
                raise FootageMetadataNoMatch(index)
            return select(story, scene, folder, stock, index, seconds, used, **options)

        monkeypatch.setattr(tech_video_review, "select_reviewed_clip", exhausted_one_scene)
    if hot_meme or (merge and manual):
        from tools import reel_visuals
        from tools.evening_render import digest
        from tools.reel_credits import decoded_frame

        still = tmp_path / "fixture-still.jpg"
        decoded_frame(fixture, ffmpeg, .6).save(still)

        second = tmp_path / "fixture-cover.jpg"
        if hot_still or photo_scene is not None:
            frame = decoded_frame(fixture, ffmpeg, 2.2)
            frame.transpose(0).save(second)

        def approved_still(story, *args, **kwargs):
            query, anchors = story.visual_queries[0]
            photo, asset = (second, 7) if kwargs.get("exclude_urls") else (still, 6)
            return photo, {"provider": "Pexels", "source_url": f"https://www.pexels.com/photo/laptop-photo-{asset}/",
                "url": f"https://images.pexels.com/photos/{asset}/photo.jpg", "author": "Fixture camera operator",
                "license": "Pexels License", "license_url": reel_visuals.PEXELS_LICENSE,
                "context": "Illustrative photo", "description": " ".join(anchors), "query": query,
                "sha256": digest(photo)}

        monkeypatch.setattr(reel_visuals, "ensure_story_photo", approved_still)
    if manual:
        from tools.manual_reel import VERSION
        from tools.reel_cover_colors import VERSION as COVER_VERSION
        from tools.publishing_window import slot_for

        color = {"daily_news": "pink", "after_close": "yellow", "tech_files": "green"}[edition]
        script.update(manual_reel=VERSION, white_story_meme_hold=white_story.EXTENDED_MEME_HOLD,
                      delivery_queue_id=f"{day}-{slot_for(edition, slot)}",
                      rotating_photo_card={"version": COVER_VERSION, "color": color})
    if hot_meme:
        script["one_button_hot"] = white_story.HOT_MEME
    if editorial:
        from tools import hot_editorial
        script[hot_editorial.FIELD] = hot_editorial.CURRENT if v2 else hot_editorial.VERSION
        if v2:
            script["scenes"][0]["headline"] = "Laptop control"
            script["scenes"][1]["headline"] = "Desktop keyboard controls"
            if new_ending:
                script["fresh_hot_ending"] = hot_editorial.ENDING
                from tools import nautico_music
                script["fresh_hot_music"] = nautico_music.SINGLE_VERSION
    if diagnostic:
        from hashlib import sha256
        from zipfile import ZipFile
        from tools import evening_script, hot_export_diagnostic, nautico_music as nau, one_button_hot
        from tools.publishing_window import TZ
        from tools.evening_script import VERSION

        kit = tmp_path / "fixture-kit.zip"
        tracks = {}
        with ZipFile(kit, "w") as archive:
            for tone, name in enumerate(nau.TRACKS, 51):
                bed = tmp_path / f"{name}.wav"
                encoder(ffmpeg, "-f", "lavfi", "-i", f"sine=f={tone}", "-t", "19", "-c:a", "pcm_s16le", bed)
                tracks[name] = {"start": .1, "end": 18.5, "sha256": sha256(bed.read_bytes()).hexdigest()}
                archive.write(bed, bed.name)
            archive.writestr(nau.MANIFEST, json.dumps({"tracks": tracks, "version": nau.VERSION}))
        monkeypatch.setattr(one_button_hot, "KIT_SHA", sha256(kit.read_bytes()).hexdigest())
        monkeypatch.setenv("CRONISPHERE_NAUTICO_KIT_PATH", str(kit))
        ident = "private-hot-diagnostic-ffmpeg-fixture"
        monkeypatch.setenv("GITHUB_RUN_ID", ident)
        from datetime import timedelta
        stamp = (datetime.now(TZ) - timedelta(minutes=1)).isoformat()
        lines_in_sources = ["The OpenAI Skydive software controls Apple laptop computers running macOS.",
                           "The manufacturer says two million people can use the desktop interface.",
                           "Users start the new computer workflow by entering a text command.",
                           "Only subscribers are eligible for the early access release."]
        reports = [{"id": f"shared-{i}", "edition": edition, "newsroom": outlet, "publisher": outlet,
                    "url": f"https://{host}/openai-skydive-laptop-controls", "title": title,
                    "author": "Synthetic fixture", "published_at": stamp,
                    "text": " ".join(lines_in_sources) + " The software controls the Apple laptop keyboard interface." * 15}
                   for i, (host, outlet, title) in enumerate([
                       ("www.theverge.com", "The Verge", "OpenAI Skydive brings controls to Apple laptop computers"),
                       ("arstechnica.com", "Ars Technica", "OpenAI Skydive software controls macOS laptop computers"),
                   ])]
        script.update(version=VERSION, pilot=False, cover_query="laptop keyboard operator",
                      caption="The software changes how subscribers interact with their computers.", sources=reports,
                      fact_review={key: True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant")})
        for i, (scene, role) in enumerate(zip(script["scenes"], ("hook", "development", "explanation", "takeaway"))):
            scene.update(role=role, headline=("Laptop control", "Desktop access", "Text input", "Early access")[i],
                         evidence=[{"source_id": reports[i % 2]["id"], "quote": lines_in_sources[i]}])
        def draft(sources, day, *args, **kw):
            return evening_script.validate_draft(script, sources, day)

        monkeypatch.setattr(evening_script, "build_script", draft)
        from tools import daily_news_sources
        def collect(*args, pair_validator, **kwargs):
            assert pair_validator(reports)
            return reports
        monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
        from pathlib import Path
        import requests
        def no_network(*args, **kwargs):
            raise AssertionError("The private FFmpeg fixture tried to access the network")
        monkeypatch.setattr(requests.sessions.Session, "request", no_network)
        import socket
        monkeypatch.setattr(socket.socket, "connect", no_network)
        real_verify = hot_export_diagnostic.verify_local
        inspected = []
        def validate(folder, day, run_id):
            result = real_verify(folder, day, run_id)
            from tools.reel_credits import decoded_frame
            for position in (1.2, 6.8):
                decoded_frame(folder / "evening-briefing.mp4", ffmpeg, position).resize((324, 576)).save(tmp_path / f"fixture-{position}.png")
            shutil.copyfile(folder / "reel_cover.jpg", tmp_path / "fixture-cover-check.jpg")
            inspected.append(Path(folder))
            return result
        monkeypatch.setattr(hot_export_diagnostic, "verify_local", validate)
        snapshot = {"as_of": stamp, "recent_colors": ["pink"], "last_track": "HIL V", "previous_meme_art": [],
                    "history": [{"title": "A new tidal turbine", "narration": "A tidal test started.", "urls": []}]}
        assert hot_export_diagnostic.run(snapshot, ident)["export_passed"] is True
        assert len(inspected) == 1 and not inspected[0].exists()
        return
    quality = evening_render.render(
        script, tmp_path, music_kit=nautico_music.single_source().read_bytes() if new_ending else None)
    if manual:
        from tools.manual_photo_card import GRID_CROP, PALETTE
        from tools.manual_reel import require_format
        from tools.nautico_music import MISSING
        from PIL import ImageColor

        require_format({"script": script, "quality": quality})
        if new_ending:
            assert quality["nautico_music"]["version"] == nautico_music.SINGLE_VERSION
        else:
            assert quality["nautico_music"] == MISSING
        meme_frames = script["white_story_meme"]["end_frame"] - script["white_story_meme"]["start_frame"]
        if editorial:
            assert (meme_frames == (90 if new_ending else 75)) if v2 else (42 <= meme_frames <= 71)
        else:
            assert meme_frames == 141
        with Image.open(tmp_path / "reel_cover.jpg") as cover:
            corner = cover.crop(GRID_CROP).getpixel((15, 15))
            if v2:
                from tools.hot_editorial import GRID_SAFE, LIME
                assert GRID_CROP[1] < GRID_SAFE[1] < GRID_SAFE[3] < GRID_CROP[3]
                lime_bar = cover.convert('RGB').getpixel((GRID_SAFE[0]+5, GRID_SAFE[1]+6))
                assert max(abs(a - b) for a, b in zip(lime_bar, ImageColor.getrgb(LIME))) <= 10
            else:
                assert max(abs(a - b) for a, b in zip(corner, ImageColor.getrgb(PALETTE[color]))) <= 4
    proof = json.loads((tmp_path / "prepublish_qa.json").read_text())
    assert quality["passed"] and proof["passed"]
    expected_assets = ["3", "4", "5", "6"][:4 - int(merge or hot_still or photo_scene is not None) - int(bool(editorial))]
    assert [item["asset_id"] for item in proof["footage_metadata_reviews"]] == expected_assets
    if not (merge and manual):
        assert "using" in proof["footage_metadata_reviews"][0]["matched_terms"]
    assert script["narration"] == " ".join(lines)
    if not v2:
        assert len(white_story.story_panels(script, script["white_story_meme"])[0]) == 3  # Headline, number, parody.
    if hot_meme:
        from tools.reel_credits import decoded_frame

        assert script["white_story_meme"]["style"] == white_story.HOT_MEME
        assert [visual["kind"] for visual in quality["scene_visuals"]] == (
            ["credited_still" if hot_still else "video", "source_explainer_card", "video", "video"] if editorial else
            ["credited_still", "video", "video", "video"] if hot_still else
            ["video", "credited_still", "video", "video"] if photo_scene is not None else ["video"] * 4)
        if editorial:
            from tools import hot_editorial
            hot_editorial.require_complete_video(tmp_path / "evening-briefing.mp4", quality["source_end_card"]["narration_duration"], script)
            assert proof["white_caption_verification"]["frames_checked"] == round(30 * quality["source_end_card"]["narration_duration"])
            assert (tmp_path / "source_explainer_1.png").is_file()
            with pytest.raises(ValueError, match="source-bound card"):
                hot_editorial.require_number_cards(script, [quality["scene_visuals"][0], *quality["scene_visuals"][2:]])
        if hot_still:
            from tools.hot_photo_opener import FILENAME, verify_pixels
            assert digest(tmp_path / FILENAME) != digest(tmp_path / "cover_footage_frame.jpg")
            with pytest.raises(ValueError, match="differs from its licensed photo"):
                verify_pixels(tmp_path / "cover_footage_frame.jpg", tmp_path / "evening-briefing.mp4", ffmpeg)
        if v2 and not hot_still:
            assert "hot_cover_photo" not in script
            frame = quality["brand"]["cover_relevance"]
            review = quality["scene_visuals"][0]["visual_review"]
            assert frame["media_sha256"] == review["media_sha256"]
            assert {k: frame[k] for k in ("frame_sha256", "at_seconds")} in review["frames"]
        else:
            assert script["hot_cover_photo"]["photo"]["sha256"] == digest(tmp_path / "cover_footage_frame.jpg")
        assert white_story.font(48, role="punchline").getname() == ("Instrument Serif", "Italic")
        tail_at = quality["source_end_card"]["start_seconds"]
        frames = [decoded_frame(tmp_path / "evening-briefing.mp4", ffmpeg, tail_at + delta).crop((0, 0, 1080, 480))
                  for delta in (.2, 1.9)]
        if v2:
            assert not any(hot_editorial.number(line) for line in lines)
            assert hot_editorial.required_card_indices(script) == {1}
            assert 'Desktop keyboard controls' in script["white_story_meme"]["punchline"]
            assert ImageChops.difference(*frames).resize((1, 1)).getpixel((0, 0)) == (0, 0, 0)
            timing = script["white_story_meme"]
            assert timing["start_frame"] == round(30 * quality["source_end_card"]["narration_duration"])
            if new_ending:
                assert quality["source_end_card"]["duration_seconds"] == 6
                assert timing["end_frame"] - timing["start_frame"] == 90
            from tools import scheduled_photo_card
            cover_source = tmp_path / "cover_footage_frame.jpg"
            cover_source.write_bytes(cover_source.read_bytes() + b"tampered")
            visual = script.get("hot_cover_photo", quality["scene_visuals"][0])
            with pytest.raises(ValueError, match="Rotating cover bytes"):
                scheduled_photo_card.validate(tmp_path, script, quality, visual)
        else:
            assert frames[0].tobytes() != frames[1].tobytes()
    if merge and manual:
        assert quality["source_end_card"]["white_follow"]["series"] == "Hot News"
        assert f"[Hot News: {day}]" in (tmp_path / "caption.txt").read_text()
        assert quality["scene_visuals"][0]["kind"] == "credited_still"
        assert any(credit.startswith("Photo: Fixture camera operator") for credit in script["visual_credits"])
    if merge and not manual:
        assert script["white_shot_repair"] == {"failed": 2, "anchor": 1}
        assert proof["footage_metadata_reviews"][1]["covered_beat"]["asset_id"] == "4"
        assert len(script["scene_timing"]) == 4
    logs = capfd.readouterr().out
    (tmp_path / "footage-review.log").write_text(logs)
    assert logs.count('"accepted": true') == (3 if merge and manual or hot_still or photo_scene is not None else 4) - int(bool(editorial))
    assert '"reason": "conflicting_metadata"' in logs
    assert '"reason": "missing_desktop_subject_or_workflow"' in logs
    assert "FOOTAGE_REVIEW_ATTEMPT" not in logs
    image_api.assert_not_called()


def test_editorial_v2_requires_exact_source_and_preserves_v1_number_only():
    from tools import hot_editorial
    source = {'id': 'verified', 'newsroom': 'Fixture Outlet', 'text': 'The pedal controls a circuit.'}
    intro = {'headline': 'An unusual instrument', 'narration': 'This is a guitar.'}
    beat = {'headline': 'The pedal circuit', 'narration': source['text'],
            'evidence': [{'source_id': source['id'], 'quote': source['text']}]}
    script = {'scenes': [intro, beat], 'sources': [source], 'narration': 'This is a guitar. ' + source['text'],
              'one_button_hot': white_story.HOT_MEME, hot_editorial.FIELD: hot_editorial.CURRENT}
    assert hot_editorial.required_card_indices(script) == {1}
    assert 'The pedal circuit' in hot_editorial.story_punchline(script, 'fallback', 'Guitar has entered the group chat.')
    beat['evidence'][0]['quote'] = 'A different quote.'
    with pytest.raises(ValueError, match='source-bound explanatory beat'):
        hot_editorial.required_card_indices(script)
    script[hot_editorial.FIELD] = hot_editorial.VERSION
    assert not hot_editorial.required_card_indices(script)
