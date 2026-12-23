"""Offline behavior checks for the daily video quality gates."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, AsyncMock
import asyncio
import pytest

from tools.youtube_daily import DailyStory
from tools.video_briefing import validate_script, align_scenes, write_captions, build_script, synthesize, require_quality, render


def fixture():
    sentences = [
        "Anthropic brings AI into financial research, where a confident mistake can be costly.",
        "The product gives advisors another way to prepare research, but their responsibility for checking the underlying information remains unchanged.",
        "The business question is whether the assistant saves enough time to justify its cost within an existing research workflow.",
        "Adoption alone would not settle that question, because repeated use and dependable answers matter more than an impressive first demonstration.",
        "Firms will need to evaluate the quality of the results before deciding how much responsibility to give the new tool.",
        "Watch for evidence of sustained use and fewer research errors, rather than treating the product announcement itself as proof of value.",
    ]
    story = DailyStory("ai_lunch", "Anthropic brings AI to financial research", "", [], "2026-09-15T16:00:00+00:00", sentences)
    script = {"title": "Anthropic brings AI to financial research", "scenes": [
        {"story_index": 0, "role": role, "narration": text, "evidence_quote": text, "evidence_id": str(i),
         "visual_text": " ".join(text.split()[:6])}
        for i, (role, text) in enumerate(zip(["hook", "fact", "mechanism", "consequence", "consequence", "watch"], sentences))]}
    return [story], script


def test_script_rejects_unsupported_evidence_numbers_and_missing_posts():
    stories, script = fixture()
    valid = validate_script(script, stories)
    assert 95 <= len(valid["narration"].split()) <= 130
    for field, value in [("evidence_quote", "This evidence is absent from the post"),
                         ("narration", "Revenue grew 500 percent this quarter."),
                         ("narration", "Welcome to our daily recap.")]:
        bad = deepcopy(script)
        bad["scenes"][0][field] = value
        try:
            validate_script(bad, stories)
        except ValueError:
            pass
        else:
            raise AssertionError(field)
    try:
        validate_script(script, stories * 2)
    except ValueError:
        pass
    else:
        raise AssertionError("Missing source coverage should block")


def test_timing_uses_speech_and_rejects_missing_words():
    stories, raw = fixture()
    script = validate_script(raw, stories)
    words = [{"text": word, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, word in enumerate(script["narration"].split())]
    scenes = align_scenes(script, words, 55)
    assert scenes[0]["start"] == 0
    assert scenes[-1]["end"] == 55
    assert scenes[1]["start"] == len(raw["scenes"][0]["narration"].split()) * 0.4
    try:
        align_scenes(script, words[:-1], 55)
    except ValueError:
        pass
    else:
        raise AssertionError("Incomplete speech metadata should block")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "captions.ass"
        write_captions(words, path)
        assert "Dialogue: 0,0:00:00.00,0:00:01.90" in path.read_text()


def test_previous_day_source_never_reaches_model():
    stories, _ = fixture()
    with patch("tools.openrouter_client.generate_json") as model:
        try:
            build_script(stories, "2026-09-16")
        except ValueError:
            pass
        else:
            raise AssertionError("Previous-day source accepted")
        model.assert_not_called()


def test_audio_failure_and_missing_quality_block():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "audio.mp3"
        with patch("edge_tts.Communicate", side_effect=RuntimeError("provider down")):
            try:
                asyncio.run(synthesize("An example sentence.", path))
            except RuntimeError:
                pass
            else:
                raise AssertionError("TTS failure must not become silence")
        assert not path.exists()
        try:
            require_quality(Path(tmp) / "video.mp4")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Publishing without quality report")


def test_legacy_still_card_renderer_is_blocked_before_voice_or_provider_calls(tmp_path):
    stories, raw = fixture()
    script = validate_script(raw, stories)
    with patch("tools.video_briefing.synthesize", new_callable=AsyncMock) as voice:
        with pytest.raises(RuntimeError, match="retired"):
            render(stories, script, tmp_path, "ffmpeg", "ffprobe")
        voice.assert_not_called()
    assert not (tmp_path / "video_quality.json").exists()


def test_hook_is_short_and_does_not_read_show_titles():
    stories, raw = fixture()
    for text in ["Watch Wall Street Week for our daily recap.",
                 " ".join(["long"] * 15) + ".", "This matters. Here is why."]:
        bad = deepcopy(raw)
        bad["scenes"][0]["narration"] = text
        bad["scenes"][0]["visual_text"] = " ".join(text.split()[:3])
        with pytest.raises(ValueError):
            validate_script(bad, stories)


def test_number_check_does_not_treat_period_as_part_of_number():
    from tools.video_briefing import numbers
    assert numbers("Wait 30 days. That is 30.") == {"30"}
    assert numbers("Price is 1,200.50 dollars.") == {"1,200.50"}


def test_paid_script_model_is_blocked_before_request(monkeypatch):
    stories, _ = fixture()
    monkeypatch.setenv("YOUTUBE_SCRIPT_MODEL", "example/paid-model")
    with patch("tools.openrouter_client.generate_json") as request:
        with pytest.raises(RuntimeError, match="free-only"):
            build_script(stories, "2026-09-15")
    request.assert_not_called()


def test_evidence_is_copied_by_id_not_written_by_model():
    from tools.video_briefing import resolve_evidence
    stories, script = fixture()
    script["scenes"][0]["evidence_quote"] = "A made-up quotation."
    result = resolve_evidence(script, stories)
    assert result["scenes"][0]["evidence_quote"] == stories[0].body_text[0]


def test_rejected_consistency_review_never_becomes_script():
    stories, raw = fixture()
    with patch("tools.openrouter_client.generate_json", side_effect=[raw, {"supported": False, "issues": ["Unproven causality"]}] * 3):
        with pytest.raises(RuntimeError, match="failed review"):
            build_script(stories, "2026-09-15")


def test_opt_in_builder_uses_written_script_and_short_cover(monkeypatch):
    monkeypatch.setenv("YOUTUBE_CONTINUOUS_SCRIPT_ENABLED", "true")
    from tools.youtube_daily import build_daily_script
    from tools.reel_hook import story_cover_spec
    stories, raw = fixture()
    with patch("tools.openrouter_client.generate_json", side_effect=[raw, {"supported": True, "issues": []}]):
        script = build_daily_script(stories, "2026-09-15")
    assert script["version"] == "continuous_v2"
    assert len(script["scenes"][0]["narration"].split()) <= 14
    assert story_cover_spec(script, stories)["headline"] == script["title"]


def test_default_builder_keeps_production_path_without_model_calls(monkeypatch):
    from tools.youtube_daily import build_daily_script
    monkeypatch.delenv("YOUTUBE_CONTINUOUS_SCRIPT_ENABLED", raising=False)
    stories, _ = fixture()
    with patch("tools.openrouter_client.generate_json") as model:
        script = build_daily_script(stories, "2026-09-15")
    assert not script.get("version")
    model.assert_not_called()


def test_tts_is_one_english_recording_at_configured_rate(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    monkeypatch.setenv("YOUTUBE_TTS_VOICE", "it-IT-DiegoNeural")
    monkeypatch.setenv("YOUTUBE_TTS_RATE", "+4%")
    async def stream():
        yield {"type": "audio", "data": b"a" * 2048}
        yield {"type": "WordBoundary", "text": "Hello", "offset": 0, "duration": 1000000}
    with patch("edge_tts.Communicate", return_value=MagicMock(stream=stream)) as tts:
        asyncio.run(synthesize("Hello.", tmp_path / "speech.mp3"))
    tts.assert_called_once_with("Hello.", "en-US-AndrewNeural", rate="+4%", pitch="+0Hz", boundary="WordBoundary")


@pytest.mark.parametrize("endpoint", [
    "wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1?TrustedClientToken=old",
    "wss://api.msedgeservices.com/tts/future-supported-endpoint",
])
def test_tts_preserves_the_library_endpoint_and_v2_authentication_pair(monkeypatch, tmp_path, endpoint):
    from unittest.mock import MagicMock
    import edge_tts.communicate as speech_client
    monkeypatch.setattr(speech_client, "WSS_URL", endpoint)
    monkeypatch.setattr(speech_client, "SEC_MS_GEC_VERSION", "2-143.0.3650.75")
    async def stream():
        yield {"type": "audio", "data": b"a" * 2048}
        yield {"type": "WordBoundary", "text": "Hello", "offset": 0, "duration": 1000000}
    def communicate(*args, **kwargs):
        assert speech_client.WSS_URL == endpoint
        assert speech_client.SEC_MS_GEC_VERSION == "2-143.0.3650.75"
        return MagicMock(stream=stream)
    with patch("edge_tts.Communicate", side_effect=communicate):
        words = asyncio.run(synthesize("Hello.", tmp_path / "speech.mp3"))
    assert words == [{"text": "Hello", "start": 0, "end": .1}]
    assert speech_client.WSS_URL == endpoint


def test_previous_day_and_changed_video_fail_publication_gate(tmp_path):
    import json
    import hashlib
    from tools.video_briefing import VERSION
    video = tmp_path / "video.mp4"
    video.write_bytes(b"fixture")
    (tmp_path / "script.json").write_text(json.dumps({"date": "2000-01-01"}))
    (tmp_path / "video_quality.json").write_text(json.dumps({"passed": True, "version": VERSION,
        "sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
        "script_sha256": hashlib.sha256((tmp_path / "script.json").read_bytes()).hexdigest()}))
    with pytest.raises(RuntimeError, match="previous Eastern"):
        require_quality(video)
    video.write_bytes(b"different video")
    with pytest.raises(RuntimeError, match="another render"):
        require_quality(video)


if __name__ == "__main__":
    test_script_rejects_unsupported_evidence_numbers_and_missing_posts()
    test_timing_uses_speech_and_rejects_missing_words()
    test_previous_day_source_never_reaches_model()
    test_audio_failure_and_missing_quality_block()
    test_overlong_recording_rewrites_then_blocks_without_speedup()
    print("Continuous video tests passed")


@pytest.mark.parametrize("start,total,passes", [(59,63,True),(55,63,False),(59,65,False)])
def test_appended_credits_duration_gate(tmp_path, start, total, passes):
    import json
    from unittest.mock import Mock
    from tools.video_briefing import verify_media
    info = {"format": {"duration": total}, "streams": [
        {"codec_type": "video", "width": 1080, "height": 1920}, {"codec_type": "audio"}]}
    video = tmp_path / "video.mp4"
    video.write_bytes(b"test")
    report = {"placement": "after_narration", "narration_duration": 59, "start_seconds": start}
    with patch("tools.video_briefing.subprocess.run", return_value=Mock(stdout=json.dumps(info))), \
         patch("tools.video_briefing.assert_audible"), patch("tools.reel_credits.require_end_card"):
        if passes:
            assert verify_media(video,"ffmpeg","ffprobe",end_card=report)["narration_duration"] == 59
        else:
            with pytest.raises(RuntimeError, match="Credits must follow"):
                verify_media(video,"ffmpeg","ffprobe",end_card=report)


def test_speech_throttle_restarts_audio_and_timestamps(tmp_path):
    from aiohttp import WSServerHandshakeError
    from unittest.mock import MagicMock, AsyncMock
    async def partial():
        yield {'type': 'audio', 'data': b'partial'}
        yield {'type': 'WordBoundary', 'text': 'Wrong', 'offset': 0, 'duration': 1}
        raise WSServerHandshakeError(None, (), status=429, headers={'Retry-After': '2'})
    async def complete():
        yield {'type': 'audio', 'data': b'a' * 2048}
        yield {'type': 'WordBoundary', 'text': 'Hello', 'offset': 0, 'duration': 1000000}
    path = tmp_path / 'speech.mp3'
    with patch('edge_tts.Communicate', side_effect=[MagicMock(stream=partial), MagicMock(stream=complete)]), \
         patch('tools.video_briefing.asyncio.sleep', new_callable=AsyncMock) as sleep:
        words = asyncio.run(synthesize('Hello.', path))
    assert path.read_bytes() == b'a' * 2048
    assert [w['text'] for w in words] == ['Hello']
    sleep.assert_awaited_once_with(2)


def test_speech_throttle_is_bounded_and_leaves_no_partial_file(tmp_path):
    from aiohttp import WSServerHandshakeError
    from unittest.mock import MagicMock, AsyncMock
    async def throttled():
        yield {'type': 'audio', 'data': b'partial'}
        raise WSServerHandshakeError(None, (), status=429)
    path = tmp_path / 'speech.mp3'
    with patch('edge_tts.Communicate', return_value=MagicMock(stream=throttled)) as client, \
         patch('tools.video_briefing.asyncio.sleep', new_callable=AsyncMock):
        with pytest.raises(RuntimeError, match='three attempts'):
            asyncio.run(synthesize('Hello.', path))
    assert client.call_count == 3
    assert not path.exists()


@pytest.mark.parametrize("failure", ["missing_words", "wrong_words", "short_audio"])
def test_cleanly_closed_incomplete_speech_retries_before_caption_alignment(tmp_path, failure):
    from unittest.mock import MagicMock
    async def incomplete():
        yield {"type": "audio", "data": b"bad" if failure == "short_audio" else b"b" * 2048}
        if failure != "missing_words":
            yield {"type": "WordBoundary", "text": "Wrong" if failure == "wrong_words" else "Hello",
                   "offset": 0, "duration": 1000000}
    async def complete():
        yield {"type": "audio", "data": b"a" * 2048}
        yield {"type": "WordBoundary", "text": "Hello", "offset": 0, "duration": 1000000}
    path = tmp_path / "speech.mp3"
    with patch("edge_tts.Communicate", side_effect=[MagicMock(stream=incomplete), MagicMock(stream=complete)]), \
         patch("tools.video_briefing.asyncio.sleep", new_callable=AsyncMock) as sleep:
        words = asyncio.run(synthesize("Hello.", path))
    assert path.read_bytes() == b"a" * 2048
    assert [word["text"] for word in words] == ["Hello"]
    sleep.assert_awaited_once_with(8)


def test_repeated_incomplete_metadata_preserves_no_partial_audio(tmp_path):
    from unittest.mock import MagicMock
    from tools.video_briefing import SpeechUnavailable
    async def incomplete():
        yield {"type": "audio", "data": b"b" * 2048}
        yield {"type": "WordBoundary", "text": "Hello", "offset": 0, "duration": 1000000}
    path = tmp_path / "speech.mp3"
    with patch("edge_tts.Communicate", return_value=MagicMock(stream=incomplete)) as client, \
         patch("tools.video_briefing.asyncio.sleep", new_callable=AsyncMock):
        with pytest.raises(SpeechUnavailable, match="three attempts"):
            asyncio.run(synthesize("Hello there.", path))
    assert client.call_count == 3
    assert not path.exists()


@pytest.mark.parametrize("failure", ["handshake", "disconnect", "timeout", "no_audio", "incomplete_audio"])
def test_transient_speech_errors_restart_the_complete_recording(tmp_path, failure):
    from aiohttp import ClientConnectionError, WSServerHandshakeError
    from edge_tts.exceptions import IncompleteAudio, NoAudioReceived
    from unittest.mock import MagicMock, AsyncMock
    error = {"handshake": WSServerHandshakeError(None, (), status=200),
             "disconnect": ClientConnectionError("Connection closed"),
             "timeout": asyncio.TimeoutError(), "no_audio": NoAudioReceived("No audio"),
             "incomplete_audio": IncompleteAudio("Early close")}[failure]
    async def partial():
        yield {"type": "audio", "data": b"partial"}
        yield {"type": "WordBoundary", "text": "Wrong", "offset": 0, "duration": 1}
        raise error
    async def complete():
        yield {"type": "audio", "data": b"a" * 2048}
        yield {"type": "WordBoundary", "text": "Hello", "offset": 0, "duration": 1000000}
    path = tmp_path / "speech.mp3"
    with patch("edge_tts.Communicate", side_effect=[MagicMock(stream=partial), MagicMock(stream=complete)]), \
         patch("tools.video_briefing.asyncio.sleep", new_callable=AsyncMock) as sleep:
        words = asyncio.run(synthesize("Hello.", path))
    assert path.read_bytes() == b"a" * 2048
    assert [word["text"] for word in words] == ["Hello"]
    sleep.assert_awaited_once_with(8)


@pytest.mark.parametrize("status,retries", [(200, 3), (503, 3), (400, 1), (401, 1)])
def test_speech_connection_retries_are_bounded_and_do_not_hide_bad_requests(tmp_path, status, retries):
    from aiohttp import WSServerHandshakeError
    from unittest.mock import MagicMock, AsyncMock
    async def failed():
        yield {"type": "audio", "data": b"partial"}
        raise WSServerHandshakeError(None, (), status=status)
    path = tmp_path / "speech.mp3"
    expected = RuntimeError if retries == 3 else WSServerHandshakeError
    with patch("edge_tts.Communicate", return_value=MagicMock(stream=failed)) as client, \
         patch("tools.video_briefing.asyncio.sleep", new_callable=AsyncMock):
        with pytest.raises(expected):
            asyncio.run(synthesize("Hello.", path))
    assert client.call_count == retries
    assert not path.exists()
