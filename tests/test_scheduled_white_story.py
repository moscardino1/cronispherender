from PIL import Image
import pytest

from tools import white_spoken, white_story, white_story_meme


def test_index_joke_is_bound_to_the_reviewed_market_beat():
    earlier = "The chip sector led a rally on Wall Street."
    last = "Nvidia's move mattered because AI chip companies now carry more weight in the index."
    evidence = {"quote": "Their stock prices have more weight on the S&P 500 and other indexes."}
    script = {"date": "2026-12-16", "edition": "after_close", "headline_claim": {"text": earlier},
              "scenes": [{"narration": earlier, "evidence": [evidence]},
                         {"narration": earlier + " " + last, "evidence": [evidence]}],
              "narration": " ".join([earlier, earlier, last])}
    plan = white_story_meme.narrated_bundle(script, white_story.ROOT)
    assert (plan["angle"], plan["art"], plan["punchline"]) == (
        "index_concentration", "met_371002", "GROUP PROJECT: CHIP STOCKS.")
    assert plan["beat"]["sentence"] == last
    assert last not in white_story_meme.spoken_script(script, plan)["narration"]
    assert script["scenes"][-1]["narration"].endswith(last)
    script["scenes"][-1]["evidence"] = [{"quote": "The companies export semiconductors."}]
    assert white_story_meme.narrated_bundle(script, white_story.ROOT)["angle"] != "index_concentration"


def test_narrated_containment_uses_exact_armor_asset_without_focal_crop():
    asset, path, digest = white_story_meme.asset_for("met_35952", white_story.ROOT)
    with Image.open(path) as original:
        image, fit = white_story.contain_meme_art(original)
        assert abs(image.width / image.height - original.width / original.height) < .003
    plate, rendered = white_story.meme_plate({"version": white_story_meme.NARRATED, "art": asset["id"],
        "art_sha256": digest, "punchline": "GROUP PROJECT: CHIP STOCKS.", "art_fit": list(fit)})
    assert rendered["credit"] == asset["credit"]
    assert plate.crop(fit).convert("RGB").tobytes() == image.tobytes()


def test_first_silent_parody_frame_has_an_opaque_empty_rail(tmp_path):
    import shutil
    from PIL import ImageColor
    from tools.news_card_render import encoder
    from tools.reel_credits import decoded_frame

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required")
    video = tmp_path / "light-background.mp4"
    encoder(ffmpeg, "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30", "-f", "lavfi", "-i", "anullsrc",
            "-t", "2.4", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", video)
    words = [{"text": "Body.", "start": 0, "end": .2}, {"text": "Parody.", "start": 1.4, "end": 1.7}]
    script = {"narration": "Body.", "white_spoken": white_spoken.VERSION, "white_story_meme": {
        "version": white_story_meme.NARRATED, "spoken_text": "Parody.", "start_frame": 36,
        "spoken_end_frame": 51, "body_word_count": 1}}
    white_spoken.burn(video, script, words, 2.4, ffmpeg, plate_renderer=white_story.caption_plate)
    x, y = white_spoken.RAIL[:2]
    point = (x + 12, y + 12)
    assert min(decoded_frame(video, ffmpeg, 35 / 30).getpixel(point)) > 240
    ink = ImageColor.getrgb(white_story.INK)
    for frame in (36, 37, 41, 51):
        rgb = decoded_frame(video, ffmpeg, frame / 30).getpixel(point)
        assert max(abs(actual - expected) for actual, expected in zip(rgb, ink)) < 5


@pytest.mark.parametrize("size,orientation", [((960, 240), 1), ((240, 960), 1), ((960, 240), 6)])
def test_narrated_art_preserves_all_four_edges_in_encoded_portrait(tmp_path, monkeypatch, size, orientation):
    import shutil
    from PIL import ImageDraw
    from tools.news_card_render import encoder
    from tools.reel_credits import decoded_frame

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required")
    art = Image.new("RGB", size, "#666666")
    w, h = size
    colors = [(225, 35, 35), (30, 215, 35), (35, 40, 225), (230, 215, 20)]
    for box, rgb in zip([(0, 0, 38, 38), (w-39, 0, w-1, 38), (w-39, h-39, w-1, h-1), (0, h-39, 38, h-1)], colors):
        ImageDraw.Draw(art).rectangle(box, fill=rgb)
    exif = art.getexif()
    exif[274] = orientation
    asset = tmp_path / "edge-art.jpg"
    art.save(asset, exif=exif, quality=100)
    monkeypatch.setattr(white_story_meme, "asset_for", lambda *_: ({}, asset, "fixture"))
    with Image.open(asset) as source:
        _, fit = white_story.contain_meme_art(source)
    plate, _ = white_story.meme_plate({"version": white_story_meme.NARRATED, "art": "fixture", "art_sha256": "fixture",
                                       "punchline": "GROUP PROJECT: CHIP STOCKS.", "art_fit": list(fit)})
    png = tmp_path / "panel.png"
    Image.alpha_composite(Image.new("RGBA", white_story.SIZE, white_story.INK), plate).convert("RGB").save(png)
    video = tmp_path / "panel.mp4"
    encoder(ffmpeg, "-loop", "1", "-i", png, "-t", "0.35", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", video)
    frame = decoded_frame(video, ffmpeg, .15)
    assert frame.size == (1080, 1920)
    left, top, right, bottom = fit
    expected_ratio = w / h if orientation == 1 else h / w
    assert abs((right-left) / (bottom-top) - expected_ratio) < .02
    coordinates = [(left+9, top+9), (right-10, top+9), (right-10, bottom-10), (left+9, bottom-10)]
    if orientation == 6:
        colors = colors[-1:] + colors[:-1]
    for point, rgb in zip(coordinates, colors):
        assert max(abs(a-b) for a, b in zip(frame.getpixel(point), rgb)) < 18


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
    end = white_story.finish(video, tmp_path, script, cover_frame, words, seconds, ffmpeg)
    script["visual_credits"] = end["caption_credits"]
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end, allow_white=True)
    report = white_story.validate_presentation(video, tmp_path, script,
        {**quality, "source_end_card": end, "white_words": words}, ffmpeg)
    assert report["frames_checked"] == 360
    assert quality["duration"] == pytest.approx(14.5, abs=.05)
    art, _, _ = white_story_meme.asset_for(script["white_story_meme"]["art"], white_story.ROOT)
    assert end["caption_credits"] == [art["credit"] + " / " + art["source_url"]]
    if slot == "tech_files":
        omitted = {k: v for k, v in script.items() if k != "white_story_meme"}
        with pytest.raises(white_story_meme.MemeMissing, match="missing_or_changed_bound_meme_plan"):
            white_story.validate_presentation(video, tmp_path, omitted,
                {**quality, "source_end_card": end, "white_words": words}, ffmpeg)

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
                {**quality, "source_end_card": end, "white_words": words}, ffmpeg)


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


