from __future__ import annotations

import hashlib
import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image
from rich.console import Console

console = Console()
IMAGE_HISTORY_PATH = Path(os.getenv("CRONISPHERE_IMAGE_HISTORY_PATH", "data/image_history.json"))


def fetch_background_images(query: str, count: int = 3, output_dir: str | Path = "output/images") -> list[str]:
    """Fetch image backgrounds from API providers, with no browser dependency."""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    providers = [p.strip().lower() for p in os.getenv("IMAGE_PROVIDERS", "pexels,pixabay").split(",") if p.strip()]
    candidates: list[dict[str, str]] = []
    search_queries = _image_search_queries(query)
    recent_records = _recent_image_records()
    recent_url_keys = {
        str(record.get("url_key") or _normalize_image_url(str(record.get("url") or "")))
        for record in recent_records
        if record.get("url") or record.get("url_key")
    }
    recent_identity_keys = {
        str(record.get("identity_key") or _image_identity_key(str(record.get("url") or ""), str(record.get("provider") or "")))
        for record in recent_records
        if record.get("identity_key") or record.get("url")
    }
    recent_identity_keys.discard("")
    recent_hashes = {
        str(record.get("sha256"))
        for record in recent_records
        if record.get("sha256")
    }

    for search_query in search_queries:
        for provider in providers:
            if provider == "pexels":
                urls = _search_pexels(search_query, count * 4)
            elif provider == "pixabay":
                urls = _search_pixabay(search_query, count * 4)
            else:
                urls = []
            candidates.extend(
                {"url": url, "provider": provider, "query": search_query}
                for url in urls
                if url
            )

            if len(candidates) >= count * 5:
                break
        if len(candidates) >= count * 5:
            break

    paths: list[str] = []
    seen: set[str] = set()
    selected_records: list[dict[str, str]] = []
    for candidate in candidates:
        url = candidate["url"]
        url_key = _normalize_image_url(url)
        identity_key = _image_identity_key(url, candidate.get("provider", ""))
        if identity_key and identity_key in recent_identity_keys:
            console.print("   [dim]Image candidate skipped: same provider asset used recently.[/dim]")
            continue
        if url_key in recent_url_keys:
            console.print("   [dim]Image candidate skipped: seen in recent days.[/dim]")
            continue
        seen_key = identity_key or url_key
        if seen_key in seen:
            continue
        seen.add(seen_key)

        try:
            path = _download_image(url, output_path / f"api_img_{len(paths) + 1}{_extension_for_url(url)}")
        except Exception as exc:
            console.print(f"   [dim]Image download skipped: {exc}[/dim]")
            continue

        content_hash = _file_sha256(path)
        if content_hash in recent_hashes:
            console.print("   [dim]Image candidate skipped: duplicate file hash from recent days.[/dim]")
            try:
                path.unlink()
            except OSError:
                pass
            continue

        paths.append(str(path.resolve()))
        record = {
            "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "slot": os.getenv("CRONISPHERE_SCHEDULED_SLOT", "").strip(),
            "topic": str(query or ""),
            "provider": candidate.get("provider", ""),
            "query": candidate.get("query", ""),
            "url": url,
            "url_key": url_key,
            "identity_key": identity_key,
            "sha256": content_hash,
            "path": str(path.resolve()),
        }
        selected_records.append(record)
        if identity_key:
            recent_identity_keys.add(identity_key)
        recent_url_keys.add(url_key)
        recent_hashes.add(content_hash)
        if len(paths) >= count:
            break

    if selected_records:
        _write_image_sidecar(output_path, selected_records)
        _record_image_history(selected_records)

    if not paths:
        console.print("   [yellow]No API background images found; using generated editorial backgrounds.[/yellow]")

    return paths


