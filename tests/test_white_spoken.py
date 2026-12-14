"""White-only burned captions and reviewed parody fallback, offline."""
import shutil
import subprocess

import pytest
from PIL import Image

from tools import white_spoken, white_story_edit
from tools.news_card_plan import reviewed_cards


@pytest.fixture
def sample():
    script = {"white_spoken": white_spoken.VERSION, "narration": "A useful test. Then a result."}
    words = [{"text": word, "start": t, "end": t + .25} for word, t in zip(
        script["narration"].split(), (.12, .42, .73, 1.11, 1.40, 1.68)
    )]
    return script, words


def render_plain(path, *, short_video=False):
    trim = ["-vf", "trim=end_frame=65"] if short_video else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xf8faff:s=1080x1920:r=30:d=2.2",
                    "-f", "lavfi", "-i", "sine=frequency=440:d=2.2",
                    *trim, "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   check=True, capture_output=True)


@pytest.mark.parametrize("short_video", [False, True])
def test_encoded_cues_cannot_be_replaced_by_metadata_or_different_audio_text(tmp_path, sample, short_video):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    script, words = sample
    path = tmp_path / "video.mp4"
    render_plain(path, short_video=short_video)
    quality = {"narration_duration": 2.2}
    with pytest.raises(ValueError, match="burned-in White caption|decode the complete body"):
        white_spoken.verify(path, script, words, quality, "ffmpeg")
    white_spoken.burn(path, script, words, 2.2, "ffmpeg")
    outcome = white_spoken.verify(path, script, words, quality, "ffmpeg")
    assert outcome["cues"] == 2 and outcome["frames_checked"] == 66
    with pytest.raises(ValueError, match="complete reviewed speech"):
        white_spoken.verify(path, script, words[1:], quality, "ffmpeg")
    frame = Image.new("RGB", (1080, 1920), "red")
    clean = white_spoken.clean_cover_frame(frame)
    assert clean.getpixel(white_spoken.RAIL[:2]) == (248, 250, 255)
    assert clean.getpixel((0, 0)) == (255, 0, 0)
    revised = dict(script, narration="A sudden fog. Then a result.")
    amended = [{**word, "text": text} for word, text in zip(words, revised["narration"].split())]
    with pytest.raises(ValueError, match="substituted or mistimed"):
        white_spoken.verify(path, revised, amended, quality, "ffmpeg")
    revised = dict(script, narration="A useful zest. Then a result.")
    amended = [{**word, "text": value} for word, value in zip(words, revised["narration"].split())]
    with pytest.raises(ValueError, match="substituted or mistimed"):
        white_spoken.verify(path, revised, amended, quality, "ffmpeg")
    late_words = [{**word, "start": word["start"] + .14, "end": word["end"] + .14} for word in words]
    with pytest.raises(ValueError, match="substituted or mistimed"):
        white_spoken.verify(path, script, late_words, quality, "ffmpeg")


@pytest.mark.parametrize("slot", ["hot", "tech_files"])
def test_one_reviewed_premise_and_unsafe_joke_fallback(slot):
    argument = {"source_id": "s1", "quote": "The display needs manual adjustment during outages."}
    scenes = [{"narration": sentence, "headline": "Manual display reset", "evidence": [argument]} for sentence in (
        "A small screen measures humidity.", "A manual reset brings readings back.",
        "A backup sensor keeps working.", "Readers can compare the two measurements."
    )]
    script = {"slot": slot, "scenes": scenes, "sources": [{"id": "s1", "text": argument["quote"]}],
              "narration": " ".join(scene["narration"] for scene in scenes)}
    proposal = white_story_edit.candidate(script)
    assert proposal["premise"] == argument["quote"]
    white_story_edit.plan_meme(script)
    white_story_edit.finish_meme(script, [])
    assert script["white_meme"] == {"attempts": 1, "proposal": proposal, "review": "rejected",
                                    "reason": "independent_review_unavailable", "shown": False}
    unsafe = {**proposal, "text": 'Builder: "The display is down."\nMemo: "Kill them."\nAuditor: "BAD IDEA."'}
    reviewed_cards(script, unsafe, {"meme_supported": True, "meme_issues": []})
    white_story_edit.plan_meme(script)
    white_story_edit.finish_meme(script, [])
    assert script["white_meme"]["reason"] == "unsafe_or_attributed_dialogue"
    assert all(card["kind"] != "meme" for card in script["cards"])


