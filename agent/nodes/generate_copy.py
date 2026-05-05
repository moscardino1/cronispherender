"""
Node 3 — generate_copy
Sends context to Ollama llama3.1:8b and receives structured Italian copy:
  - 3 slide texts
  - Instagram caption
  - 20 hashtags
  - 3 SDXL image prompts
"""

from __future__ import annotations
import json
import os
import re
from agent.state import AgentState
from tools.ollama_client import generate_copy_json
from rich.console import Console
from rich.panel import Panel

console = Console()


def generate_copy(state: AgentState) -> dict:
    """
    LangGraph node — generate_copy.
    Uses Ollama to generate all Italian copy + SDXL prompts.
    """
    console.print(f"\n[bold cyan]✍️  GENERATE_COPY[/bold cyan] — Ollama sta scrivendo...")

    topic = state["topic"]
    category = state["category"]
    tone = state["tone"]
    articles = state["articles"]
    openrouter_on = state.get("openrouter_on", False)

    # Build article summaries for context
    article_context = "\n".join(
        f"- [{art.get('source','?')}] {art['title']}: {art.get('snippet','')}"
        for art in articles[:5]
    )

    # --- Universal Fallback (Smart Redirect) ---
    result = None
    
    if openrouter_on:
        from tools.openrouter_client import generate_copy_openrouter
        result = generate_copy_openrouter(
            topic=topic,
            category=category,
            tone=tone,
            article_context=article_context,
        )
        # Check if we got a real result or a fallback 'service unavailable' slide
        if not result.get("slides") or "Errore" in result["slides"][0]:
            if os.environ.get("RENDER") == "true":
                raise RuntimeError("OpenRouter non disponibile su Render")
            console.print("[yellow]⚠ OpenRouter non disponibile. Reindirizzamento automatico su Ollama...[/yellow]")
            result = generate_copy_json(topic=topic, category=category, tone=tone, article_context=article_context)
    else:
        try:
            result = generate_copy_json(
                topic=topic,
                category=category,
                tone=tone,
                article_context=article_context,
            )
        except Exception as e:
            console.print(f"[yellow]⚠ Ollama Error: {e}. Reindirizzamento automatico su OpenRouter...[/yellow]")
            from tools.openrouter_client import generate_copy_openrouter
            result = generate_copy_openrouter(topic=topic, category=category, tone=tone, article_context=article_context)

    # Final validation fallback
    if not result:
        result = {"slides": ["Analisi in corso", "Approfondimento tecnico", "Cronisphere."], "caption": "", "hashtags": [], "image_prompts": []}

    slides = result.get("slides", ["", "", ""])
    caption = result.get("caption", "")
    hashtags = result.get("hashtags", [])
    image_prompts = result.get("image_prompts", [])

    # Normalize slides (handle cases where LLM returns dicts instead of strings)
    normalized_slides = []
    for s in slides:
        if isinstance(s, dict):
            val = next(iter(s.values())) if s else ""
            normalized_slides.append(str(val))
        else:
            normalized_slides.append(str(s))
    # Normalize image_prompts similarly
    normalized_prompts = []
    for p in image_prompts:
        if isinstance(p, dict):
            val = next(iter(p.values())) if p else ""
            normalized_prompts.append(str(val))
        else:
            normalized_prompts.append(str(p))

    # Ensure lengths and types are exact
    slides = (normalized_slides + ["Punto di vista editoriale in arrivo...", "Analisi in corso...", "Continua a seguirci."])[:3]
    hashtags = (hashtags + ["#cronisphere"] * 20)[:20]
    image_prompts = (normalized_prompts + ["editorial photography, cinematic lighting"] * 3)[:3]

    # Display
    for i, slide in enumerate(slides, 1):
        console.print(Panel(slide, title=f"[cyan]Slide {i}[/cyan]", border_style="dim"))

    console.print(f"\n[bold]Caption:[/bold] {caption[:100]}...")
    console.print(f"[dim]Hashtag: {' '.join(hashtags[:5])} ...[/dim]")
    console.print(f"[dim]SDXL prompts generati: {len(image_prompts)}[/dim]")

    return {
        "slides": slides,
        "caption": caption,
        "hashtags": hashtags,
        "image_prompts": image_prompts,
    }
