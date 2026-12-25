from __future__ import annotations

import os
import re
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


class InstagramReceiptError(InstagramGraphError):
    """Safe category for a failed read. Provider text is not logged."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"Instagram receipt lookup failed ({reason})")


def _publish_request(url, *, allow_outside_window=False, **kwargs):
    from tools.publishing_window import require_window
    if not allow_outside_window:
        require_window()  # Immediately before the irreversible publish, not upload.
    return requests.post(url, **kwargs)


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
    from tools.prepublish_qa import check_carousel
    check_carousel(output_dir, image_paths, caption)
    from tools.delivery_queue import defer, TZ
    from datetime import datetime
    deferred = defer(output_dir, "carousel", datetime.now(TZ).date().isoformat(),
                     os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_CONTENT_LOG_TOKEN", ""))
    if deferred:
        return {**deferred, "posted": False}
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
        resp = _publish_request(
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

    resp = _publish_request(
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
    resp = _publish_request(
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


def publish_reel(video_path: str, caption: str, output_dir: str, *, cover_path: str | None = None, qa: str = 'footage', hot_send=None, files_send=None,
                 require_separate_cover=False, verify_cover_send=None, exact_caption=False,
                 before_provider_send=None, allow_outside_window=None, ai_disclosure=False) -> dict:
    """Publish a vertical MP4 as an Instagram Reel."""
    # Exact-caption callers retain their default. The authenticated Fresh Hot
    # manual route explicitly permits an on-demand send outside the schedule.
    if allow_outside_window is None:
        allow_outside_window = exact_caption
    if allow_outside_window and not exact_caption:
        raise ValueError("Outside-window Reel publishing requires the legacy exact-caption route")
    if os.getenv("CRONISPHERE_REEL_CUTOVER") == "1" and not exact_caption:
        raise InstagramGraphError("Use the Hot News Run workflow")
    from tools.prepublish_qa import check_reel, check_drawn_reel
    if qa == "hot_white":
        from tools import hot_white_canary as hot

        hot.require_delivery()
        if not callable(hot_send) or not hot.delivery_enabled():
            raise ValueError("White Hot publication is disabled")
        now = hot.current_time()
        folder = Path(output_dir)
        day = now.date().isoformat()
        artifact = hot.validate(folder, day, now=now)
        hot.receiver_approval(folder, artifact, day, now, None)
        if (artifact["video"], artifact["caption"], artifact["cover"]) != (video_path, caption, cover_path):
            raise ValueError("Provider paths differ from the approved white Hot export")
        checked = artifact["qa"]
    elif qa == "files_white":
        from tools import files_white
        if not callable(files_send) or not files_white.receiver_enabled():
            raise ValueError("White Files publication is disabled")
        artifact = files_send()
        if (artifact["qa"].get("kind") != files_white.FORMAT
                or (artifact["video"], artifact["caption"], artifact["cover"]) != (video_path, caption, cover_path)):
            raise ValueError("Provider paths differ from the approved White Files export")
        checked = artifact["qa"]
    else:
        if qa not in {"footage", "drawn"}:
            raise ValueError("Unsupported Reel QA mode")
        checked = (check_drawn_reel if qa == "drawn" else check_reel)(
            output_dir, video_path=video_path, caption=caption, cover_path=cover_path)
    from tools.brand import CURRENT_THING
    from tools.brand_current import require_approved_for_publish
    current_brand = isinstance(checked, dict) and checked.get('brand') == CURRENT_THING
    require_approved_for_publish(current_brand)
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    api_version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()

    if not token or not ig_user_id:
        raise InstagramGraphError("Missing IG_GRAPH_ACCESS_TOKEN or IG_GRAPH_USER_ID")

    if exact_caption and (not require_separate_cover or len(caption) > 2200):
        raise InstagramGraphError("Exact Reel captions require the separate-cover route and a valid length")
    # The exact-caption Hot route requires both the distinct JPEG and its
    # final-send callback; do not inherit legacy resumable transport.
    resumable = not exact_caption and os.getenv("IG_VIDEO_UPLOAD_MODE", "url") == "resumable"
    if require_separate_cover and (not cover_path or resumable):
        raise InstagramGraphError("Rotating photo-card requires a separate URL-mode cover")
    if require_separate_cover and not callable(verify_cover_send):
        raise InstagramGraphError("Rotating photo-card requires its final publish reservation")
    if resumable:
        if qa in {"hot_white", "files_white"}:
            raise InstagramGraphError("White cards require URL upload to preserve the separate cover")
        if qa == 'drawn' and cover_path:
            raise InstagramGraphError('Drawn reels need URL upload to preserve their separate cover')
        if current_brand:
            raise InstagramGraphError('Current Thing reels need URL upload to preserve the 1.2-second cover')
        # Recover from media-host outages without changing the reviewed cover.
        # The validated opening hold is also the Reels thumbnail.
        if cover_path:
            import shutil
            from tools.reel_credits import verify_card_frame
            verify_card_frame(Path(video_path), Path(cover_path), shutil.which("ffmpeg"),
                              at_seconds=0, filename="upload_cover_frame.png")
        disclosure = {"ai_disclosure": True} if ai_disclosure else {}
        media_id = _publish_video_file(video_path, "REELS", caption=caption,
                                       before_provider_send=before_provider_send, **disclosure)
        return {"reel_posted": True, "instagram_reel_media_id": media_id}

    if qa in {"hot_white", "files_white"}:
        from tools.publishing_window import require_window

        if not allow_outside_window:
            require_window()
        (hot_send if qa == "hot_white" else files_send)()
    if before_provider_send:
        before_provider_send()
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
            "caption": caption if exact_caption else prepare_instagram_caption(caption)[:2200],
            "share_to_feed": "true",
            **({"is_ai_generated": "true"} if ai_disclosure else {}),
            **cover_fields,
        },
    )
    if qa in {"hot_white", "files_white"}:
        if not allow_outside_window:
            require_window()
        (hot_send if qa == "hot_white" else files_send)()
    if require_separate_cover:
        verify_cover_send()
    if before_provider_send:
        before_provider_send()
    resp = _publish_request(
        f"{base_url}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=(5, 30),
        allow_outside_window=allow_outside_window,
    )
    data = _json_or_error(resp)
    media_id = data.get("id")
    if not media_id:
        raise InstagramGraphError(f"Reel publish succeeded without media id: {data}")

    console.print(f"   Published Instagram Reel id: {media_id}")
    return {"reel_posted": True, "instagram_reel_media_id": media_id}


def publish_video_story(video_path: str, output_dir: str) -> dict:
    """Publish a vertical MP4 as an Instagram Story."""
    if os.getenv("IG_VIDEO_UPLOAD_MODE", "url") == "resumable":
        media_id = _publish_video_file(video_path, "STORIES")
        return {"video_story_posted": True, "instagram_video_story_media_id": media_id}
    return publish_video_story_url(_public_media_url(video_path, output_dir))


def _publish_video_file(video_path: str, media_type: str, *, caption="", before_provider_send=None,
                        ai_disclosure=False) -> str:
    """Meta's direct file upload. Callers retain their durable publish intent.

    Never retry media_publish after an ambiguous response. The caller reconciles
    its existing intent instead. Credentials are sent only to Meta's upload host.
    https://github.com/fbsamples/reels_publishing_apis/tree/main/insta_reels_publishing_api_sample
    """
    from urllib.parse import urlparse
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    user = os.getenv("IG_GRAPH_USER_ID", "").strip()
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    if not token or not user or media_type not in {"REELS", "STORIES"}:
        raise InstagramGraphError("Missing Instagram credentials or unsupported video type")
    path = Path(video_path)
    size = path.stat().st_size
    if not 0 < size <= 1_000_000_000:
        raise InstagramGraphError("Video file size is outside the upload limit")
    base = f"https://graph.facebook.com/{version}/{user}"
    payload = {"media_type": media_type, "upload_type": "resumable", "access_token": token}
    if media_type == "REELS":
        payload.update(caption=prepare_instagram_caption(caption)[:2200],
                       share_to_feed="true", thumb_offset="0")
        if ai_disclosure:
            payload["is_ai_generated"] = "true"
    if before_provider_send:
        before_provider_send()
    created = _json_or_error(requests.post(base + "/media", data=payload, timeout=(5, 30)))
    container = str(created.get("id", ""))
    uri = str(created.get("uri", ""))
    target = urlparse(uri)
    if (not container.isdigit() or target.scheme != "https"
            or target.hostname != "rupload.facebook.com" or target.port not in {None, 443}
            or target.username or target.password):
        raise InstagramGraphError("Meta did not return a valid direct-upload session")
    with path.open("rb") as stream:
        uploaded = _json_or_error(requests.post(uri, data=stream, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
            "Content-Type": "application/octet-stream"}, timeout=(5, 120), allow_redirects=False))
    if uploaded.get("success") is not True:
        raise InstagramGraphError("Meta did not acknowledge the video upload")
    _wait_until_ready(container, token, version, attempts=120, delay_seconds=5)
    if before_provider_send:
        before_provider_send()
    published = _json_or_error(_publish_request(base + "/media_publish",
        data={"creation_id": container, "access_token": token}, timeout=(5, 30)))
    if not published.get("id"):
        raise InstagramGraphError("Publish response has no media ID; reconcile before retrying")
    return str(published["id"])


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
    resp = _publish_request(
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
        if status == "FINISHED":
            return
        if status in {"ERROR", "EXPIRED", "PUBLISHED"} or status not in {"IN_PROGRESS", "FINISHED"}:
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


def _receipt_request(path, params):
    token = os.getenv("IG_GRAPH_ACCESS_TOKEN", "").strip()
    if not token:
        raise InstagramReceiptError("token_unavailable")
    version = os.getenv("IG_GRAPH_API_VERSION", "v23.0").strip()
    try:
        response = requests.get(f"https://graph.facebook.com/{version}/{path}",
                                headers={"Authorization": f"Bearer {token}"}, params=params, timeout=(5, 25))
    except requests.RequestException:
        raise InstagramReceiptError("connection_failed") from None
    try:
        data = response.json()
    except ValueError:
        raise InstagramReceiptError("invalid_response") from None
    if not isinstance(data, dict):
        raise InstagramReceiptError("invalid_response")
    if not response.ok or "error" in data:
        error = data.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if code == 190 or response.status_code == 401:
            raise InstagramReceiptError("token_rejected")
        if code in (10, 200) or response.status_code == 403:
            raise InstagramReceiptError("permission_denied")
        if code in (4, 17, 32, 613, 80002) or response.status_code == 429:
            raise InstagramReceiptError("rate_limited")
        raise InstagramReceiptError("provider_rejected_request")
    return data


def recent_reel_receipts(cutoff, *, include_feed=False):
    """Read actual Reel IDs, optionally including feed posts for story matching."""
    from datetime import datetime

    user = os.getenv("IG_GRAPH_USER_ID", "").strip()
    if not user:
        raise InstagramGraphError("Instagram account is unavailable")
    params = {"fields": "id,caption,timestamp,media_product_type,permalink", "limit": 100}
    receipts = []
    for _ in range(5):
        result = _receipt_request(f"{user}/media", params)
        data = result.get("data")
        if not isinstance(data, list):
            raise InstagramGraphError("Instagram did not return verifiable account history")
        for item in data:
            try:
                # Graph emits offsets such as +0000. Render's Python 3.10
                # needs a colon in the offset, unlike the Actions runner.
                iso = item["timestamp"].replace("Z", "+00:00")
                stamp = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso))
                if stamp.tzinfo is None:
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError):
                raise InstagramReceiptError("invalid_media_timestamp") from None
            if stamp >= cutoff:
                media_type = item.get("media_product_type")
                if not media_type:
                    raise InstagramGraphError("Instagram receipt has no verifiable media type")
                if media_type == "REELS" or include_feed and media_type == "FEED":
                    receipts.append({**item, "timestamp": stamp})
        paging = result.get("paging") or {}
        if not paging.get("next") or (data and stamp < cutoff):
            return receipts
        cursor = (paging.get("cursors") or {}).get("after")
        if not cursor or cursor == params.get("after"):
            break
        params["after"] = cursor
    raise InstagramGraphError("Account history could not be read through the required cutoff")


def reel_permalink(media_id):
    if not str(media_id).isdecimal():
        raise InstagramGraphError("Instagram media ID is invalid")
    result = _receipt_request(str(media_id), {"fields": "id,permalink"})
    if result.get("id") != str(media_id) or not str(result.get("permalink", "")).startswith("https://www.instagram.com/"):
        raise InstagramGraphError("Instagram did not confirm a permalink for this receipt")
    return result["permalink"]
