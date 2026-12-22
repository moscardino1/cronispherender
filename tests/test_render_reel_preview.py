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


def test_approved_public_music_download_requires_exact_bytes(monkeypatch):
    from hashlib import sha256
    from unittest.mock import MagicMock

    chunks = [b"approved ", b"music"]
    target = "https://release-assets.githubusercontent.com/fixed-test-object"
    redirect = MagicMock(**{"__enter__.return_value.status_code": 302,
                             "__enter__.return_value.headers": {"Location": target}})
    body = MagicMock(**{"__enter__.return_value.status_code": 200,
                         "__enter__.return_value.iter_content.return_value": chunks})
    get = Mock(side_effect=[redirect, body])
    monkeypatch.setattr(preview.requests, "get", get)
    wanted = b"".join(chunks)
    monkeypatch.setattr(preview, "MUSIC_BYTES", len(wanted))
    monkeypatch.setattr(preview, "MUSIC_SHA256", sha256(wanted).hexdigest())
    store = preview.RenderReels("https://cronisphere-news-bot.onrender.com")
    assert store.music_kit() == wanted
    assert [call.args for call in get.call_args_list] == [(preview.MUSIC_URL,), (target,)]
    assert all(call.kwargs["allow_redirects"] is False for call in get.call_args_list)
    body.__enter__.return_value.iter_content.return_value = [b"x" * len(wanted)]
    get.side_effect = [redirect, body]
    with pytest.raises(ValueError, match="approved bytes"):
        store.music_kit()
    body.__enter__.return_value.iter_content.return_value = [wanted, b"x"]
    get.side_effect = [redirect, body]
    with pytest.raises(ValueError, match="size exceeded"):
        store.music_kit()
    redirect.__enter__.return_value.headers = {"Location": "https://example.invalid/file"}
    get.reset_mock()
    get.side_effect = [redirect]
    with pytest.raises(ValueError, match="download route"):
        store.music_kit()
    get.assert_called_once()


def test_music_proof_rejects_voice_only_or_unbound_export(tmp_path, monkeypatch):
    from hashlib import sha256
    from tools.manual_reel import Held
    from tools.nautico_music import MISSING

    pick = {"version": "nautico-v2", "track": "HIL V", "offset": 11, "source_sha256": "a" * 64}
    video = tmp_path / "evening-briefing.mp4"
    video.write_bytes(b"rendered mp4")
    artifact = {"script": {"nautico_music": pick}, "quality": {"nautico_music": pick, "audio": "audible",
                 "sha256": sha256(video.read_bytes()).hexdigest()}}
    decode = Mock(return_value=Mock(stderr='\n{"input_tp":"-2.4"}\n'))
    monkeypatch.setattr(preview.subprocess, "run", decode)
    assert preview.RenderReels.verify_music(tmp_path, artifact) == -2.4
    assert video in decode.call_args.args[0]
    video.write_bytes(b"unverified mp4")
    with pytest.raises(ValueError, match="bound"):
        preview.RenderReels.verify_music(tmp_path, artifact)
    artifact["script"]["nautico_music"] = MISSING
    with pytest.raises(Held, match=MISSING):
        preview.RenderReels.verify_music(tmp_path, artifact)
    decode.assert_called_once()
