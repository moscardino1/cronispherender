import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from tools import brand
from tools.evening_render import digest, dump
from tools.news_card_plan import active, card_boundaries, reviewed_cards, scope, validate_cards
from tools.news_card_preview import preview
from tools.news_card_render import PARODY_LABEL, _parody
from tools.news_card_visuals import fact_rows, meme_digest, resolve_visuals, verify_visual
from tools.reel_speech import save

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


def test_unsupported_graphic_cannot_add_a_new_fact(tmp_path):
    script = load_script()
    card = script["cards"][0]
    rows = fact_rows(script, card, 0, False)
    verify_visual(script, card, 0, {"kind": "sourced_fact_graphic", "facts": rows}, tmp_path)
    rows.append({"label": "", "value": "Stereo sound at 400,000 watts.", "sentence_index": 0})
    with pytest.raises(ValueError, match="Unsupported or altered"):
        verify_visual(script, card, 0, {"kind": "sourced_fact_graphic", "facts": rows}, tmp_path)


def joke():
    return {"text": 'Player: "I brought headphones."\nCassette: "Same."\nStereo: "I heard you twice."',
            "source_id": "s0", "premise": "The cassette player works with headphones."}


def art(folder):
    painting = folder / "fixture.png"
    Image.new("RGB", (400, 320), "#7f9360").save(painting)
    return {
        "kind": "parody_art", "file": painting.name, "sha256": digest(painting),
        "title": "Mechanical fixture", "artist": "Fixture artist", "institution": "Fixture museum",
        "source_url": "https://example.com/work", "rights_url": "https://example.com/open-access",
        "license": "cc0", "mapping_reviewed": True, "visible_credit_required": False,
        "rationale": "The three fictional speakers point to the three synthetic areas.",
        "premise_sha256": meme_digest(joke()), "credit": "Artwork: Caption-only credit.",
        "speakers": [{"name": "Player", "position": "left", "point": [.25, .43]},
                     {"name": "Cassette", "position": "right", "point": [.75, .42]},
                     {"name": "Stereo", "position": "centre", "point": [.5, .48]}],
    }


@pytest.mark.parametrize("changes", [None, {"mapping_reviewed": False}, {"license": "restricted"},
                                     {"sha256": "wrong"}, {"premise_sha256": "other-story"},
                                     {"visible_credit_required": True}])
def test_unfit_or_missing_art_keeps_factual_span(tmp_path, changes):
    script = reviewed_cards(load_script(), joke(), {"meme_supported": True, "meme_issues": []})
    before = script["cards"][1]["sentence_indexes"]
    if changes is not None:
        dump(tmp_path / "cleared_visuals.json", {"1": {**art(tmp_path), **changes}})
    visuals = resolve_visuals(script, tmp_path)
    assert visuals[1]["kind"] == "sourced_fact_graphic"
    assert script["cards"][1]["sentence_indexes"] == before
    assert script["cards"][1]["text"] == joke()["premise"]


def test_reviewed_painting_rotates_and_tries_valid_alternative(tmp_path):
    script = reviewed_cards(load_script(), joke(), {"meme_supported": True, "meme_issues": []})
    first = art(tmp_path)
    path = tmp_path / "second.png"
    Image.new("RGB", (400, 320), "#c98860").save(path)
    second = {**first, "file": path.name, "sha256": digest(path), "title": "Second work"}
    dump(tmp_path / "cleared_visuals.json", {"1": [first, second]})
    selected = []
    for day in ("2026-12-10", "2026-12-11"):
        script["date"] = day
        selected.append(resolve_visuals(script, tmp_path)[1]["asset"]["file"])
    assert set(selected) == {first["file"], second["file"]}
    dump(tmp_path / "cleared_visuals.json", {"1": [first, {**second, "license": "restricted"}]})
    assert resolve_visuals(script, tmp_path)[1]["asset"] == first


def test_hot_uses_rotating_library_art_without_a_topic_match_or_custom_mapping(tmp_path):
    script = reviewed_cards(load_script(), joke(), {"meme_supported": True, "meme_issues": []})
    script.update(slot="hot", hot_layout="illustrated_v1", date="2026-12-10")
    first = resolve_visuals(script, tmp_path)[1]["asset"]
    script["date"] = "2026-12-11"
    second = resolve_visuals(script, tmp_path)[1]["asset"]
    assert second["library_id"] != first["library_id"]
    assert second["license"] in {"public_domain", "cc0"}
    assert "speakers" not in second and script["cards"][1]["text"] == joke()["text"]
    second["license"] = "restricted"
    from tools.news_card_visuals import ROOT
    with pytest.raises(ValueError, match="dated public-domain library"):
        verify_visual(script, script["cards"][1], 1, {"kind": "parody_art", "asset": second}, ROOT)