@pytest.mark.parametrize("slot,edition,merge", [
    ("news", "tech_files", False), ("hot", "daily_news", True), ("news", "after_close", False),
])
def test_complete_white_render_uses_only_cleared_metadata(tmp_path, monkeypatch, capfd, slot, edition, merge):
    import json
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
    speed = {"tech_files": .28, "daily_news": .34, "after_close": .39}[edition]
    lines = ["OpenAI says Skydive controls computers on macOS.", "Two million users can try the desktop interface.",
             "The computer workflow starts with a command.", "Early access is limited to subscribers."]
    words = [{"text": word, "start": i * 3 + .12 + j * .34, "end": i * 3 + .4 + j * .34}
             for i, line in enumerate(lines) for j, word in enumerate(line.split())]
    day = "2026-12-16"
    report = {"id": "a", "newsroom": "Fixture Outlet", "url": "https://example.org/report",
              "text": " ".join(lines), "published_at": day + "T14:00:00+00:00"}
    script = {"date": day, "edition": edition, "slot": slot, "version": "fixture",
              "white_meme_version": white_story_meme.NARRATED,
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
    def narration(speech, *_):
        line = speech["scenes"][-1]["narration"]
        tail = [{"text": word, "start": 12.25 + i * speed, "end": 12.25 + (i + .85) * speed}
                for i, word in enumerate(line.split())]
        encoder(ffmpeg, "-f", "lavfi", "-i", "sine=f=440", "-af",
                f"volume=0:enable='between(t,{words[-1]['end']},12.2)',"
                f"atrim=end={tail[-1]['end']},apad=pad_dur=0.2", "-c:a", "pcm_s16le", audio)
        return audio, [*words, *tail]

    monkeypatch.setattr(evening_render, "cache_narration", speech_synthesis := Mock(side_effect=narration))
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *args, **kwargs: clips)
    monkeypatch.setattr(youtube_daily, "_download_stock_video", lambda url, path: shutil.copyfile(fixture, path))
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda *args: set())
    monkeypatch.setattr(youtube_daily, "_record_stock_video_use", lambda *args: None)
    monkeypatch.setattr(openrouter_client, "review_json", image_api := Mock(
        side_effect=AssertionError("The slot must not call an image reviewer")))
    if merge:
        from tools.white_footage import FootageMetadataNoMatch
        select = tech_video_review.select_reviewed_clip

        def exhausted_one_scene(story, scene, folder, stock, index, seconds, used):
            if index == 2:
                raise FootageMetadataNoMatch(index)
            return select(story, scene, folder, stock, index, seconds, used)

        monkeypatch.setattr(tech_video_review, "select_reviewed_clip", exhausted_one_scene)
    quality = evening_render.render(script, tmp_path)
    proof = json.loads((tmp_path / "prepublish_qa.json").read_text())
    assert quality["passed"] and proof["passed"]
    assert [item["asset_id"] for item in proof["footage_metadata_reviews"]] == (
        ["3", "4", "5"] if merge else ["3", "4", "5", "6"])
    assert "using" in proof["footage_metadata_reviews"][0]["matched_terms"]
    assert script["narration"] == " ".join(lines)
    speech_synthesis.assert_called_once()
    plan = script["white_story_meme"]
    assert plan["version"] == white_story_meme.NARRATED
    assert plan["end_frame"] - plan["spoken_end_frame"] == 21
    assert plan["start_frame"] <= plan["spoken_start_frame"] < plan["spoken_end_frame"]
    assert len(white_story.story_panels(script, script["white_story_meme"])[0]) == 3  # Headline, number, parody.
    if merge:
        assert script["white_shot_repair"] == {"failed": 2, "anchor": 1}
        assert proof["footage_metadata_reviews"][1]["covered_beat"]["asset_id"] == "4"
        assert len(script["scene_timing"]) == 4
    logs = capfd.readouterr().out
    (tmp_path / "footage-review.log").write_text(logs)
    assert logs.count('"accepted": true') == 4
    assert '"reason": "conflicting_metadata"' in logs
    assert '"reason": "missing_desktop_subject_or_workflow"' in logs
    assert "FOOTAGE_REVIEW_ATTEMPT" not in logs
    image_api.assert_not_called()
