from copy import deepcopy
from unittest.mock import AsyncMock, Mock, patch

import pytest

from tools.reel_script import build_spoken_script, validate_draft
from tools.youtube_daily import DailyStory, _instagram_reel_caption, _prepare_daily_narration, _write_daily_video_subtitles


def fixture():
    stories = [
        DailyStory("market_open", "United States jobs and interest rates",
            "The United States jobs report could affect rate expectations, currencies and borrowing costs. Investors can watch bond yields.",
            [], "2026-09-27T15:00:00+00:00", source_label="News source one"),
        DailyStory("ai_lunch", "Australia questions AI companies",
            "Australia is conducting an inquiry into AI businesses. Proposed regulation could raise compliance costs, but recommendations are not new laws.",
            [], "2026-09-27T16:00:00+00:00", source_label="News source two"),
    ]
    text = [
        "Your next loan could depend on what the jobs report reveals. Stronger hiring can make another rate increase more likely, which can raise borrowing costs and move currencies. That isn't a forecast: the important comparison is the actual report against what markets already expect. Watch the reaction in bond yields, not just the headline number.",
        "Australia wants answers from AI bosses about how their businesses operate. An inquiry isn't a new law, so it doesn't automatically change what those companies can do. The practical question is whether proposals become rules that raise compliance costs. Watch the recommendations and companies' responses before assuming their business models will change.",
    ]
    draft = {"parts": [{"story_indices": [i], "cover_text": topic, "narration": text[i],
                         "evidence": [{"story_index": i, "evidence_id": "0"}]}
                        for i, topic in enumerate(["Jobs and borrowing costs", "Australia questions AI bosses"])]}
    return stories, draft


def test_cover_and_caption_name_all_spoken_topics():
    from tools.reel_hook import story_cover_spec
    stories, draft = fixture()
    script = validate_draft(draft, stories)
    assert script["version"] == "spoken_v3"
    assert script["cover_topics"] == [p["cover_text"] for p in draft["parts"]]
    cover = story_cover_spec(script, stories)
    caption = _instagram_reel_caption(script, "2026-09-27")
    for subject in ("Jobs", "Australia"):
        assert subject in cover["headline"] and subject in caption
    assert all(s["preserve_narration"] for s in script["segments"])


@pytest.mark.parametrize("fault", ["copied", "missing_source", "invented_number", "bad_ending", "long_hook", "bad_evidence", "no_stake"])
def test_spoken_draft_gates(fault):
    stories, draft = fixture()
    part = draft["parts"][0]
    if fault == "copied":
        part["narration"] = stories[0].caption
    elif fault == "missing_source":
        draft["parts"].pop()
    elif fault == "invented_number":
        part["narration"] += " Rates rise 99 percent."
    elif fault == "bad_ending":
        part["narration"] += " Will the upcoming U.S."
    elif fault == "long_hook":
        part["narration"] = "The first sentence is far too long to serve as the requested concise useful opening hook. " + part["narration"]
    elif fault == "no_stake":
        part["narration"] = "An official made an announcement today. " + part["narration"].split(". ", 1)[1]
    else:
        part["evidence"][0]["evidence_id"] = "made-up"
    with pytest.raises(ValueError):
        validate_draft(draft, stories)


def test_script_requires_both_fact_and_editorial_review(monkeypatch):
    stories, draft = fixture()
    monkeypatch.setenv("YOUTUBE_SCRIPT_MODEL", "openrouter/free")
    approved = {"supported": True, "natural_spoken": True, "hook_has_viewer_stake": True, "cover_matches": True, "issues": []}
    with patch("tools.openrouter_client.generate_json", side_effect=[draft, approved]):
        script = build_spoken_script(stories, "2026-09-27")
    assert script["fact_review"] == approved
    with patch("tools.openrouter_client.generate_json", side_effect=[deepcopy(draft), {**approved, "supported": False}] * 4):
        with pytest.raises(RuntimeError, match="fallback disabled"):
            build_spoken_script(stories, "2026-09-27")