def test_reveal_count_is_bounded_and_tied_to_spoken_claim(sample):
    script, words = sample
    visual = {"facts": [{"sentence_index": 1, "label": "", "value": "Then a result."}]}
    assert white_story_edit.reveals(script, visual, words, {"start": 0, "end": 2.2}) == [
        {"sentence_index": 1, "at": words[3]["start"]}
    ]
    assert white_story_edit.reveals(script, visual, words, {"start": 0, "end": 1.25}) == []



def test_static_middle_fails_on_the_encoded_export(tmp_path, monkeypatch):
    from tests import test_hot_white_canary as fixture
    from tools import hot_white_canary as hot

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
        monkeypatch.delenv(key, raising=False)
    saved = tmp_path / "input"
    script = fixture.saved_inputs(saved)
    fixture.cleared_fixture(saved, script)
    with pytest.raises(ValueError, match="timed factual reveal after the opening"):
        hot.prepare(saved, tmp_path / "export", fixture.NOW, synthetic=True)


def test_policy_attestation_is_exact_and_dated():
    from tools.news_card_visuals import meme_digest

    proposal = {"source_id": "1", "premise": "The demo has a manual reset button.", "text": "fictional"}
    record = {"date": "2026-12-13", "decision": "allowed", "proposal_sha256": meme_digest(proposal),
              "official_references": sorted(white_story_edit.POLICY_REFERENCES), "reviewer": "Fixture Reviewer"}
    script = {"date": record["date"], "white_meme_policy": record}
    assert white_story_edit.policy_attested(script, proposal)
    assert not white_story_edit.policy_attested(script, {**proposal, "text": "different"})
    assert not white_story_edit.policy_attested({**script, "date": "2026-12-14"}, proposal)



def test_short_headline_falls_back_without_rewriting_reviewed_speech(tmp_path):
    from tests.test_hot_white_canary import DAY, NOW, LINES, saved_inputs
    from tools import hot_white_canary as hot
    from tools.post_contract import news_headline

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    script = saved_inputs(tmp_path / "saved")
    script["title"] = "Northstar recalls its pocket weather station."
    narration = script["narration"]
    script["hot_headline_review_sha256"] = hot.headline_review_binding(script, news_headline(script))
    assert hot.prepare_headline(script, DAY, NOW)["text"] == LINES[0]
    assert script["narration"] == narration
    script["fact_review"]["coherent"] = False
    with pytest.raises(ValueError, match="independent factual review"):
        hot.prepare_headline(script, DAY, NOW)



def test_hot_provenance_accepts_only_subtractive_format_fallbacks(tmp_path):
    from tools.hot_white_staging import require_reviewed_copy
    from tools.post_contract import news_headline
    from tests.test_hot_white_canary import saved_inputs

    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    original = saved_inputs(tmp_path / "saved")
    original["card_meme_review"] = {"supported": True, "proposal": {"text": "Reviewed private joke"}}
    fallback = {**original, "white_spoken": white_spoken.VERSION, "cover_headline_version": None,
                "headline_claim": news_headline({**original, "cover_headline_version": None}),
                "card_meme_review": None, "white_meme": {"shown": False, "reason": "art_not_cleared"}}
    require_reviewed_copy(original, fallback)
    with pytest.raises(ValueError, match="headline differs"):
        require_reviewed_copy(original, {**fallback, "headline_claim": {"text": "Fresh copy"}})
    with pytest.raises(ValueError, match="parody differs"):
        require_reviewed_copy(original, {**fallback, "card_meme_review": {"supported": True}})
    with pytest.raises(ValueError, match="story differs"):
        require_reviewed_copy(original, {**fallback, "narration": "New spoken copy."})
