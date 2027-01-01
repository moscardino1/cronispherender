"""Bounded voice calls and local Hot narration repairs."""

import asyncio
from unittest.mock import Mock

import edge_tts
import pytest

from tools import evening_script, one_button_hot, video_briefing


def test_hanging_edge_tts_stream_times_out_three_times(monkeypatch, tmp_path, capsys):
    calls = []

    class HangingCommunicate:
        def __init__(self, *_args, **_kwargs):
            calls.append(1)

        async def stream(self):
            await asyncio.Event().wait()
            yield {"type": "audio", "data": b"never"}

    async def no_delay(_seconds):
        return None

    monkeypatch.setattr(edge_tts, "Communicate", HangingCommunicate)
    monkeypatch.setattr(video_briefing, "EDGE_TTS_ATTEMPT_TIMEOUT", 0.01)
    monkeypatch.setattr(video_briefing.asyncio, "sleep", no_delay)
    target = tmp_path / "narration.mp3"
    with pytest.raises(video_briefing.SpeechUnavailable, match="after 3 attempts"):
        asyncio.run(video_briefing.synthesize("A short sentence.", target))
    assert len(calls) == 3
    assert not target.exists()
    assert "HOT_VOICE_UNAVAILABLE reason=TimeoutError attempts=3" in capsys.readouterr().out


def test_connection_closed_before_audio_is_retryable_when_provider_exposes_it(monkeypatch, tmp_path):
    class ConnectionClosedBeforeAudio(Exception):
        pass

    class ClosedCommunicate:
        def __init__(self, *_args, **_kwargs):
            pass

        async def stream(self):
            raise ConnectionClosedBeforeAudio()
            yield {}

    async def no_delay(_seconds):
        return None

    monkeypatch.setattr(edge_tts.exceptions, "ConnectionClosedBeforeAudio", ConnectionClosedBeforeAudio, raising=False)
    monkeypatch.setattr(edge_tts, "Communicate", ClosedCommunicate)
    monkeypatch.setattr(video_briefing.asyncio, "sleep", no_delay)
    with pytest.raises(video_briefing.SpeechUnavailable, match="after 3 attempts"):
        asyncio.run(video_briefing.synthesize("A short sentence.", tmp_path / "narration.mp3"))


def test_hot_voice_outage_holds_fast_with_clear_reason(monkeypatch, capsys):
    from tools import daily_news_sources, manual_reel

    collect = Mock(return_value=[{"title": "New chip launch", "url": "https://example.test/chip"}])
    monkeypatch.setattr(daily_news_sources, "collect_fresh_reports", collect)
    monkeypatch.setattr(one_button_hot, "build", Mock(side_effect=video_briefing.SpeechUnavailable("no audio")))
    with pytest.raises(manual_reel.Held, match="speech_service_unavailable_after_three_attempts"):
        one_button_hot.build_hot_candidate({"date": "2027-01-01", "known": [], "previous": []}, b"kit", Mock())
    assert collect.call_count == 1
    assert "HOT_VOICE_UNAVAILABLE candidate=1 detail=SpeechUnavailable" in capsys.readouterr().out


def _sources():
    return [{"id": "S1", "newsroom": "Alpha", "text": "Alpha announced a chip update and described a limited rollout. " * 8},
            {"id": "S2", "newsroom": "Beta", "text": "Beta described the trial and its devices in the lab. " * 8}]


def test_hot_grounded_items_split_or_join_then_recheck_evidence(capsys):
    candidate = {"sentences": [
        {"text": "Alpha announced a chip update. The company described a limited rollout.",
         "evidence": [{"source_id": "S1", "evidence_id": "0"}]},
        {"text": "The team tested", "evidence": [{"source_id": "S2", "evidence_id": "0"}]},
        {"text": "several devices in the lab.", "evidence": [{"source_id": "S2", "evidence_id": "0"}]},
        {"text": "Beta reported the trial.", "evidence": [{"source_id": "S2", "evidence_id": "0"}]},
    ]}
    narration, claims = evening_script.grounded_narration(candidate, _sources(), repair_hot_shape=True)
    assert len(claims) == 4
    assert claims[0]["text"] == "Alpha announced a chip update."
    assert claims[2]["text"] == "The team tested several devices in the lab."
    assert all(claim["evidence"][0]["quote"] for claim in claims)
    assert narration == " ".join(claim["text"] for claim in claims)
    assert "kind=split_grounded_item" in capsys.readouterr().out


def test_hot_single_source_name_is_added_to_one_claim_only():
    claims = [{"text": text, "evidence": [{"source_id": "S1", "evidence_id": "0"}]}
              for text in ("A chip maker opened a new plant.",
                           "The first devices will reach a limited group.",
                           "The trial remains small.", "More testing will follow.")]
    repaired = evening_script.add_hot_source_name(claims, "Reuters")
    assert repaired[0] == claims[0]
    assert repaired[1]["text"].startswith("Reuters reports: ")
    assert all(repaired[i] == claims[i] for i in (2, 3))


def test_copied_wording_rewrites_only_one_sentence_and_rechecks(monkeypatch):
    copied = " ".join(f"distinctiveword{chr(97 + index // 26)}{chr(97 + index % 26)}"
                      for index in range(30))
    sources = [{"id": "S1", "newsroom": "Alpha", "text": copied}]
    claims = [{"text": "The team described the first design and testing phase.", "evidence": [{"source_id": "S1"}]},
              {"text": copied + ".", "evidence": [{"source_id": "S1"}]}]
    provider = Mock(return_value={"sentence": "The team gave a fresh account of its design review and launch plan."})
    monkeypatch.setattr("tools.openrouter_client.generate_json", provider)
    narration, repaired = evening_script.repair_narration_limits(
        " ".join(claim["text"] for claim in claims), sources, claims=claims, model="fixture")
    assert repaired[0] == claims[0]
    assert repaired[1]["text"] == provider.return_value["sentence"]
    assert narration == " ".join(claim["text"] for claim in repaired)
    assert len(provider.call_args_list) == 1
