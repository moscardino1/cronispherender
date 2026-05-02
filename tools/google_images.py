"""
tools/google_images.py
Fetch images from Search Engines using Playwright.
Supports Google, Bing, and DuckDuckGo.
"""

from __future__ import annotations
import os
import random
import asyncio
import urllib.request
import urllib.parse
from pathlib import Path
from rich.console import Console

console = Console()

async def fetch_google_images(query: str, count: int = 3, output_dir: str | Path = "output/images") -> list[str]:
    """
    Search Images using Playwright. Tries Google, Bing, then DuckDuckGo.
    """
    from playwright.async_api import async_playwright

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    
    local_paths = []
    
    async with async_playwright() as p:
        # Launch with a more "normal" browser feel
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            locale="it-IT",
            extra_http_headers={
                "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
                "Referer": "https://www.google.com/"
            }
        )
        page = await context.new_page()
        
        found_urls = []

        # ── Strategy 1: Bing Images (often more scraper-friendly) ────────────
        console.print(f"   [dim]🔍 Ricerca Immagini (Bing): '{query}'...[/dim]")
        try:
            bing_url = f"https://www.bing.com/images/search?q={urllib.parse.quote(query)}&safeSearch=Moderate"
            await page.goto(bing_url, wait_until="domcontentloaded", timeout=15000)
            
            # Wait for results
            await page.wait_for_selector("a.iusc", timeout=10000)
            
            import json
            links = await page.query_selector_all("a.iusc")
            for link in links:
                m_attr = await link.get_attribute("m")
                if m_attr:
                    try:
                        m_data = json.loads(m_attr)
                        murl = m_data.get("murl")
                        if murl and murl.startswith("http"):
                            found_urls.append(murl)
                    except Exception:
                        continue
                if len(found_urls) >= count * 4: break
        except Exception as e:
            console.print(f"   [dim]⚠ Bing fallito: {e}[/dim]")

        # ── Strategy 2: Google Images (udm=2) ───────────────────────────────
        if not found_urls:
            console.print(f"   [dim]🔍 Ricerca Immagini (Google): '{query}'...[/dim]")
            try:
                google_url = f"https://www.google.it/search?q={urllib.parse.quote(query)}&udm=2&hl=it"
                await page.goto(google_url, wait_until="domcontentloaded", timeout=15000)
                
                # Handle consent
                consent_names = ["Accetto tutto", "Accetto", "Acconsento", "I agree", "Accept all"]
                for name in consent_names:
                    btn = page.get_by_role("button", name=name).first
                    if await btn.is_visible(timeout=3000):
                        await btn.click()
                        await asyncio.sleep(1)
                        break
                
                imgs = await page.query_selector_all("img")
                for img in imgs:
                    src = await img.get_attribute("src") or await img.get_attribute("data-src")
                    if src and src.startswith("http") and ("gstatic.com" in src or "googleusercontent.com" in src):
                        found_urls.append(src)
                    if len(found_urls) >= count * 4: break
            except Exception as e:
                console.print(f"   [dim]⚠ Google fallito: {e}[/dim]")

        # ── Strategy 3: DuckDuckGo ──────────────────────────────────────────
        if not found_urls:
            console.print(f"   [dim]🔍 Ricerca Immagini (DuckDuckGo): '{query}'...[/dim]")
            try:
                ddg_url = f"https://duckduckgo.com/?q={urllib.parse.quote(query)}&iax=images&ia=images"
                await page.goto(ddg_url, wait_until="networkidle", timeout=15000)
                
                # Scroll to trigger JS loading
                await page.mouse.wheel(0, 1000)
                await asyncio.sleep(2)
                
                imgs = await page.query_selector_all("img")
                for img in imgs:
                    src = await img.get_attribute("src")
                    if src and not src.startswith("data:"):
                        if src.startswith("//"): src = "https:" + src
                        if "duckduckgo.com" in src or src.startswith("http"):
                            found_urls.append(src)
                    if len(found_urls) >= count * 4: break
            except Exception as e:
                console.print(f"   [dim]⚠ DuckDuckGo fallito: {e}[/dim]")

        await browser.close()
        
        if not found_urls:
            console.print(f"   [red]❌ Nessuna immagine trovata in tutti i motori di ricerca.[/red]")
            return []

        # Download
        random.shuffle(found_urls)
        download_count = 0
        for url in found_urls:
            if download_count >= count: break
            try:
                # Basic extension detection
                ext = ".jpg"
                if ".png" in url.lower(): ext = ".png"
                elif ".webp" in url.lower(): ext = ".webp"
                
                local_file = output_path / f"search_img_{download_count + 1}{ext}"
                
                # Download with common browser headers
                req = urllib.request.Request(
                    url, 
                    headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'}
                )
                
                with urllib.request.urlopen(req, timeout=10) as resp, open(local_file, 'wb') as f:
                    f.write(resp.read())
                
                local_paths.append(str(local_file.resolve()))
                download_count += 1
            except Exception:
                continue
                
    return local_paths

if __name__ == "__main__":
    import sys
    query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "aeroporti italiani carburanti"
    asyncio.run(fetch_google_images(query))
