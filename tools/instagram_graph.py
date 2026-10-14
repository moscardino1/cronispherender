from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from rich.console import Console
from tools.instagram_tags import prepare_instagram_caption

console = Console()
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


class InstagramGraphError(RuntimeError):
    pass


def check_graph_credentials() -> dict:
    """Validate that the Instagram Graph token can access the configured IG user."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        return {
            "ok": False,
            "error": "Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID",
        }

    try:
        resp = requests.get(
            f"https://graph.facebook.com/{api_version}/{ig_user_id}",
            params={"fields": "id,username", "access_token": token},
            timeout=(5, 20),
        )
    except requests.RequestException as exc:
        return {"ok": False, "error": f"Instagram Graph preflight request failed: {exc}"}

    try:
        data = resp.json()
    except ValueError:
        return {
            "ok": False,
            "error": f"Instagram Graph preflight returned non-JSON response: {resp.status_code}",
        }

    if resp.status_code >= 400 or "error" in data:
        graph_error = data.get("error") if isinstance(data.get("error"), dict) else {}
        return {
            "ok": False,
            "error": _friendly_graph_error(resp.status_code, graph_error),
            "graph_error": graph_error,
        }

    return {
        "ok": True,
        "id": data.get("id"),
        "username": data.get("username"),
    }


def publish_carousel(image_paths: list[str], caption: str, output_dir: str) -> dict:
    """Publish a carousel using Instagram Content Publishing API."""
    from tools.publishing_policy import carousels_enabled
    if not carousels_enabled():
        raise InstagramGraphError("Carousel publishing is paused by the reels-only policy")
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    publish_paths = [_ensure_jpeg(path) for path in image_paths]
    image_urls = [_public_media_url(path, output_dir) for path in publish_paths]
    base_url = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    if len(image_urls) == 1:
        console.print("   Publishing single image through Instagram Graph API...")
        media_id = _create_media_container(
            f"{base_url}/media",
            token,
            {
                "image_url": image_urls[0],
                "caption": prepare_instagram_caption(caption)[:2200],
            },
        )
        _wait_until_ready(media_id, token, api_version)
        resp = requests.post(
            f"{base_url}/media_publish",
            data={"creation_id": media_id, "access_token": token},
            timeout=(5, 30),
        )
        data = _json_or_error(resp)
        published_id = data.get("id")
        if not published_id:
            raise InstagramGraphError(f"Publish succeeded without media id: {data}")

        console.print(f"   Published Instagram media id: {published_id}")
        return {"posted": True, "instagram_media_id": published_id}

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
            "caption": prepare_instagram_caption(caption)[:2200],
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


def publish_story(image_path: str, output_dir: str, prepare: bool = True) -> dict:
    """Publish the carousel cover as a dedicated 9:16 Instagram Story."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    story_path = _prepare_story_image(image_path, output_dir) if prepare else _ensure_jpeg(image_path)
    story_url = _public_media_url(story_path, output_dir)
    base_url = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    console.print("   Publishing cover as Instagram Story...")
    container_id = _create_media_container(
        f"{base_url}/media",
        token,
        {"image_url": story_url, "media_type": "STORIES"},
    )
    resp = requests.post(
        f"{base_url}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=(5, 30),
    )
    data = _json_or_error(resp)
    media_id = data.get("id")
    if not media_id:
        raise InstagramGraphError(f"Story publish succeeded without media id: {data}")

    console.print(f"   Published Instagram Story id: {media_id}")
    return {
        "story_posted": True,
        "instagram_story_media_id": media_id,
        "story_image_path": story_path,
    }


