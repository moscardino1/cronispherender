import os
from unittest.mock import patch


def test_carousel_route_passes_key_only_to_authenticated_job(monkeypatch):
    import app
    monkeypatch.setenv("SCHEDULED_POST_SECRET", "owner-secret")
    client = app.app.test_client()
    with patch.object(app.threading, "Thread") as thread:
        assert client.post("/api/scheduled-post", headers={"X-Groq-Api-Key": "test-secret"}).status_code == 404
        thread.assert_not_called()
        response = client.post("/api/scheduled-post?slot=market_open&publish=false",
            headers={"X-Scheduled-Post-Secret": "owner-secret", "X-Groq-Api-Key": "test-secret"})
        try:
            assert response.status_code == 202
            assert thread.call_args.kwargs["args"][-1] == "test-secret"
            assert "test-secret" not in response.get_data(as_text=True)
        finally:
            app.scheduled_post_lock.release()


def test_worker_does_not_persist_key_or_change_server_environment(monkeypatch, tmp_path):
    import app
    monkeypatch.setenv("GROQ_API_KEY", "server-key")
    monkeypatch.setattr(app, "STATUS_DIR", tmp_path)
    app.scheduled_post_lock.acquire()
    with patch("tools.scheduled_posts.run_scheduled_post", return_value={"ok": True}) as run:
        app._run_scheduled_post(None, "market_open", False, groq_api_key="job-key")
    assert run.call_args.kwargs["groq_api_key"] == "job-key"
    assert os.environ["GROQ_API_KEY"] == "server-key"
    assert all("job-key" not in path.read_text() for path in tmp_path.glob("*.json"))
    assert not app.scheduled_post_lock.locked()
