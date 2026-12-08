"""One-shot, read-back-verified caption correction for two approved media IDs."""
import json
import os
import re
from urllib.parse import quote

import requests

ALLOWED_MEDIA = {"17938298175144185", "17893431264687189"}
FIELDS = "id,caption,permalink,timestamp,media_type"
TIMEOUT = (5, 30)


def _response_json(response):
    try:
        return response.json()
    except ValueError:
        return {"error": {"message": "Graph returned a non-JSON response"}}


def _safe(value, token):
    if isinstance(value, str):
        return value.replace(token, "[redacted]").replace(quote(token, safe=""), "[redacted]")
    if isinstance(value, dict):
        return {_safe(key, token): _safe(item, token) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe(item, token) for item in value]
    return value


def _log_error(logger, media_id, stage, error):
    fields = {key: error[key] for key in ("code", "error_subcode", "message") if key in error}
    logger.warning("Instagram caption fix media_id=%s stage=%s graph_error=%s",
                   media_id, stage, json.dumps(fields, ensure_ascii=False))


def _read(url, headers):
    try:
        response = requests.get(url, params={"fields": FIELDS}, headers=headers,
                                timeout=TIMEOUT, allow_redirects=False)
    except requests.RequestException:
        return None, {"message": "Graph caption read failed"}
    data = _response_json(response)
    error = data.get("error") if isinstance(data, dict) else None
    if not 200 <= response.status_code < 300 or error is not None:
        return None, error if isinstance(error, dict) else {"message": f"Graph read returned HTTP {response.status_code}"}
    if not isinstance(data, dict) or not isinstance(data.get("caption", ""), str):
        return None, {"message": "Graph returned an invalid caption response"}
    return data.get("caption", ""), None


def fix_caption(body, logger):
    if not isinstance(body, dict):
        return {"ok": False, "error": "JSON object required"}, 400
    media_id = body.get("media_id")
    if not isinstance(media_id, str) or media_id not in ALLOWED_MEDIA:
        return {"ok": False, "error": "media not allowed"}, 400
    apply = body.get("apply", False)
    if type(apply) is not bool:
        return {"ok": False, "error": "apply must be a boolean"}, 400
    operation = body.keys() & {"remove", "replace_from", "replace_to"}
    if operation == {"remove"}:
        old, new = body["remove"], ""
    elif operation == {"replace_from", "replace_to"}:
        old, new = body["replace_from"], body["replace_to"]
    else:
        return {"ok": False, "error": "provide remove or both replace_from and replace_to"}, 400
    if not isinstance(old, str) or not old.strip() or not isinstance(new, str):
        return {"ok": False, "error": "caption edits require a non-empty old string and a string replacement"}, 400

    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    if not token:
        error = {"message": "Instagram Graph credentials are missing"}
        _log_error(logger, media_id, "read", error)
        return {"ok": False, "stage": "read", "graph_error": error}, 502
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    url = f"https://graph.facebook.com/{version}/{media_id}"
    headers = {"Authorization": f"Bearer {token}"}
    current, error = _read(url, headers)
    if error is not None:
        error = _safe(error, token)
        _log_error(logger, media_id, "read", error)
        return {"ok": False, "stage": "read", "graph_error": error}, 502

    first = current.find(old)
    if first < 0 or current.find(old, first + 1) >= 0:
        return _safe({"ok": False, "error": "old text not found exactly once", "current": current}, token), 409
    proposed = current.replace(old, new, 1)
    if operation == {"remove"}:
        proposed = re.sub(r"\n{3,}", "\n\n", proposed).rstrip()
    if not proposed.strip() or len(proposed) > 2200:
        return {"ok": False, "error": "new caption must contain 1 to 2200 characters"}, 400
    if not apply:
        return _safe({"ok": True, "applied": False, "current": current, "proposed": proposed}, token), 200

    try:
        response = requests.post(url, data={"caption": proposed}, headers=headers,
                                 timeout=TIMEOUT, allow_redirects=False)
        post_status, post_response = response.status_code, _safe(_response_json(response), token)
    except requests.RequestException:
        post_status, post_response = None, {"error": {"message": "Graph caption write response unavailable"}}
    post_error = post_response.get("error") if isinstance(post_response, dict) else None
    if isinstance(post_error, dict):
        _log_error(logger, media_id, "write", post_error)

    after, error = _read(url, headers)
    result = {"ok": error is None and after == proposed, "applied": error is None and after == proposed,
              "post_status": post_status, "post_response": post_response, "caption_after": _safe(after, token)}
    if error is not None:
        result["read_error"] = _safe(error, token)
        _log_error(logger, media_id, "read-back", result["read_error"])
    return result, 200
