from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
import yaml

import app
from tools import instagram_caption_fix

MEDIA = "17938298175144185"
SECRET = "scheduled-test-secret"
TOKEN = "instagram-test-token"
HEADERS = {"X-Scheduled-Post-Secret": SECRET}
ROUTE = "/api/instagram-caption-fix"


def graph(**fields):
    return Mock(status_code=fields.pop("status", 200), json=Mock(return_value=fields))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SCHEDULED_POST_SECRET", SECRET)
    monkeypatch.setenv("IG_GRAPH_ACCESS_TOKEN", TOKEN)
    monkeypatch.delenv("IG_GRAPH_API_VERSION", raising=False)
    return app.app.test_client()


@pytest.fixture
def api(monkeypatch):
    fake = Mock(spec=requests)
    for method in ("get", "post", "delete"):
        monkeypatch.setattr(instagram_caption_fix.requests, method, getattr(fake, method))
    yield fake
    fake.delete.assert_not_called()


def send(client, **body):
    return client.post(ROUTE, json={"media_id": MEDIA, **body}, headers=HEADERS)


def test_unauthorized_and_outside_allowlist_never_call_graph(client, api):
    assert client.post(ROUTE, json={"media_id": MEDIA, "remove": "old"}).status_code == 404
    response = send(client, media_id="123", remove="old")
    assert response.status_code == 400
    assert response.json["error"] == "media not allowed"
    api.get.assert_not_called()
    api.post.assert_not_called()


@pytest.mark.parametrize("form", [
    {}, {"replace_from": "old"}, {"replace_to": "new"}, {"remove": "old", "replace_from": "old", "replace_to": "new"},
    {"remove": ""}, {"remove": 1}, {"remove": "old", "apply": "true"},
])
def test_invalid_edit_is_rejected_before_graph(client, api, form):
    assert send(client, **form).status_code == 400
    api.get.assert_not_called()
    api.post.assert_not_called()


@pytest.mark.parametrize("caption, old", [("missing", "old"), ("old and old", "old"), ("aaaa", "aaa")])
def test_removal_requires_exactly_one_match(client, api, caption, old):
    api.get.return_value = graph(caption=caption)
    response = send(client, remove=old, apply=True)
    assert response.status_code == 409
    assert response.json == {"ok": False, "error": "old text not found exactly once", "current": caption}
    api.post.assert_not_called()


def test_dry_run_defaults_to_no_write_and_collapses_newlines(client, api):
    caption = "Top\n\nold\n\nBottom\n\n"
    api.get.return_value = graph(caption=caption)
    response = send(client, remove="old")
    assert response.status_code == 200
    assert response.json == {"ok": True, "applied": False, "current": caption, "proposed": "Top\n\nBottom"}
    api.get.assert_called_once_with(f"https://graph.facebook.com/v23.0/{MEDIA}",
                                   params={"fields": "id,caption,permalink,timestamp,media_type"},
                                   headers={"Authorization": f"Bearer {TOKEN}"}, timeout=(5, 30),
                                   allow_redirects=False)
    api.post.assert_not_called()


@pytest.mark.parametrize("replacement", ["", "x" * 2201])
def test_new_caption_must_be_nonempty_and_within_limit(client, api, replacement):
    api.get.return_value = graph(caption="old")
    response = send(client, replace_from="old", replace_to=replacement, apply=True)
    assert response.status_code == 400
    api.post.assert_not_called()


def test_apply_posts_only_caption_and_verifies_with_one_read_back(client, api):
    api.get.side_effect = [graph(caption="An old caption."), graph(caption="An edited caption.")]
    api.post.return_value = graph(success=True)
    response = send(client, replace_from="old", replace_to="edited", apply=True)
    assert response.json == {"ok": True, "applied": True, "post_status": 200,
                             "post_response": {"success": True}, "caption_after": "An edited caption."}
    api.post.assert_called_once_with(f"https://graph.facebook.com/v23.0/{MEDIA}",
                                    data={"caption": "An edited caption."},
                                    headers={"Authorization": f"Bearer {TOKEN}"}, timeout=(5, 30),
                                    allow_redirects=False)
    assert [call[0] for call in api.method_calls] == ["get", "post", "get"]


def test_rejected_post_is_returned_and_never_retried_or_followed_by_delete(client, api, caplog):
    api.get.side_effect = [graph(caption="An old caption."), graph(caption="An old caption.")]
    api.post.return_value = graph(status=400, error={"code": 100, "error_subcode": 33,
                                                    "message": f"Unsupported request {TOKEN}"})
    response = send(client, replace_from="old", replace_to="new", apply=True)
    assert response.json == {"ok": False, "applied": False, "post_status": 400,
                             "post_response": {"error": {"code": 100, "error_subcode": 33,
                                                         "message": "Unsupported request [redacted]"}},
                             "caption_after": "An old caption."}
    assert TOKEN not in response.get_data(as_text=True) and TOKEN not in caplog.text
    assert "stage=write" in caplog.text
    assert [call[0] for call in api.method_calls] == ["get", "post", "get"]


def test_graph_read_error_returns_redacted_502(client, api, caplog):
    api.get.return_value = graph(status=401, error={"message": f"Bad token {TOKEN}", "code": 190})
    response = send(client, remove="old", apply=True)
    assert response.status_code == 502 and response.json["stage"] == "read"
    assert response.json["graph_error"]["code"] == 190
    assert TOKEN not in response.get_data(as_text=True) and TOKEN not in caplog.text
    api.post.assert_not_called()


def test_transport_failure_still_gets_exactly_one_read_back(client, api):
    api.get.side_effect = [graph(caption="The old caption."), graph(caption="The new caption.")]
    api.post.side_effect = requests.Timeout(f"secret {TOKEN}")
    response = send(client, replace_from="old", replace_to="new", apply=True)
    assert response.json["applied"] and response.json["post_status"] is None
    assert TOKEN not in response.get_data(as_text=True)
    assert [call[0] for call in api.method_calls] == ["get", "post", "get"]


def test_workflow_is_manual_dry_run_by_default_with_only_render_credentials():
    path = Path(__file__).resolve().parents[1] / ".github/workflows/ig-caption-fix.yml"
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert workflow["on"]["workflow_dispatch"]["inputs"]["apply"]["default"] == "false"
    assert workflow["permissions"] == {"contents": "read"}
    job, = workflow["jobs"].values()
    assert job["concurrency"] == {"group": "ig-caption-fix", "cancel-in-progress": "false"}
    step, = job["steps"]
    assert set(k for k, v in step["env"].items() if "secrets." in v) == {
        "CRONISPHERE_PUBLIC_URL", "SCHEDULED_POST_SECRET"}
    assert chr(36) + "{{" not in step["run"]
