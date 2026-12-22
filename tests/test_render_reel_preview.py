from datetime import datetime
from io import BytesIO
from time import time
from unittest.mock import Mock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from tools import render_reel_preview as preview
from tools.manual_reel_stage import LIMITS, write_archive
from tools.publishing_window import TZ

RUN = "81"
COMMIT = "a" * 40


@pytest.fixture
def signed_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(preview, "github_keys", lambda: Mock(get_signing_key_from_jwt=lambda _: key.public_key()))

    def sign(**overrides):
        timestamp = int(time())
        claims = {"iss": preview.ISSUER, "aud": preview.AUDIENCE, "exp": timestamp + 120, "iat": timestamp,
                  "nbf": timestamp, "repository_id": preview.REPOSITORY_ID, "workflow_ref": preview.WORKFLOW_REF,
                  "ref": "refs/heads/main", "event_name": "workflow_dispatch", "run_attempt": "1",
                  "environment": "cronisphere-reel-preview", "run_id": RUN, "sha": COMMIT}
        return jwt.encode({**claims, **overrides}, key, algorithm="RS256")

    return sign


@pytest.mark.parametrize("field,value", [
    ("aud", "different-audience"), ("run_id", "82"), ("repository_id", "90"),
    ("workflow_ref", "different-workflow"), ("ref", "refs/heads/old"),
    ("event_name", "schedule"), ("run_attempt", "2"), ("environment", "production"),
    ("sha", "expired-deploy"), ("exp", 1000),
])
def test_signed_upload_restricted_to_exact_main_preview(signed_token, field, value):
    assert preview.authorized_upload(signed_token(), RUN, COMMIT)
    assert not preview.authorized_upload(signed_token(**{field: value}), RUN, COMMIT)


def test_render_keeps_preview_private_and_never_overwrites(app_client, signed_token, tmp_path, monkeypatch):
    stage = tmp_path / "private"
    monkeypatch.setattr(preview, "STORAGE", stage)
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.setenv("DASHBOARD_SECRET", "fixture-dashboard")
    for name in LIMITS:
        (tmp_path / name).write_bytes(name.encode())
    packet = BytesIO()
    day = datetime.now(TZ).date().isoformat()
    write_archive(packet, tmp_path, day, "tech_files", RUN)
    data = packet.getvalue()
    route = f"{preview.ROUTE}/{RUN}"
    writer = {"Authorization": f"Bearer {signed_token()}", "Content-Type": "application/zip"}
    assert app_client.post(route, data=data).status_code == 403
    assert app_client.post(route, data=b"invalid", headers=writer).status_code == 400
    response = app_client.post(route, data=data, headers=writer)
    assert response.status_code == 201
    assert response.json == {"stored": True, "run_id": RUN, "bytes": len(data), "slot": "tech_files", "date": day}
    assert app_client.post(route, data=data, headers=writer).status_code == 409
    assert app_client.get(route).status_code == 404
    assert app_client.get(route, headers=writer).status_code == 404
    saved = app_client.get(route, headers={"X-Dashboard-Secret": "fixture-dashboard"})
    assert saved.status_code == 200 and saved.data == data
    assert "no-store" in saved.headers["Cache-Control"]


@pytest.fixture
def app_client():
    import app

    return app.app.test_client()
