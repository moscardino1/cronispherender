from unittest.mock import Mock, patch

import pytest

from tools import instagram_graph as graph


def response(data, status=200):
    return Mock(status_code=status, json=Mock(return_value=data))


@pytest.fixture
def video(tmp_path, monkeypatch):
    monkeypatch.setattr("tools.publishing_window.in_window", lambda *a, **k: True)
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("IG_GRAPH_USER_ID", "123")
    monkeypatch.setenv("IG_GRAPH_API_VERSION", "v23.0")
    path = tmp_path / "reel.mp4"
    path.write_bytes(b"test-video")
    return path


@pytest.mark.parametrize("kind,disclosure", [("REELS", False), ("REELS", True), ("STORIES", False)])
def test_upload_waits_for_processing_before_single_publish(video, kind, disclosure):
    responses = [response({"id": "456", "uri": "https://rupload.facebook.com/ig-api-upload/v23.0/456"}),
                 response({"success": True}), response({"id": "789"})]
    events = []
    def post(url, **kwargs):
        events.append(url.rsplit("/", 1)[-1])
        return responses.pop(0)
    with patch.object(graph.requests, "post", side_effect=post) as send, \
         patch.object(graph, "_wait_until_ready", side_effect=lambda *a, **k: events.append("ready")):
        assert graph._publish_video_file(str(video), kind, caption="A story", ai_disclosure=disclosure) == "789"
    assert events == ["media", "456", "ready", "media_publish"]
    payload = send.call_args_list[0].kwargs["data"]
    assert payload["upload_type"] == "resumable" and "video_url" not in payload
    assert (payload.get("thumb_offset") == "0") == (kind == "REELS")
    assert payload.get("is_ai_generated") == ("true" if disclosure else None)
    assert send.call_args_list[1].kwargs["allow_redirects"] is False
    assert send.call_args_list[1].kwargs["headers"]["file_size"] == "10"


@pytest.mark.parametrize("uri", ["https://example.com/upload", "http://rupload.facebook.com/upload",
                                 "https://rupload.facebook.com.evil.test/upload"])
def test_upload_never_sends_token_to_another_host(video, uri):
    with patch.object(graph.requests, "post", return_value=response({"id": "456", "uri": uri})) as send:
        with pytest.raises(graph.InstagramGraphError, match="valid direct-upload"):
            graph._publish_video_file(str(video), "REELS")
    assert send.call_count == 1


def test_missing_upload_acknowledgment_cannot_publish(video):
    with patch.object(graph.requests, "post", side_effect=[response({"id": "456",
            "uri": "https://rupload.facebook.com/upload"}), response({})]) as send:
        with pytest.raises(graph.InstagramGraphError, match="acknowledge"):
            graph._publish_video_file(str(video), "REELS")
    assert send.call_count == 2


@pytest.mark.parametrize("status", [None, "ERROR", "EXPIRED", "PUBLISHED"])
def test_unknown_or_terminal_container_status_is_not_ready(status):
    with patch.object(graph.requests, "get", return_value=response({"status_code": status})):
        with pytest.raises(graph.InstagramGraphError):
            graph._wait_until_ready("456", "test-token", "v23.0")


def test_bad_cover_cannot_start_direct_upload(video, monkeypatch):
    monkeypatch.setenv("IG_VIDEO_UPLOAD_MODE", "resumable")
    # Isolate the final upload-boundary check after the shared QA gate.
    with patch("tools.prepublish_qa.check_reel"), \
         patch("tools.reel_credits.verify_card_frame", side_effect=RuntimeError("cover mismatch")), \
         patch.object(graph, "_publish_video_file") as upload:
        with pytest.raises(RuntimeError, match="cover mismatch"):
            graph.publish_reel(str(video), "A story", str(video.parent), cover_path="cover.jpg")
    upload.assert_not_called()


def test_ambiguous_publish_response_is_not_retried(video):
    with patch.object(graph.requests, "post", side_effect=[response({"id": "456",
            "uri": "https://rupload.facebook.com/upload"}), response({"success": True}),
            graph.requests.Timeout("lost publish response")]) as send, \
         patch.object(graph, "_wait_until_ready"):
        with pytest.raises(graph.requests.Timeout):
            graph._publish_video_file(str(video), "REELS")
    assert send.call_count == 3
