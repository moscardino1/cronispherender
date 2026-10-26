"""
Node 5 — post_instagram
Uses Playwright with saved session cookies to upload a carousel post.
Only runs if state['approved'] is True.
"""

from __future__ import annotations
import asyncio
import json
import os
import random
import time
from pathlib import Path
from agent.state import AgentState
from rich.console import Console
from rich.panel import Panel
from tools.run_manifest import update_run_manifest, utc_now_iso
from tools.publishing_window import WindowClosedBeforePublish

console = Console()

COOKIES_PATH = Path("session/ig_cookies.json")
STORAGE_STATE_PATH = Path("session/ig_storage.json")


def post_instagram(state: AgentState) -> dict:
    """
    LangGraph node — post_instagram.
    Runs Playwright to upload carousel + caption to Instagram.
    Skipped if approved=False.
    """
    output_dir = state.get("output_dir", "output")

    if not state.get("approved"):
        console.print("\n[yellow]⏭  Post Instagram saltato (non approvato).[/yellow]")
        _safe_update_manifest(output_dir, publish_status="skipped_not_approved", posted=False)
        return {"posted": False}

    if state.get("no_post"):
        console.print("\n[yellow]⏭  Post Instagram saltato (--no-post).[/yellow]")
        _safe_update_manifest(output_dir, publish_status="skipped_dry_run", posted=False)
        return {"posted": False}

    from tools.publishing_policy import carousels_enabled
    if not carousels_enabled():
        return {"posted": False, "skip_reason": "carousel_publishing_paused"}
    image_paths = state["image_paths"]
    caption = state["caption"]
    hashtags = state["hashtags"]
    full_caption = caption
    from tools.prepublish_qa import check_carousel
    check_carousel(output_dir, image_paths, full_caption)
    from tools.delivery_queue import defer, TZ
    from datetime import datetime
    deferred = defer(output_dir, "carousel", datetime.now(TZ).date().isoformat(),
                     os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_CONTENT_LOG_TOKEN", ""))
    if deferred:
        _safe_update_manifest(output_dir, publish_status="queued", posted=False)
        return {**deferred, "posted": False}

    publish_mode = os.getenv("IG_PUBLISH_MODE", "playwright").lower()
    if publish_mode == "graph":
        console.print(f"\n[bold cyan]📱 POST_INSTAGRAM[/bold cyan] — avvio Instagram Graph API...")
        _safe_update_manifest(output_dir, publish_status="publishing", posted=False, error="")
        try:
            from tools.instagram_graph import publish_carousel, publish_story

            result = publish_carousel(image_paths, full_caption, output_dir)
            if os.getenv("IG_AUTO_STORY", "true").lower() not in {"0", "false", "no"}:
                try:
                    story_result = publish_story(image_paths[0], output_dir)
                    result.update(story_result)
                except Exception as story_error:
                    console.print(f"[yellow]Story non pubblicata: {story_error}[/yellow]")
                    result.update(
                        {
                            "story_posted": False,
                            "story_error": str(story_error),
                        }
                    )
            _safe_update_manifest(
                output_dir,
                publish_status="published",
                posted=True,
                instagram_media_id=result.get("instagram_media_id"),
                story_status="published" if result.get("story_posted") else "failed",
                story_posted=bool(result.get("story_posted")),
                instagram_story_media_id=result.get("instagram_story_media_id"),
                story_error=result.get("story_error", ""),
                published_at=utc_now_iso(),
                error="",
            )
            return result
        except Exception as e:
            console.print(f"[red]❌ Errore Graph API posting: {e}[/red]")
            _safe_update_manifest(output_dir, publish_status="failed", posted=False, error=str(e))
            return {"posted": False, "error": str(e)}

    console.print(f"\n[bold cyan]📱 POST_INSTAGRAM[/bold cyan] — avvio Playwright...")
    _safe_update_manifest(output_dir, publish_status="publishing", posted=False, error="")

    if not COOKIES_PATH.exists():
        console.print(f"[red]❌ Cookie file non trovato: {COOKIES_PATH}[/red]")
        console.print("[dim]Esegui prima: python setup_instagram.py[/dim]")
        _safe_update_manifest(output_dir, publish_status="failed", posted=False, error="Cookie file mancante")
        return {"posted": False, "error": "Cookie file mancante"}

    headless = state.get("headless", False)

    try:
        result = asyncio.run(
            _upload_carousel(image_paths, full_caption, output_dir, headless)
        )
        _safe_update_manifest(
            output_dir,
            publish_status="published" if result.get("posted") else "failed",
            posted=bool(result.get("posted")),
            published_at=utc_now_iso() if result.get("posted") else None,
            error=result.get("error", ""),
        )
        return result
    except WindowClosedBeforePublish:
        deferred = defer(output_dir, "carousel", datetime.now(TZ).date().isoformat(),
                         os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_CONTENT_LOG_TOKEN", ""))
        _safe_update_manifest(output_dir, publish_status="queued", posted=False)
        return {**deferred, "posted": False}
    except Exception as e:
        console.print(f"[red]❌ Errore posting: {e}[/red]")
        _safe_update_manifest(output_dir, publish_status="failed", posted=False, error=str(e))
        return {"posted": False, "error": str(e)}


def _safe_update_manifest(output_dir: str | Path | None, **updates) -> None:
    if not output_dir:
        return
    try:
        update_run_manifest(output_dir, **updates)
    except Exception as exc:
        console.print(f"[dim]Dashboard manifest update skipped: {exc}[/dim]")


async def _upload_carousel(
    image_paths: list[str],
    caption: str,
    output_dir: str,
    headless: bool = False,
) -> dict:
    """Playwright coroutine: loads cookies, uploads carousel, publishes."""
    from playwright.async_api import async_playwright

    # Ensure paths are absolute (safest for Playwright)
    abs_image_paths = [str(Path(p).absolute()) for p in image_paths]

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-features=Translate,OptimizationHints,MediaRouter,DialMediaRouteProvider",
                "--no-first-run",
                "--no-service-autorun",
                "--password-store=basic",
                "--lang=it-IT",
            ],
        )
        # Browser Context with Storage State (robust session)
        context_args = {
            "viewport": {"width": 1280, "height": 900},
            "user_agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "locale": "it-IT",
            "permissions": [],  # Avoid browser permission prompts
        }

        if STORAGE_STATE_PATH.exists():
            context_args["storage_state"] = str(STORAGE_STATE_PATH)
            context = await browser.new_context(**context_args)
        else:
            context = await browser.new_context(**context_args)
            # Fallback to cookies if storage state is missing
            if COOKIES_PATH.exists():
                with open(COOKIES_PATH, "r") as f:
                    cookies = json.load(f)
                await context.add_cookies(cookies)

        page = await context.new_page()

        # ── Navigate to Instagram ─────────────────────────────────────────────
        console.print("   Navigazione su Instagram...")
        try:
            # wait_until="load" is more robust than "networkidle" for script-heavy sites
            await page.goto("https://www.instagram.com/", wait_until="load", timeout=60_000)
        except Exception as e:
            console.print(f"   [yellow]⚠ Timeout navigazione (load): {e}. Provo a procedere comunque...[/yellow]")
        await _human_delay(2.0, 4.0)
        
        # ── Handle "Not Now" modals (Notifications, Save Login) ────────────────
        for btn_text in ["Not Now", "Non ora"]:
            try:
                # Use a small timeout to not hang if not present
                btn = page.get_by_role("button", name=btn_text).first
                if await btn.is_visible(timeout=3000):
                    console.print(f"   Dismissing '{btn_text}' modal...")
                    await btn.click()
                    await _human_delay(1.0, 2.0)
            except Exception:
                pass

        # Check if logged in
        if "login" in page.url:
            console.print("[red]❌ Sessione scaduta. Riesegui setup_instagram.py[/red]")
            await browser.close()
            return {"posted": False, "error": "Sessione scaduta"}

        # ── Click "New Post" (Create icon) ────────────────────────────────────
        console.print("   Clic su 'Nuovo post'...")
        create_selectors = [
            'svg[aria-label="New post"]',
            'svg[aria-label="Nuovo post"]',
            'svg[aria-label="Create"]',
            'svg[aria-label="Crea"]',
            '[aria-label="New post"]',
            '[aria-label="Nuovo post"]',
            '[aria-label="Create"]',
            '[aria-label="Crea"]',
        ]
        
        new_post_btn = None
        for selector in create_selectors:
            try:
                loc = page.locator(selector).first
                if await loc.is_visible(timeout=2000):
                    new_post_btn = loc
                    break
            except:
                continue

        if not new_post_btn:
            new_post_btn = page.locator('div[role="menuitem"]:has(svg[aria-label*="ost"]), div[role="menuitem"]:has(svg[aria-label*="rea"])').first

        try:
            await new_post_btn.wait_for(timeout=10_000)
            await new_post_btn.click()
        except Exception as e:
            console.print(f"   [yellow]⚠ Fallback click: {e}[/yellow]")
            await page.get_by_role("link", name="Create").click(timeout=5000)

        await _human_delay(1.5, 3.0)

        # ── Select "Post" from dropdown ───────────────────────────────────────
        post_option = page.get_by_role("button", name="Post")
        try:
            await post_option.wait_for(timeout=5_000)
            await post_option.click()
            await _human_delay(1.0, 2.0)
        except Exception:
            pass

        # ── Handle file input (Bulk Upload) ───────────────────────────────────
        console.print(f"   Upload immagini ({len(abs_image_paths)} slides)...")

        # Wait for file input
        file_input = page.locator('input[type="file"]').first
        await file_input.wait_for(state="attached", timeout=15_000)

        # Upload ALL files at once. Instagram web supports bulk selection.
        # This automatically creates a carousel and avoids the buggy "Add more" loop.
        await file_input.set_input_files(abs_image_paths)
        await _human_delay(4.0, 6.0)

        # ── Click "Next" through crop/filter steps ────────────────────────────
        # After bulk upload, IG is in the preview/crop screen.
        console.print("   Navigazione step successivi...")
        
        # Step 1: Crop/Preview -> Filters
        # Step 2: Filters -> Caption
        for i in range(2):
            next_btn = None
            for step_name in ["Next", "Avanti"]:
                try:
                    btn = page.get_by_role("button", name=step_name)
                    if await btn.is_visible(timeout=5000):
                        next_btn = btn
                        break
                except:
                    continue
            
            if next_btn:
                await next_btn.click()
                await _human_delay(2.0, 3.5)
            else:
                console.print(f"   [yellow]⚠ Pulsante 'Next/Avanti' non trovato al passo {i+1}.[/yellow]")

        # ── Paste caption ─────────────────────────────────────────────────────
        console.print("   Inserimento caption...")
        caption_box = None
        for cb_name in ["Write a caption…", "Scrivi una didascalia...", "Scrivi una didascalia…"]:
            try:
                loc = page.get_by_role("textbox", name=cb_name)
                if await loc.is_visible(timeout=3000):
                    caption_box = loc
                    break
            except:
                continue

        if not caption_box:
            caption_box = page.get_by_role("textbox").first

        try:
            await caption_box.wait_for(timeout=10_000)
            await caption_box.click()
            await _human_delay(0.5, 1.0)
            await _type_like_human(page, caption_box, caption[:2200])  # IG limit
        except Exception as e:
            console.print(f"   [yellow]⚠ Caption box: {e}[/yellow]")

        await _human_delay(1.5, 3.0)

        # ── Share ─────────────────────────────────────────────────────────────
        console.print("   [bold]Pubblicazione in corso...[/bold]")
        share_btn = None
        for s_name in ["Share", "Condividi"]:
            try:
                loc = page.get_by_role("button", name=s_name)
                if await loc.is_visible(timeout=3000):
                    share_btn = loc
                    break
            except:
                continue

        if not share_btn:
            share_btn = page.get_by_role("button", name="Share")

        await share_btn.wait_for(timeout=10_000)
        from tools.publishing_window import require_window
        require_window()
        await share_btn.click()

        # ── Wait for confirmation ─────────────────────────────────────────────
        await _human_delay(5.0, 8.0)
        console.print("   [green]✓ Post inviato![/green]")

        # Save screenshot confirmation
        screenshot_path = Path(output_dir) / "posted_confirmation.png"
        await page.screenshot(path=str(screenshot_path), full_page=False)
        console.print(f"   Screenshot: {screenshot_path}")

        await _human_delay(2.0, 3.0)
        await browser.close()

    console.print(Panel(
        f"[bold green]✅ PUBBLICATO SU INSTAGRAM![/bold green]\n"
        f"Screenshot: {screenshot_path}",
        border_style="green",
    ))

    return {"posted": True}


async def _human_delay(min_s: float = 0.5, max_s: float = 2.5):
    """Sleep for a random interval to mimic human behavior."""
    await asyncio.sleep(random.uniform(min_s, max_s))


async def _type_like_human(page, element, text: str):
    """Type text with random delays between characters."""
    await element.click()
    for char in text:
        await element.type(char, delay=random.randint(30, 120))