def _image_search_queries(query: str) -> list[str]:
    cleaned = _clean_image_query(query)
    normalized = cleaned.lower()
    slot = os.getenv("CRONISPHERE_SCHEDULED_SLOT", "").lower()
    slot_queries = _slot_image_queries(slot)
    queries = [] if slot_queries else ([cleaned] if cleaned else [])

    targeted: list[str] = [*slot_queries]
    if any(term in normalized for term in ("apple", "jony ive", "device", "hardware")) and "openai" in normalized:
        targeted.extend(["OpenAI Apple hardware device", "AI hardware device design"])
    if any(term in normalized for term in ("nvidia", "asml", "chip", "semiconductor")):
        targeted.extend(["AI semiconductor chip", "semiconductor factory technology"])
    if any(term in normalized for term in ("data center", "compute", "cloud", "server")):
        targeted.extend(["data center servers", "cloud computing servers"])
    if any(term in normalized for term in ("cybersecurity", "security", "hack")):
        targeted.extend(["cybersecurity operations center", "computer security monitoring"])
    if any(term in normalized for term in ("robot", "robotics", "automation")):
        targeted.extend(["robotics laboratory", "industrial robot technology"])
    if any(term in normalized for term in ("openai", "anthropic", "claude", "chatgpt", "llm", "artificial intelligence", "ai ")):
        targeted.extend(["artificial intelligence data center", "machine learning technology"])

    if slot in {"ai_lunch", "tech_signal"}:
        targeted.extend(["artificial intelligence technology", "data center servers", "semiconductor chip"])
    elif slot in {"night_dossier", "daily_editorial"}:
        targeted.extend(["technology infrastructure no people", "server racks no people", "semiconductor wafer macro"])

    return _dedupe_queries([*queries, *targeted, "technology infrastructure", "business technology"])


def _slot_image_queries(slot: str) -> list[str]:
    if slot == "night_dossier":
        return [
            "cybersecurity operations center screens no people",
            "data center server racks dark no people",
            "semiconductor wafer macro no people",
            "AI governance documents technology no people",
        ]
    if slot == "daily_editorial":
        return [
            "data center server racks no people",
            "technology infrastructure cables no people",
            "semiconductor wafer macro no people",
            "financial data screens no people",
        ]
    return []


