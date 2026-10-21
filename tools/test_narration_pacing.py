import subprocess
import wave
from unittest.mock import patch

import pytest

from tools.narration_pacing import punctuated_words, apply_syntax_pauses
from tools.video_briefing import write_captions, normalized


def test_punctuation_and_context_pauses_survive_provider_word_boundaries(tmp_path):
    text = "In 1996, Bluetooth was temporary. Then the name stayed."
    scenes = [{"narration": "In 1996, Bluetooth was temporary."}, {"narration": "Then the name stayed."}]
    raw = [{"text": normalized(word), "start": i * .3, "end": i * .3 + .2}
           for i, word in enumerate(text.split())]
    words = punctuated_words(text, raw, scenes)
    assert " ".join(w["text"] for w in words) == text
    assert words[1]["pause_after"] == .16
    assert words[4]["pause_after"] == .48
    path = tmp_path / "captions.ass"
    write_captions(words, path, post_style=True)
    lines = [line.split(",", 9)[-1] for line in path.read_text().splitlines() if line.startswith("Dialogue:")]
    assert lines[0] == "In 1996,"
    assert lines[1] == "Bluetooth was temporary."
    assert " ".join(lines) == text


def test_decimal_and_split_hyphen_are_not_sentence_breaks():
    text = "Just 3.75 megabytes in a short-range device."
    tokens = ["Just", "3", "75", "megabytes", "in", "a", "short", "range", "device"]
    words = punctuated_words(text, [{"text": t, "start": i * .3, "end": i * .3 + .2}
                                    for i, t in enumerate(tokens)], [{"narration": text}])
    assert words[1]["text"] == "3.75" and words[1]["pause_after"] == 0
    assert words[5]["text"] == "short-range" and words[5]["pause_after"] == 0
    assert " ".join(w["text"] for w in words) == text
    with pytest.raises(ValueError, match="complete script"):
        punctuated_words(text, [{"text": "Just"}], [])


def test_punctuation_only_speech_markers_do_not_reject_complete_narration():
    text = "GPT-6.1 agents stopped."
    tokens = ["", "GPT", "-", "6", ".", "1", " ", "agents", "stopped", "."]
    raw = [{"text": token, "start": i * .2, "end": i * .2 + .1} for i, token in enumerate(tokens)]
    result = punctuated_words(text, raw, [{"narration": text}])
    assert [w["text"] for w in result] == ["GPT-6.1", "agents", "stopped."]
    assert result[0]["start"] == raw[1]["start"]
    assert result[0]["end"] == raw[5]["end"]
    assert result[1]["start"] == raw[7]["start"]
    assert result[-1]["end"] == raw[8]["end"]
    with pytest.raises(ValueError, match="complete script"):
        punctuated_words(text, [raw[0], raw[1], raw[-1]], [{"narration": text}])


def test_pauses_preserve_samples_and_shift_timestamps_without_acceleration(tmp_path):
    audio, target = tmp_path / "speech.mp3", tmp_path / "paced.wav"
    samples = b"\x01\x02" * 1000
    def decode(command, **kwargs):
        with wave.open(command[-1], "wb") as source:
            source.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
            source.writeframes(samples)
    words = [{"text": "First.", "start": 0., "end": .2, "pause_after": .4},
             {"text": "Second.", "start": .3, "end": .5, "pause_after": .32}]
    with patch.object(subprocess, "run", side_effect=decode):
        result = apply_syntax_pauses(audio, words, target, "ffmpeg")
    with wave.open(str(target), "rb") as output:
        data = output.readframes(output.getnframes())
    assert data == samples[:500] + b"\0" * 600 + samples[500:]
    assert result[1]["start"] == pytest.approx(.6)
    assert result[1]["end"] == pytest.approx(.8)
    assert not target.with_suffix(".source.wav").exists()


def test_captions_break_at_audible_gaps(tmp_path):
    path = tmp_path / "captions.ass"
    words = [{"text": "Useful", "start": 0., "end": .2},
             {"text": "invention", "start": .6, "end": .9}]
    write_captions(words, path, post_style=True)
    lines = [line for line in path.read_text().splitlines() if line.startswith("Dialogue:")]
    assert len(lines) == 2
