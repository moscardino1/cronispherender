"""
Node 4 — generate_images
Generates 3-5 editorial-style 1080×1080 images using SDXL on MPS (Apple M1),
then composites slide text + logo overlay with Pillow.
Shows preview paths and waits for user approval.
"""

from __future__ import annotations
import json
import os
import subprocess
import platform
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from agent.state import AgentState
from tools.image_gen import generate_image
from tools.image_sources import fetch_background_images
from tools.google_images import fetch_google_images
from tools.compositor import composite_slide, render_market_tape_slide
from tools.editorial_trace import write_decision_trace
from tools.market_tape import detect_ticker, fetch_market_tape
from tools.run_manifest import update_run_manifest
from rich.console import Console
from rich.panel import Panel

console = Console()


def generate_images(state: AgentState) -> dict:
    """
    LangGraph node — generate_images.
    Generates carousel slides and composites text overlay + logo.
    Pauses for user approval before returning.
    """
    console.print(f"\n[bold cyan]🎨 GENERATE_IMAGES[/bold cyan] — avvio pipeline immagini...")

    fast_mode = state.get("fast_mode", False)
    mode_label = "[yellow]TURBO[/yellow]" if fast_mode else "[green]SDXL[/green]"
    console.print(f"   Modalità: {mode_label}")

    # Create output directory for this run
    run_ts = datetime.now().strftime("%Y-%m-%d_%H-%M")
    output_dir = Path("output") / run_ts
    output_dir.mkdir(parents=True, exist_ok=True)

    image_prompts = state["image_prompts"]
    slides = state["slides"]
    no_gen = state.get("no_gen", False)
    image_paths: list[str] = []
    source_label = _source_label_from_env()
    selection_trace = _selection_trace_from_env()
    market_tape = None
    cover_treatment = os.getenv("CRONISPHERE_COVER_TREATMENT", "").strip()
    if os.getenv("CRONISPHERE_MARKET_TAPE", "true").lower() != "false":
        ticker_context = "\n".join(
            [
                str(state.get("topic") or ""),
                *[str(slide) for slide in slides],
                str(state.get("caption") or ""),
                source_label,
            ]
        )
        ticker = detect_ticker(ticker_context)
        if ticker:
            market_tape = fetch_market_tape(ticker)
            if market_tape:
                console.print(
                    f"   [dim]Market Tape rilevata: {market_tape.ticker} "
                    f"{market_tape.price:,.2f} ({market_tape.change_pct:+.1f}%)[/dim]"
                )
            else:
                console.print(f"   [yellow]⚠ Market Tape saltata: dati non disponibili per {ticker}[/yellow]")
    total_render_slides = len(slides) + (1 if market_tape else 0)

    background_paths: list[str] = []
    image_error = None
    image_provider = os.getenv("IMAGE_PROVIDER", "api").lower()
    try:
        if image_provider == "browser":
            background_paths = asyncio.run(
                fetch_google_images(state["topic"], count=3, output_dir=output_dir / "search")
            )
        elif os.getenv("IMAGE_SEARCH_ENABLED", "true").lower() != "false":
            background_paths = fetch_background_images(state["topic"], count=3, output_dir=output_dir / "api")
    except Exception as e:
        image_error = str(e)
        console.print(f"   [yellow]⚠ Errore fetch immagini: {e}. Procedo senza backgrounds.[/yellow]")

    background_sources = _background_source_records(output_dir / "api")
    trace = {
        "run": {
            "topic": state.get("topic"),
            "scheduled_slot": os.getenv("CRONISPHERE_SCHEDULED_SLOT", ""),
            "editorial_format": os.getenv("CRONISPHERE_EDITORIAL_FORMAT", ""),
            "visual_style": os.getenv("CRONISPHERE_VISUAL_STYLE", ""),
            "cover_treatment": cover_treatment,
            "created_at": run_ts,
        },
        "source_decision": selection_trace,
        "copy": {
            "model": state.get("copy_model_used") or os.getenv("OPENROUTER_MODEL", ""),
            "attempted_models": state.get("copy_attempted_models", []),
            "raw_result": state.get("copy_raw_result", {}),
            "base_slides": state.get("copy_base_slides", []),
            "slides": slides,
            "caption": state.get("caption"),
            "hashtags": state.get("hashtags"),
            "image_prompts": image_prompts,
        },
        "editorial_os": state.get("editorial_os", {}),
        "event_dossier": state.get("event_dossier", {}),
        "images": {
            "mode": os.getenv("IMAGE_MODE", ""),
            "provider": image_provider,
            "providers": os.getenv("IMAGE_PROVIDERS", ""),
            "backgrounds": [str(path) for path in background_paths],
            "background_sources": background_sources,
            "background_count": len(background_paths),
            "error": image_error,
        },
        "quality": {
            "status": "pending",
        },
    }

    for i, (prompt, slide_text) in enumerate(zip(image_prompts, slides), 1):
        final_path = output_dir / f"slide_{i}.png"
        
        # Determine background image: Google Search result or SDXL (fallback)
        bg_img_path = None
        if i-1 < len(background_paths):
            bg_img_path = background_paths[i-1]
            console.print(f"   [dim]▶ Slide {i}/{len(slides)}: Uso immagine API come sfondo ({Path(bg_img_path).name})[/dim]")
        elif not no_gen and os.getenv("IMAGE_MODE") != "search":
            # Fallback to SDXL if Google Image is missing AND not in search-only mode
            raw_path = output_dir / f"raw_{i}.png"
            console.print(f"\n   [dim]▶ Slide {i}/{len(slides)}: Fallback SDXL...[/dim]")
            try:
                generate_image(prompt=prompt, output_path=str(raw_path), fast_mode=fast_mode)
                bg_img_path = str(raw_path)
            except Exception:
                pass
        
        # Composite text overlay + logo + background (with transparency)
        try:
            visual_style = os.getenv("CRONISPHERE_VISUAL_STYLE", "")
            style_opacity = {
                "market_open": 0.58,
                "ai_brief": 0.82,
                "tech_signal": 0.68,
                "hipster_tabloid": 0.72,
                "hipster_field_report": 0.88,
                "news_cut": 0.86,
                "dossier": 0.9,
                "signal": 0.76,
                "studio_magazine": 0.9,
                "power_shift": 0.62,
                "night_dossier": 0.48,
            }.get(visual_style, 0.4)
            composite_slide(
                base_image_path=bg_img_path,
                slide_text=slide_text,
                slide_number=i,
                output_path=str(final_path),
                total_slides=total_render_slides,
                bg_opacity=style_opacity if bg_img_path else 1.0,
                source_label=source_label,
            )
        except Exception as e:
            console.print(f"   [red]Errore compositing {i}: {e}[/red]")
            if os.getenv("CRONISPHERE_VISUAL_STYLE", "") in {"hipster_tabloid", "hipster_field_report", "news_cut", "dossier", "signal", "studio_magazine"}:
                raise
            # Minimal fallback: black slide if everything fails
            from PIL import Image
            img = Image.new("RGB", (1080, 1080), color=(20, 20, 30))
            img.save(str(final_path))

        image_paths.append(str(final_path.resolve()))
        console.print(f"   [green]✓ Slide {i} salvata:[/green] {final_path.name}")

    if market_tape:
        final_path = output_dir / f"slide_{len(image_paths) + 1}.png"
        currency_symbol = "$" if market_tape.currency == "USD" else f"{market_tape.currency} "
        price_label = f"{currency_symbol}{market_tape.price:,.2f}"
        change_label = f"{market_tape.change_pct:+.1f}%"
        render_market_tape_slide(
            ticker=market_tape.ticker,
            price_label=price_label,
            change_label=change_label,
            closes=market_tape.closes,
            output_path=str(final_path),
            provider_label=market_tape.provider,
            total_slides=total_render_slides,
        )
        image_paths.append(str(final_path.resolve()))
        slides.append(f"Market Tape {market_tape.ticker}: {price_label} ({change_label})")
        console.print(f"   [green]✓ Market Tape aggiunta:[/green] {market_tape.ticker} {price_label} {change_label}")

    # Save caption to file for reference
    caption_file = output_dir / "caption.txt"
    caption_file.write_text(
        state["caption"] + "\n\n" + " ".join(state["hashtags"]),
        encoding="utf-8",
    )
    content_file = output_dir / "content.json"
    content_file.write_text(
        json.dumps(
            {
                "topic": state.get("topic"),
                "slides": slides,
                "caption": state["caption"],
                "hashtags": state["hashtags"],
                "source_label": source_label,
                "visual_style": os.getenv("CRONISPHERE_VISUAL_STYLE", ""),
                "editorial_format": os.getenv("CRONISPHERE_EDITORIAL_FORMAT", ""),
                "explainer_support": state.get("explainer_support", []),
                "cover_treatment": cover_treatment,
                "market_tape": market_tape.__dict__ if market_tape else None,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    trace["images"]["rendered_slides"] = [Path(path).name for path in image_paths]
    trace["images"]["market_tape"] = market_tape.__dict__ if market_tape else None
    trace["quality"]["status"] = "preview_ready"
    trace["quality"]["slide_count"] = len(image_paths)
    trace["quality"]["source_label"] = source_label
    write_decision_trace(output_dir, trace)
    update_run_manifest(
        output_dir,
        topic=state.get("topic"),
        preview_status="ready",
        publish_status="not_requested",
        image_provider=image_provider,
        image_providers=os.getenv("IMAGE_PROVIDERS", ""),
        image_mode=os.getenv("IMAGE_MODE", ""),
        openrouter_model=state.get("copy_model_used") or os.getenv("OPENROUTER_MODEL", ""),
        scheduled_slot=os.getenv("CRONISPHERE_SCHEDULED_SLOT", ""),
        editorial_format=os.getenv("CRONISPHERE_EDITORIAL_FORMAT", ""),
        visual_style=os.getenv("CRONISPHERE_VISUAL_STYLE", ""),
        cover_treatment=cover_treatment,
        story_fingerprint=os.getenv("CRONISPHERE_STORY_FINGERPRINT", ""),
        slide_count=len(image_paths),
        background_count=len(background_paths),
        background_sources=background_sources,
        image_error=image_error,
        source_label=source_label,
        market_tape=market_tape.__dict__ if market_tape else None,
        has_decision_trace=True,
    )

    # ── Approval Gate ────────────────────────────────────────────────────────
    headless = state.get("headless", False) or os.getenv("RENDER") == "true" or not sys.stdin.isatty()
    if headless:
        return {
            "image_paths": image_paths,
            "output_dir": str(output_dir.resolve()),
            "approved": True, # Assume approval in headless to allow flow to finish
        }

    console.print(Panel(
        "\n".join([f"  {p}" for p in image_paths]),
        title="[bold yellow]📸 IMMAGINI GENERATE — Preview Paths[/bold yellow]",
        border_style="yellow",
    ))

    # Open images in macOS Preview only if NOT in headless mode
    if platform.system() == "Darwin" and not headless:
        try:
            subprocess.run(["open"] + image_paths, check=False)
        except Exception:
            pass

    console.print(f"\n[bold]Caption preview:[/bold]")
    console.print(state["caption"][:200])
    console.print(f"\n[dim]Hashtag: {' '.join(state['hashtags'][:10])} ...[/dim]")

    # Wait for user approval
    console.print("\n" + "─" * 60)
    approved = False
    while True:
        try:
            choice = console.input(
                "\n[bold yellow]Vuoi pubblicare su Instagram? [[green]y[/green]/[red]n[/red]]: [/bold yellow]"
            ).strip().lower()
        except EOFError:
            console.print("[yellow]Nessun input disponibile; salto pubblicazione.[/yellow]")
            break
        if choice in ("y", "yes", "si", "sì"):
            approved = True
            break
        elif choice in ("n", "no"):
            console.print("[red]❌ Pubblicazione annullata.[/red]")
            break
        else:
            console.print("[dim]Digita 'y' per pubblicare o 'n' per uscire.[/dim]")

    return {
        "image_paths": image_paths,
        "output_dir": str(output_dir.resolve()),
        "approved": approved,
    }


def _source_label_from_env() -> str:
    raw = os.getenv("CRONISPHERE_SOURCE_ARTICLES_JSON", "").strip()
    if not raw:
        return ""
    try:
        articles = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(articles, list) or not articles:
        return ""

    article = articles[0] if isinstance(articles[0], dict) else {}
    title = str(article.get("title") or "").strip()
    publisher = _publisher_from_article(article)
    title = _strip_source_suffix(title, publisher)
    title = _shorten_source_title(title)
    if publisher and title:
        return f"Source: {publisher} - \"{title}\""
    if publisher:
        return f"Source: {publisher}"
    if title:
        return f"Source: \"{title}\""
    return ""


def _selection_trace_from_env() -> dict:
    raw = os.getenv("CRONISPHERE_SELECTION_TRACE_JSON", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"error": "CRONISPHERE_SELECTION_TRACE_JSON was not valid JSON"}
    return data if isinstance(data, dict) else {}


def _background_source_records(output_dir: Path) -> list[dict]:
    path = output_dir / "image_sources.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    images = data.get("images")
    return images if isinstance(images, list) else []


def _publisher_from_article(article: dict) -> str:
    title = str(article.get("title") or "")
    source = str(article.get("source") or "").strip()
    if " - " in title:
        suffix = title.rsplit(" - ", 1)[1].strip()
        if suffix:
            return suffix
    return source


def _strip_source_suffix(title: str, publisher: str) -> str:
    if " - " in title:
        head, suffix = title.rsplit(" - ", 1)
        if not publisher or suffix.strip().lower() == publisher.strip().lower():
            return head.strip()
    return title


def _shorten_source_title(title: str, limit: int = 112) -> str:
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    return title[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."
