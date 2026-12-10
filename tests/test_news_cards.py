import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from tools import brand
from tools.evening_render import digest, dump, footage_scene_plan
from tools.news_card_plan import active, card_boundaries, reviewed_cards, scope, validate_cards
from tools.news_card_preview import preview
from tools.reel_speech import save
from tools.tech_video_editor import digest as scene_digest, policy_digest
from tools.video_briefing import align_scenes

FIXTURE = Path(__file__).parent / "fixtures" / "news_cards"


def load_script():
    return json.loads((FIXTURE / "script.json").read_text())


def test_card_schema_rejects_gaps_and_unspoken_claims():
    script = load_script()
    assert len(validate_cards(script)) == 4
    script["cards"][1]["text"] = "This player costs two million dollars."
    with pytest.raises(ValueError, match="bound narration"):
        validate_cards(script)
    script["cards"][1]["sentence_indexes"] = [2]
    with pytest.raises(ValueError, match="once, in order"):
        validate_cards(script)


def test_one_story_gate_is_local_and_rejects_mixed_scene(monkeypatch):
    from tools.evening_script import validate_draft

    monkeypatch.setenv("NEWS_CARDS", "1")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    lead = {"title": "Xiaomi 18 matches the Pro cameras", "text": "Xiaomi unveiled the 18 phone in China.",
            "edition": "tech_files"}
    corroboration = {"title": "Xiaomi 18 launches in China with Pro cameras", "text": "The Xiaomi 18 was released.",
                     "edition": "tech_files"}
    unrelated = {"title": "Google unveils Intelligent Eyewear", "text": "Google previewed glasses.",
                 "edition": "tech_files"}
    other_model = {"title": "Xiaomi 17 launches with a new camera", "text": "Xiaomi announced a different phone.",
                   "edition": "tech_files"}
    chosen, excluded = scope([lead, corroboration, unrelated, other_model])
    assert chosen == (lead, corroboration)
    assert excluded == (unrelated, other_model)
    draft = {"title": "Xiaomi unveils its new handset.", "scenes": [
        {"narration": "Xiaomi unveiled its newest handset."},
        {"narration": "Google also unveiled Intelligent Eyewear."},
        {"narration": "The main camera kept the same sensor."},
        {"narration": "The new phone is available in China."},
    ]}
    with pytest.raises(ValueError, match="second development.*Google"):
        validate_draft(draft, [lead, corroboration, unrelated], "2026-12-10", local_cards=True)
    assert active("tech_files", pilot=True)
    assert not active("tech_files")
    assert not active("daily_news", pilot=True)
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    assert not active("tech_files", pilot=True)
    monkeypatch.delenv("PUBLISH_EVENING")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    assert not active("tech_files", pilot=True)


def test_unsupported_or_rejected_meme_is_replaced_by_spoken_copy():
    script = load_script()
    words = "The cassette player works with headphones."
    joke = {"text": 'Player: "I brought headphones."\nCassette: "Same."\nStereo: "I heard you twice."',
            "source_id": "s0", "premise": words}
    good = {"meme_supported": True, "meme_issues": []}
    assert reviewed_cards(script, joke, good)["cards"][1]["kind"] == "meme"
    assert reviewed_cards(script, joke, {"meme_supported": False})["cards"][1]["text"] == words
    assert reviewed_cards(script, {**joke, "premise": "This supposed report is entirely invented."}, good)["cards"][1]["kind"] != "meme"


@pytest.fixture
def saved(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING", "NEWS_CARDS_STYLE"):
        monkeypatch.delenv(key, raising=False)
    folder = tmp_path / "saved"
    stock = folder / "stock"
    stock.mkdir(parents=True)
    script = load_script()
    audio = folder / "narration.wav"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=510:d=5",
                    "-c:a", "pcm_s16le", str(audio)], check=True)
    words = json.loads((FIXTURE / "speech_timing.json").read_text())
    dump(folder / "script.json", script)
    dump(folder / "speech_timing.json", words)
    voice = brand.reel_voice()
    save(folder, script["narration"], f"edge/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2", audio, words)
    for index, scene in enumerate(align_scenes(script, words, 5.0)):
        path = stock / f"clip_{index:02d}.mp4"
        if index == 0:
            subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=160x120:rate=20:duration=1.3", "-an", "-c:v", "libx264",
                            "-threads", "1", str(path)], check=True)
        else:
            shutil.copy2(stock / "clip_00.mp4", path)
        _, visual = footage_scene_plan(script, scene, index)
        dump(path.with_suffix(".json"), {
            "stock_provider": "pexels", "stock_url": f"https://www.pexels.com/video/{index + 1}/",
            "stock_author": "Generated for mechanical QA", "stock_license": "Pexels License",
            "stock_license_url": "https://www.pexels.com/license/",
        })
        times = [.15, .65, 1.15]
        dump(path.with_suffix(".review.json"), {
            "media_sha256": digest(path), "scene_sha256": scene_digest(visual),
            "policy_sha256": policy_digest(), "frame_models": ["mechanical-test"], "frames": [{"at_seconds": t} for t in times],
            "verdict": {"scene": index, "score": 5, "subject_visible": True, "contradiction": False,
                        "synthetic_or_still": False, "text_readable": True,
                        "evidence": [{"at_seconds": t, "observation": "Synthetic motion fixture for tests",
                                      "subject_box": [0, 0, 1, 1]} for t in times]},
        })
    return folder, script, words


def _encoded_audio(path):
    audio = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c:a", "copy",
                                     "-f", "adts", "-"])
    assert audio
    return hashlib.sha256(audio).hexdigest()


def test_saved_preview_renders_both_styles_and_preserves_the_audio(saved, tmp_path, monkeypatch):
    folder, script, words = saved
    assert card_boundaries(script, words, 5) == [0, 1.25, 2.5, 3.75, 5]
    original = script["cards"][1]
    original.update(kind="meme", text='Player: "Surprise warranty."\nStereo: "Same."\nTape: "Free product."')
    dump(folder / "script.json", script)
    plain, tabloid = [tmp_path / f"{style}.mp4" for style in ("plain", "tabloid")]
    preview(folder, plain)
    subprocess.run([sys.executable, "-m", "tools.news_card_preview", "--folder", str(folder),
                    "--style", "tabloid", "--out", str(tabloid)], check=True)
    assert _encoded_audio(plain) == _encoded_audio(tabloid)
    assert plain.read_bytes() != tabloid.read_bytes()
    plans = [json.loads(out.with_suffix(".cards.json").read_text()) for out in (plain, tabloid)]
    assert all(card["kind"] != "meme" and not card["painting"] for card in plans[0])
    assert all(card["painting"]["license"] in {"public_domain", "cc0"}
               and card["painting"]["role"] == "decoration" for card in plans[1])
    for a, b in zip(*plans):
        assert {k: v for k, v in a.items() if k not in {"painting", "motion_box"}} == {k: v for k, v in b.items() if k not in {"painting", "motion_box"}}
    for out in (plain, tabloid):
        quality = json.loads(out.with_suffix(".quality.json").read_text())
        assert (quality["width"], quality["height"]) == (1080, 1920)
        assert quality["narration_duration"] == pytest.approx(5, abs=.05)
        qa = json.loads(out.with_suffix(".qa.json").read_text())
        assert qa["passed"] and not qa["publication_authorized"]
    monkeypatch.setenv("YOUTUBE_TTS_VOICE", "en-US-WrongVoice")
    with pytest.raises(ValueError, match="voice"):
        preview(folder, tmp_path / "wrong-voice.mp4")
