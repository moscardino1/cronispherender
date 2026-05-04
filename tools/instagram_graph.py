from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import requests
from PIL import Image
from rich.console import Console

console = Console()


class InstagramGraphError(RuntimeError):
    pass


def publish_carousel(image_paths: list[str], caption: str, output_dir: str) -> dict:
    """Publish a carousel using Instagram Content Publishing API."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    publish_paths = [_ensure_jpeg(path) for path in image_paths]
    image_urls = [_public_media_url(path, output_dir) for path in publish_paths]
    base_url = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    console.print(f"   Publishing carousel through Instagram Graph API ({len(image_urls)} slides)...")
    child_ids = [
        _create_media_container(
            f"{base_url}/media",
            token,
            {"image_url": image_url, "is_carousel_item": "true"},
        )
        for image_url in image_urls
    ]

    carousel_id = _create_media_container(
        f"{base_url}/media",
        token,
        {
            "media_type": "CAROUSEL",
            "children": ",".join(child_ids),
            "caption": caption[:2200],
        },
    )
    _wait_until_ready(carousel_id, token, api_version)

    resp = requests.post(
        f"{base_url}/media_publish",
        data={"creation_id": carousel_id, "access_token": token},
        timeout=(5, 30),
    )
    data = _json_or_error(resp)
    media_id = data.get("id")
    if not media_id:
        raise InstagramGraphError(f"Publish succeeded without media id: {data}")

    console.print(f"   Published Instagram media id: {media_id}")
    return {"posted": True, "instagram_media_id": media_id}


def _create_media_container(endpoint: str, token: str, payload: dict[str, str]) -> str:
    resp = requests.post(endpoint, data={**payload, "access_token": token}, timeout=(5, 30))
    data = _json_or_error(resp)
    creation_id = data.get("id")
    if not creation_id:
        raise InstagramGraphError(f"Container create succeeded without id: {data}")
    _wait_until_ready(creation_id, token, os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip())
    return creation_id


def _wait_until_ready(container_id: str, token: str, api_version: str) -> None:
    status_url = f"https://graph.facebook.com/{api_version}/{container_id}"
    for _ in range(20):
        resp = requests.get(
            status_url,
            params={"fields": "status_code,status", "access_token": token},
            timeout=(5, 15),
        )
        data = _json_or_error(resp)
        status = data.get("status_code")
        if status in (None, "FINISHED"):
            return
        if status == "ERROR":
            raise InstagramGraphError(f"Media container failed: {data}")
        time.sleep(3)
    raise InstagramGraphError(f"Timed out waiting for media container {container_id}")


def _public_media_url(image_path: str, output_dir: str) -> str:
    public_url = (os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_URL") or "").rstrip("/")
    secret = os.getenv("PUBLIC_MEDIA_SECRET") or os.getenv("TELEGRAM_WEBHOOK_SECRET")
    if not public_url or not secret:
        raise InstagramGraphError("Missing RENDER_EXTERNAL_URL/PUBLIC_URL or PUBLIC_MEDIA_SECRET")

    root = Path(output_dir).resolve().parent
    rel_path = Path(image_path).resolve().relative_to(root)
    quoted = "/".join(quote(part) for part in rel_path.parts)
    return f"{public_url}/media/{quoted}?{urlencode({'secret': secret})}"


def _ensure_jpeg(image_path: str) -> str:
    source = Path(image_path)
    if source.suffix.lower() in {".jpg", ".jpeg"}:
        return str(source)

    destination = source.with_suffix(".jpg")
    with Image.open(source) as img:
        img.convert("RGB").save(destination, format="JPEG", quality=95, optimize=True)
    return str(destination)


def _json_or_error(resp: requests.Response) -> dict:
    try:
        data = resp.json()
    except ValueError as exc:
        raise InstagramGraphError(f"Non-JSON response from Instagram: {resp.status_code} {resp.text[:300]}") from exc

    if resp.status_code >= 400 or "error" in data:
        raise InstagramGraphError(f"Instagram API error: {resp.status_code} {data}")
    return data
