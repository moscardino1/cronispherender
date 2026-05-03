#!/usr/bin/env python3
"""
main.py — Cronisphere entrypoint

Usage:
    python main.py "short squeeze GameStop"
    python main.py "inflazione Europa" --fast
    python main.py "finanza" --no-gen

Flags:
    --fast      Use sdxl-turbo for faster but lower-quality images (~2 min vs ~8 min)
    --no-post   Run the full pipeline but skip Instagram posting (dry run)
    --no-gen    Skip AI image generation and use professional black backgrounds
    --OR, --openrouter Use OpenRouter (Claude/Gemini) for high-quality copy generation
"""

from __future__ import annotations
import sys
import os
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from tools.runtime_secrets import materialize_session_secrets

# Load environment variables
load_dotenv()
materialize_session_secrets()

console = Console()


def check_ollama() -> bool:
    """Verify Ollama is running and the required model is available."""
    import urllib.request
    import urllib.error

    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    try:
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as resp:
            import json
            data = json.loads(resp.read())
            models = [m["name"] for m in data.get("models", [])]
            target = os.getenv("OLLAMA_MODEL", "llama3.1").split(":")[0]
            found = any(target in m for m in models)
            if not found:
                console.print(f"[yellow]⚠ Modello che contenga '{target}' non trovato in Ollama.[/yellow]")
                console.print(f"[dim]Download con: ollama pull {target}[/dim]")
            return True
    except urllib.error.URLError:
        return False


def main():
    # ── Parse args ─────────────────────────────────────────────────────────────
    args = sys.argv[1:]
    if not args or args[0].startswith("--"):
        console.print("[red]❌ Uso: python main.py \"topic\" [--fast] [--no-post] [--OR][/red]")
        sys.exit(1)

    topic = args[0]
    fast_mode = "--fast" in args
    no_post = "--no-post" in args
    no_gen = "--no-gen" in args
    openrouter_on = "--OPENROUTERON" in args or "--openrouter" in args or "--OR" in args
    headless = "--headless" in args
    publish_dir = None
    for i, arg in enumerate(args):
        if arg == "--publish-dir" and i + 1 < len(args):
            publish_dir = args[i+1]
            break

    # ── Banner ─────────────────────────────────────────────────────────────────
    console.print(Rule(style="dim"))
    console.print(Panel(
        "[bold white]CRONISPHERE[/bold white] — AI Instagram Agent\n"
        "[dim]Bruti che seguono virtù e conoscenza[/dim]",
        style="on dark_blue",
        border_style="bright_blue",
    ))
    img_mode = "NESSUNA (Nero)" if no_gen else ("TURBO ⚡" if fast_mode else "SDXL 🎨")
    copy_mode = "[bold cyan]OPENROUTER 🚀[/bold cyan]" if openrouter_on else "Ollama 🦙"
    console.print(f"[dim]Topic: [bold]{topic}[/bold]  |  "
                  f"Copy: {copy_mode}  |  "
                  f"Immagini: {img_mode}  |  "
                  f"Post: {'[red]SALTATO[/red]' if no_post else '[green]ATTIVO[/green]'}[/dim]")
    console.print(Rule(style="dim"))

    # ── Verify Engines (Skip if only publishing) ──────────────────────────
    if topic != "REPOST":
        if openrouter_on:
            console.print("► [cyan]OpenRouter attivo, salto verifica Ollama.[/cyan]")
        else:
            console.print("► [cyan]Verifica Ollama...[/cyan]")
            if not check_ollama():
                console.print("[red]❌ Ollama non risponde su http://localhost:11434[/red]")
                console.print("[yellow]Avvia Ollama con: [bold]ollama serve[/bold][/yellow]")
                sys.exit(1)
            console.print("[green]✓ Ollama online[/green]")
    else:
        console.print("\n[dim]► OpenRouter attivo, salto verifica Ollama.[/dim]")

    # ── Build and run graph ────────────────────────────────────────────────────
    from agent.graph import build_graph

    graph = build_graph(fast_mode=fast_mode)

    initial_state = {
        "topic": topic,
        "lang": "it",
        "category": "",
        "tone": "",
        "articles": [],
        "slides": [],
        "caption": "",
        "hashtags": [],
        "image_prompts": [],
        "image_paths": [],
        "output_dir": "",
        "fast_mode": fast_mode,
        "no_gen": no_gen,
        "openrouter_on": openrouter_on,
        "approved": False,
        "posted": False,
        "error": None,
        "headless": headless,
        "publish_dir": publish_dir,
    }

    # If --no-post, monkey-patch the post node to skip actual posting
    if no_post:
        console.print("[yellow]Modalità DRY-RUN: Instagram posting disabilitato.[/yellow]")
        import agent.nodes.post_instagram as _post_mod
        _original = _post_mod.post_instagram
        def _noop_post(state):
            console.print("[dim]⏭  Post saltato (--no-post)[/dim]")
            return {"posted": False}
        _post_mod.post_instagram = _noop_post

    # ── Run ────────────────────────────────────────────────────────────────────
    try:
        if publish_dir:
            # Special case: Publish Only
            console.print(f"[bold green]🚀 MODALITÀ PUBLISH-ONLY: Invio cartella {publish_dir}[/bold green]")
            # We need to load image_paths and caption from the dir
            p = Path(publish_dir)
            initial_state["image_paths"] = [str(x.resolve()) for x in sorted(p.glob("slide_*.png"))]
            cap_file = p / "caption.txt"
            if cap_file.exists():
                content = cap_file.read_text().split("\n\n")
                initial_state["caption"] = content[0]
                if len(content) > 1:
                    initial_state["hashtags"] = content[1].split()
            
            initial_state["approved"] = True
            initial_state["output_dir"] = str(p.resolve())
            initial_state["headless"] = headless
            
            # We only run the post node
            from agent.nodes.post_instagram import post_instagram
            final_state = post_instagram(initial_state)
        else:
            final_state = graph.invoke(initial_state)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrotto dall'utente.[/yellow]")
        sys.exit(0)

    # ── Summary ────────────────────────────────────────────────────────────────
    console.print(Rule(style="dim"))
    if final_state.get("error"):
        console.print(f"[red]❌ Errore: {final_state['error']}[/red]")
    elif final_state.get("posted"):
        console.print(Panel(
            f"[bold green]✅ PUBBLICATO SU INSTAGRAM![/bold green]\n"
            f"Output: {final_state.get('output_dir', 'output/')}",
            border_style="green",
        ))
    elif not final_state.get("approved"):
        console.print("[yellow]Pipeline completata senza pubblicazione.[/yellow]")
        console.print(f"[dim]Immagini salvate in: {final_state.get('output_dir', 'output/')}[/dim]")
    else:
        console.print("[dim]Pipeline terminata.[/dim]")


if __name__ == "__main__":
    main()
