from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image
from rich.console import Console

console = Console()


def fetch_background_images(query: str, count: int = 3, output_dir: str | Path = "output/images") -> list[str]:
    """Fetch image backgrounds from API providers, with no browser dependency."""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    providers = [p.strip().lower() for p in os.getenv("IMAGE_PROVIDERS", "pexels,pixabay").split(",") if p.strip()]
    candidates: list[str] = []
    search_queries = _image_search_queries(query)

    for search_query in search_queries:
        for provider in providers:
            if provider == "pexels":
                candidates.extend(_search_pexels(search_query, count * 3))
            elif provider == "pixabay":
                candidates.extend(_search_pixabay(search_query, count * 3))

            if len(candidates) >= count * 3:
                break
        if len(candidates) >= count * 3:
            break

    paths: list[str] = []
    seen: set[str] = set()
    for url in candidates:
        if url in seen:
            continue
        seen.add(url)

        try:
            path = _download_image(url, output_path / f"api_img_{len(paths) + 1}{_extension_for_url(url)}")
        except Exception as exc:
            console.print(f"   [dim]Image download skipped: {exc}[/dim]")
            continue

        paths.append(str(path.resolve()))
        if len(paths) >= count:
            break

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


def _extension_for_url(url: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        return ".jpg" if suffix == ".jpeg" else suffix
    return ".jpg"