def publish_reel(video_path: str, caption: str, output_dir: str, *, cover_path: str | None = None) -> dict:
    """Publish a vertical MP4 as an Instagram Reel."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    video_url = _public_media_url(video_path, output_dir)
    base_url = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    console.print("   Publishing video as Instagram Reel...")
    cover_fields = {"cover_url": _public_media_url(_ensure_jpeg(cover_path), output_dir)} if cover_path else {}
    container_id = _create_media_container(
        f"{base_url}/media",
        token,
        {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": prepare_instagram_caption(caption)[:2200],
            "share_to_feed": "true",
            **cover_fields,
        },
    )
    resp = requests.post(
        f"{base_url}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=(5, 30),
    )
    data = _json_or_error(resp)
    media_id = data.get("id")
    if not media_id:
        raise InstagramGraphError(f"Reel publish succeeded without media id: {data}")

    console.print(f"   Published Instagram Reel id: {media_id}")
    return {"reel_posted": True, "instagram_reel_media_id": media_id}


def publish_video_story(video_path: str, output_dir: str) -> dict:
    """Publish a vertical MP4 as an Instagram Story."""
    return publish_video_story_url(_public_media_url(video_path, output_dir))


def publish_video_story_url(video_url: str) -> dict:
    """Publish a video hosted at a public HTTPS URL."""
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    if not video_url.startswith("https://"):
        raise InstagramGraphError("Story video requires a public HTTPS URL")
    base_url = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    console.print("   Publishing video as Instagram Story...")
    container_id = _create_media_container(
        f"{base_url}/media",
        token,
        {"media_type": "STORIES", "video_url": video_url},
    )
    resp = requests.post(
        f"{base_url}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=(5, 30),
    )
    data = _json_or_error(resp)
    media_id = data.get("id")
    if not media_id:
        raise InstagramGraphError(f"Video Story publish succeeded without media id: {data}")

    console.print(f"   Published Instagram video Story id: {media_id}")
    return {"video_story_posted": True, "instagram_video_story_media_id": media_id}


def _prepare_story_image(image_path: str, output_dir: str) -> str:
    """Create a polished 1080x1920 Story while preserving the full cover."""
    source_path = Path(image_path)
    destination = Path(output_dir) / "story_cover.jpg"

    with Image.open(source_path) as source:
        source = source.convert("RGB")

        background = source.copy()
        background_ratio = max(1080 / background.width, 1920 / background.height)
        background = background.resize(
            (
                int(background.width * background_ratio),
                int(background.height * background_ratio),
            ),
            Image.Resampling.LANCZOS,
        )
        left = (background.width - 1080) // 2
        top = (background.height - 1920) // 2
        background = background.crop((left, top, left + 1080, top + 1920))
        background = background.filter(ImageFilter.GaussianBlur(radius=32))

        shade = Image.new("RGBA", (1080, 1920), (0, 0, 0, 135))
        canvas = background.convert("RGBA")
        canvas.alpha_composite(shade)

        cover = source.copy()
        cover.thumbnail((960, 1200), Image.Resampling.LANCZOS)
        cover_x = (1080 - cover.width) // 2
        cover_y = 285

        shadow = Image.new("RGBA", (cover.width + 36, cover.height + 36), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        shadow_draw.rectangle(
            (18, 18, cover.width + 18, cover.height + 18),
            fill=(0, 0, 0, 165),
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))
        canvas.alpha_composite(shadow, (cover_x - 18, cover_y - 18))
        canvas.paste(cover, (cover_x, cover_y))

        draw = ImageDraw.Draw(canvas)
        label_font = _story_font(42)
        cta_font = _story_font(30)
        draw.text(
            (540, 120),
            "NEW POST",
            font=label_font,
            fill=(255, 255, 255, 255),
            anchor="ma",
        )
        draw.text(
            (540, 1720),
            "READ THE FULL POST",
            font=cta_font,
            fill=(255, 255, 255, 235),
            anchor="ma",
        )
        draw.text(
            (540, 1780),
            "@cronispherenews",
            font=cta_font,
            fill=(255, 210, 74, 255),
            anchor="ma",
        )
        canvas.convert("RGB").save(destination, format="JPEG", quality=94, optimize=True)

    return str(destination)


def _story_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = ASSETS_DIR / "Roboto-Bold.ttf"
    try:
        return ImageFont.truetype(str(font_path), size)
    except Exception:
        return ImageFont.load_default()


def _create_media_container(endpoint: str, token: str, payload: dict[str, str]) -> str:
    resp = requests.post(endpoint, data={**payload, "access_token": token}, timeout=(5, 30))
    data = _json_or_error(resp)
    creation_id = data.get("id")
    if not creation_id:
        raise InstagramGraphError(f"Container create succeeded without id: {data}")
    if "video_url" in payload:
        _wait_until_ready(
            creation_id,
            token,
            os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip(),
            attempts=120,
            delay_seconds=5,
        )
    else:
        _wait_until_ready(creation_id, token, os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip())
    return creation_id


def _wait_until_ready(
    container_id: str,
    token: str,
    api_version: str,
    attempts: int = 20,
    delay_seconds: int = 3,
) -> None:
    status_url = f"https://graph.facebook.com/{api_version}/{container_id}"
    for _ in range(attempts):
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
        time.sleep(delay_seconds)
    raise InstagramGraphError(f"Timed out waiting for media container {container_id}")


def _public_media_url(image_path: str, output_dir: str) -> str:
    public_url = (os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_URL") or "").rstrip("/")
    secret = os.getenv("PUBLIC_MEDIA_SECRET") or os.getenv("TELEGRAM_WEBHOOK_SECRET")
    if not public_url or not secret:
        raise InstagramGraphError("Missing RENDER_EXTERNAL_URL/PUBLIC_URL or PUBLIC_MEDIA_SECRET")

    root = Path("output").resolve()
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


def _friendly_graph_error(status_code: int, graph_error: dict) -> str:
    code = graph_error.get("code")
    subcode = graph_error.get("error_subcode")
    message = str(graph_error.get("message") or "Unknown Instagram Graph error")
    if code == 190:
        message = (
            "Instagram Graph token expired or invalid. Refresh IG_GRAPH_ACCESS_TOKEN "
            "on Render, then rerun the slot."
        )
    return f"{message} (http={status_code}, code={code}, subcode={subcode})"
