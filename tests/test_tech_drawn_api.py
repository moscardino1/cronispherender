"""Offline authentication and safe-upload tests for the new publisher route."""
import io
from unittest.mock import patch


def test_drawn_endpoints_require_scheduled_secret(monkeypatch):
    import app
    monkeypatch.setenv('SCHEDULED_POST_SECRET','test-secret')
    client=app.app.test_client()
    assert client.get('/api/tech-drawn-capabilities').status_code==404
    assert client.get('/api/tech-drawn-status').status_code==404
    assert client.post('/api/tech-drawn').status_code==404
    assert client.post('/api/tech-drawn-artifact').status_code==404
    response=client.get('/api/tech-drawn-capabilities',headers={'X-Scheduled-Post-Secret':'test-secret'})
    assert response.status_code==200 and response.json['artifact_upload']==1
    assert len(response.json['fixture_digest'])==64


def test_invalid_drawn_upload_fails_before_publishing(tmp_path,monkeypatch):
    import app
    monkeypatch.chdir(tmp_path);monkeypatch.setenv('SCHEDULED_POST_SECRET','test-secret')
    client=app.app.test_client()
    with patch.object(app.threading,'Thread') as thread:
        response=client.post('/api/tech-drawn-artifact?date=2026-11-28&publish=true',
            data={'wrong':(io.BytesIO(b'no'),'x')},headers={'X-Scheduled-Post-Secret':'test-secret'})
    assert response.status_code==400
    thread.assert_not_called()
    assert not app.youtube_daily_lock.locked()