def test_caption_art_credit_does_not_affect_frame_pixels(tmp_path):
    asset = art(tmp_path)
    first, second = Image.new("RGB", (1080, 1920), "white"), Image.new("RGB", (1080, 1920), "white")
    _parody(first, tmp_path, asset, joke()["text"])
    _parody(second, tmp_path, {**asset, "credit": "Different below-the-reel credit"}, joke()["text"])
    assert first.tobytes() == second.tobytes()


@pytest.fixture
def saved(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING", "NEWS_CARDS_STYLE"):
        monkeypatch.delenv(key, raising=False)
    folder = tmp_path / "saved"
    folder.mkdir()
    script = reviewed_cards(load_script(), joke(), {"meme_supported": True, "meme_issues": []})
    audio = folder / "narration.wav"
    clip = folder / "cleared-subject.mp4"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=510:d=5",
                    "-c:a", "pcm_s16le", str(audio)], check=True)
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30:duration=1.4",
                    "-an", "-c:v", "libx264", "-threads", "1", str(clip)], check=True)
    words = json.loads((FIXTURE / "speech_timing.json").read_text())
    dump(folder / "script.json", script)
    dump(folder / "speech_timing.json", words)
    voice = brand.reel_voice()
    save(folder, script["narration"], f"edge/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2", audio, words)
    actual = {
        "kind": "cleared_subject_footage", "file": clip.name, "sha256": digest(clip),
        "story_title": script["title"], "subject": "cassette player", "source_id": "s0",
        "identity_quote": script["scenes"][0]["narration"], "source_url": "https://example.com/clip",
        "identity_url": "https://example.com/identity", "rights_url": "https://example.com/rights",
        "identity_reviewed": True, "literal_subject": True, "rights_reviewed": True,
        "license": "cc0", "visible_credit_required": False, "credit": "Footage: Mechanical fixture only.",
    }
    dump(folder / "cleared_visuals.json", {"0": actual, "1": art(folder),
                                          "2": {**actual, "literal_subject": False}})
    return folder, script, words


def test_saved_preview_renders_typed_plans_offline(saved, tmp_path, monkeypatch):
    folder, script, words = saved
    assert card_boundaries(script, words, 5) == [0, 1.25, 2.5, 3.75, 5]
    out = tmp_path / "white.mp4"
    subprocess.run([sys.executable, "-m", "tools.news_card_preview", "--folder", str(folder),
                    "--out", str(out)], check=True)
    plans = json.loads(out.with_suffix(".cards.json").read_text())
    assert [row["visual"]["kind"] for row in plans] == [
        "cleared_subject_footage", "parody_art", "sourced_fact_graphic", "sourced_fact_graphic"]
    assert plans[1]["parody_label"] == PARODY_LABEL and plans[1]["text"] == joke()["text"]
    assert plans[2]["reveals"]
    assert [(row["start"], row["end"]) for row in plans] == [(0, 1.25), (1.25, 2.5), (2.5, 3.75), (3.75, 5)]
    quality = json.loads(out.with_suffix(".quality.json").read_text())
    qa = json.loads(out.with_suffix(".qa.json").read_text())
    assert (quality["width"], quality["height"]) == (1080, 1920)
    assert quality["narration_duration"] == pytest.approx(5, abs=.05)
    assert qa["passed"] and qa["cover"]["passed"] and not qa["publication_authorized"]
    assert len(qa["moving_cards"]) == 3
    assert "Artwork: Caption-only credit." in out.with_suffix(".caption.txt").read_text()
    assert json.loads(out.with_suffix(".assets.json").read_text())[1]["sha256"] == digest(folder / "fixture.png")
    for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "PUBLISH_EVENING"):
        monkeypatch.setenv(key, "true")
        with pytest.raises(ValueError, match="local Tech Files preview"):
            preview(folder, tmp_path / "disallowed.mp4")
        monkeypatch.delenv(key)
    monkeypatch.setenv("YOUTUBE_TTS_VOICE", "en-US-WrongVoice")
    with pytest.raises(ValueError, match="voice"):
        preview(folder, tmp_path / "wrong-voice.mp4")
