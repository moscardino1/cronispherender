from __future__ import annotations

import os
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

    for provider in providers:
        if provider == "pexels":
            candidates.extend(_search_pexels(query, count * 3))
        elif provider == "pixabay":
            candidates.extend(_search_pixabay(query, count * 3))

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