def _clean_image_query(query: str) -> str:
    text = re.sub(r"^[^:]{0,80}:\s*", "", str(query or "")).strip()
    text = re.sub(r"\s+-\s+[A-Z][A-Za-z0-9 .&]{2,}$", "", text).strip()
    text = re.sub(r"[^\w\s$%.'-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    return " ".join(words[:10])


def _dedupe_queries(queries: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for query in queries:
        cleaned = re.sub(r"\s+", " ", query).strip()
        key = cleaned.lower()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result[:8]


def _search_pexels(query: str, limit: int) -> list[str]:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []

    console.print(f"   [dim]Searching Pexels images: '{query}'...[/dim]")
    resp = requests.get(
        "https://api.pexels.com/v1/search",
        headers={"Authorization": api_key},
        params={"query": query, "per_page": min(max(limit, 1), 30), "orientation": "portrait"},
        timeout=(5, 15),
    )
    resp.raise_for_status()
    photos = resp.json().get("photos", [])
    return [p.get("src", {}).get("large2x") or p.get("src", {}).get("large") for p in photos if p.get("src")]


def _search_pixabay(query: str, limit: int) -> list[str]:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []

    console.print(f"   [dim]Searching Pixabay images: '{query}'...[/dim]")
    resp = requests.get(
        "https://pixabay.com/api/",
        params={
            "key": api_key,
            "q": query,
            "image_type": "photo",
            "orientation": "vertical",
            "safesearch": "true",
            "per_page": min(max(limit, 3), 50),
        },
        timeout=(5, 15),
    )
    resp.raise_for_status()
    return [hit.get("largeImageURL") or hit.get("webformatURL") for hit in resp.json().get("hits", [])]


def _download_image(url: str, destination: Path) -> Path:
    if not url:
        raise ValueError("empty image URL")

    resp = requests.get(url, headers={"User-Agent": "CronisphereNews/1.0"}, timeout=(5, 20))
    resp.raise_for_status()
    destination.write_bytes(resp.content)

    with Image.open(destination) as img:
        img.verify()

    return destination


def _write_image_sidecar(output_path: Path, records: list[dict[str, str]]) -> None:
    try:
        (output_path / "image_sources.json").write_text(
            json.dumps({"images": records}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def _record_image_history(records: list[dict[str, str]]) -> None:
    try:
        IMAGE_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        history = _read_json(IMAGE_HISTORY_PATH)
        images = history.get("images") if isinstance(history.get("images"), list) else []
        images.extend(records)
        cutoff = datetime.now(timezone.utc) - timedelta(days=14)
        images = [
            image
            for image in images
            if isinstance(image, dict) and (_record_time(image) or datetime.now(timezone.utc)) >= cutoff
        ][-500:]
        temp_path = IMAGE_HISTORY_PATH.with_suffix(".json.tmp")
        temp_path.write_text(json.dumps({"images": images}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(IMAGE_HISTORY_PATH)
    except OSError:
        pass


def _recent_image_records(lookback_days: int | None = None) -> list[dict[str, str]]:
    if lookback_days is None:
        try:
            days = int(os.getenv("CRONISPHERE_IMAGE_REUSE_LOOKBACK_DAYS", "14"))
        except ValueError:
            days = 14
    else:
        days = lookback_days
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(days, 1))
    records: list[dict[str, str]] = []
    for image in _read_json(IMAGE_HISTORY_PATH).get("images", []):
        if isinstance(image, dict) and (_record_time(image) or datetime.min.replace(tzinfo=timezone.utc)) >= cutoff:
            records.append(image)

    post_history = _read_json(Path("data/post_history.json"))
    for post in post_history.get("posts", []):
        if not isinstance(post, dict):
            continue
        post_time = _record_time(post)
        if post_time and post_time < cutoff:
            continue
        images = post.get("images") if isinstance(post.get("images"), list) else []
        for image in images:
            if isinstance(image, dict):
                records.append(image)
    records.extend(_local_output_image_records(cutoff))
    records.extend(_github_post_history_image_records(cutoff))
    return records


def _local_output_image_records(cutoff: datetime) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    output_root = Path(os.getenv("CRONISPHERE_OUTPUT_ROOT", "output"))
    for path in output_root.glob("*/api/image_sources.json"):
        data = _read_json(path)
        images = data.get("images") if isinstance(data.get("images"), list) else []
        for image in images:
            if not isinstance(image, dict):
                continue
            record_time = _record_time(image)
            if record_time and record_time < cutoff:
                continue
            records.append(image)
    return records


def _github_post_history_image_records(cutoff: datetime) -> list[dict[str, str]]:
    token = os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
    repo = os.getenv("GITHUB_CONTENT_LOG_REPO") or os.getenv("GITHUB_REPOSITORY", "")
    branch = os.getenv("GITHUB_CONTENT_LOG_BRANCH", "main").strip()
    path = os.getenv("GITHUB_CONTENT_LOG_PATH", "data/post_history.json").strip()
    if not token or not repo or not branch or not path:
        return []

    api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        response = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=(5, 10))
        response.raise_for_status()
        history = _github_history_from_response(response)
    except (requests.RequestException, json.JSONDecodeError, ValueError):
        return []

    records: list[dict[str, str]] = []
    posts = history.get("posts") if isinstance(history.get("posts"), list) else []
    for post in posts:
        if not isinstance(post, dict):
            continue
        post_time = _record_time(post)
        if post_time and post_time < cutoff:
            continue
        images = post.get("images") if isinstance(post.get("images"), list) else []
        for image in images:
            if isinstance(image, dict):
                records.append(image)
    return records


def _github_history_from_response(response: requests.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = json.loads(response.text)
    if isinstance(data, dict) and isinstance(data.get("posts"), list):
        return data
    if isinstance(data, dict) and isinstance(data.get("content"), str):
        raw_content = base64.b64decode(str(data.get("content")).encode("ascii"), validate=False)
        decoded = json.loads(raw_content.decode("utf-8"))
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _record_time(record: dict) -> datetime | None:
    value = str(record.get("recorded_at") or record.get("published_at") or "")
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _normalize_image_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    return f"{host}{path}".lower()


def _image_identity_key(url: str, provider: str = "") -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = re.sub(r"/+", "/", parsed.path).rstrip("/").lower()
    provider = provider.strip().lower()

    pexels_match = re.search(r"/photos/(\d+)/", path)
    if provider == "pexels" or "pexels.com" in host:
        if pexels_match:
            return f"pexels:{pexels_match.group(1)}"

    pixabay_match = re.search(r"_(\d{5,})(?:_[0-9]+)?\.(?:jpg|jpeg|png|webp)$", path)
    if provider == "pixabay" or "pixabay.com" in host:
        if pixabay_match:
            return f"pixabay:{pixabay_match.group(1)}"

    return _normalize_image_url(url)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extension_for_url(url: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        return ".jpg" if suffix == ".jpeg" else suffix
    return ".jpg"