def test_rejects_paid_models_and_previous_day_before_generation(monkeypatch):
    stories, _ = fixture()
    with patch("tools.openrouter_client.generate_json") as generate:
        monkeypatch.setenv("YOUTUBE_SCRIPT_MODEL", "paid-model")
        with pytest.raises(RuntimeError, match="free-only"):
            build_spoken_script(stories, "2026-09-27")
        monkeypatch.setenv("YOUTUBE_SCRIPT_MODEL", "openrouter/free")
        with pytest.raises(ValueError, match="Eastern"):
            build_spoken_script(stories, "2026-09-28")
    generate.assert_not_called()


def test_reviewed_script_overflow_never_removes_ending(tmp_path):
    text = "The report matters. Watch the reaction."
    words = [{"text": w, "start": i * .2, "end": (i + 1) * .2} for i, w in enumerate(text.split())]
    with patch("tools.video_briefing.synthesize", new=AsyncMock(return_value=words)) as speak, \
         patch("tools.youtube_daily._media_duration", return_value=61), \
         patch("tools.youtube_daily._speed_up_audio") as accelerate:
        with pytest.raises(RuntimeError, match="never remove its ending"):
            _prepare_daily_narration(text, 60, 1.1, tmp_path / "a.mp3", tmp_path / "b.mp3", "ffmpeg", "ffprobe", preserve_script=True)
    speak.assert_called_once()
    assert speak.call_args.args[0] == text
    assert speak.call_args.kwargs["rate"] == "+0%"
    accelerate.assert_not_called()


def test_subtitles_require_complete_actual_speech_metadata(tmp_path):
    path = tmp_path / "captions.ass"
    with pytest.raises(ValueError, match="timestamps"):
        _write_daily_video_subtitles(path, "The report matters.", 4)
    with pytest.raises(ValueError, match="complete script"):
        _write_daily_video_subtitles(path, "The report matters.", 4,
                                     words=[{"text": "The", "start": .6, "end": .8}])


def test_new_audio_preflight_blocks_before_stock_download(tmp_path):
    from tools.youtube_daily import _render_stock_daily_short
    stories, draft = fixture()
    script = validate_draft(draft, stories)
    script["date"] = "2026-09-27"
    revised = deepcopy(script)
    with patch("tools.youtube_daily._prepare_daily_narration", return_value=("complete.", 35, [])), \
         patch("tools.reel_script.build_spoken_script", return_value=revised), \
         patch("tools.youtube_daily._prepare_story_footage") as footage:
        with pytest.raises(RuntimeError, match="45–60"):
            _render_stock_daily_short(stories, script, tmp_path, "ffmpeg", "ffprobe")
    footage.assert_not_called()


def test_measured_rewrite_preserves_complete_reviewed_passages(tmp_path):
    from tools.reel_script import prepare_spoken_audio
    stories, draft = fixture()
    script = validate_draft(draft, stories)
    script["date"] = "2026-09-27"
    revised = deepcopy(script)
    with patch("tools.youtube_daily._prepare_daily_narration", side_effect=[("first", 32, []), ("second", 32, []),
                ("revised first", 26, []), ("revised second", 27, [])]), \
         patch("tools.reel_script.build_spoken_script", return_value=revised) as rewrite:
        prepared = prepare_spoken_audio(stories, script, tmp_path, "ffmpeg", "ffprobe")
    assert sum(seconds for _, seconds, _ in prepared) == 53
    assert rewrite.call_args.kwargs["max_words"] < len(script["narration"].split())
    assert script["credits_placement"] == "end_card"


def test_new_writer_is_wired_without_legacy_recycled_copy(monkeypatch):
    from tools.youtube_daily import build_daily_script
    monkeypatch.setenv("YOUTUBE_SPOKEN_SCRIPT_ENABLED", "true")
    with patch("tools.reel_script.build_spoken_script", return_value={"version": "spoken_v3"}) as writer, \
         patch("tools.youtube_daily._build_legacy_daily_script") as legacy:
        assert build_daily_script([Mock()], "2026-09-27")["version"] == "spoken_v3"
    writer.assert_called_once()
    legacy.assert_not_called()
