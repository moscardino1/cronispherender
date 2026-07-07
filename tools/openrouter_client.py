"""
tools/openrouter_client.py
Interacts with OpenRouter API to generate structured Instagram copy.
Reuses the "The Sentinel" persona and structured JSON output.
"""

from __future__ import annotations
import json
import os
import re
import requests
from dotenv import load_dotenv
from rich.console import Console

# Reuse the prompts and helpers from ollama_client
from tools.ollama_client import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE, _extract_json, _validate_and_fix

load_dotenv()

console = Console()

_API_KEY = (os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTERKEY", "")).strip()
_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
_MODELS_URL = "https://openrouter.ai/api/v1/models"

# Cache for discovered free models
_CACHED_FREE_MODELS = []

def get_available_free_models() -> list[str]:
    """Dynamically fetch currently available free models from OpenRouter."""
    global _CACHED_FREE_MODELS
    if _CACHED_FREE_MODELS:
        return _CACHED_FREE_MODELS

    try:
        headers = {"Authorization": f"Bearer {_API_KEY}"} if _API_KEY else {}
        resp = requests.get(_MODELS_URL, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            models = data.get("data", [])
            # Filter free models
            free_ids = [m["id"] for m in models if ":free" in m["id"]]
            
            # Heuristic sorting: prioritize known "powerhouse" models
            priority_keywords = ["70b", "120b", "405b", "80b", "nemotron", "llama-3.3", "qwen3", "gemma-3"]
            
            def sort_key(m_id):
                score = 0
                for i, kw in enumerate(priority_keywords):
                    if kw in m_id.lower():
                        score += (len(priority_keywords) - i) * 10
                return score

            _CACHED_FREE_MODELS = sorted(free_ids, key=sort_key, reverse=True)
            return _CACHED_FREE_MODELS
    except Exception as e:
        console.print(f"[dim]⚠ Errore durante auto-discovery modelli: {e}[/dim]")
    
    # Absolute fallback if API fails
    return ["meta-llama/llama-3.2-3b-instruct:free", "mistralai/mistral-7b-instruct:free"]

def generate_copy_openrouter(
    topic: str,
    category: str,
    tone: str,
    article_context: str,
) -> dict:
    """Generate Instagram copy as structured JSON via OpenRouter."""

    if not _API_KEY:
        console.print("[red]❌ OPENROUTER_API_KEY non trovata nel file .env[/red]")
        return _validate_and_fix({}, topic)

    user_prompt = USER_PROMPT_TEMPLATE.format(
        topic=topic,
        category=category,
        article_context=article_context or (
            "Nessun articolo disponibile. Analizza il meccanismo finanziario/tecnico "
            "sottostante al topic senza inventare dati specifici."
        ),
    )

    headers = {
        "Authorization": f"Bearer {_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/alessandrocarli/Cronisphere", 
        "X-Title": "Cronisphere AI Agent",
    }

    # Discover free models
    available_models = get_available_free_models()
    
    # Ensure the user's preferred model is first if it's free
    pref_model = os.getenv("OPENROUTER_MODEL", "").strip()
    if pref_model and pref_model in available_models:
        available_models.remove(pref_model)
        available_models.insert(0, pref_model)
    elif pref_model:
        available_models.insert(0, pref_model) # Try it anyway

    for current_model in available_models[:5]: # Try top 5 best free models
        console.print(f"   [dim]Interrogando OpenRouter ({current_model})...[/dim]")
        
        payload = {
            "model": current_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.45,
        }
            
        try:
            response = requests.post(_BASE_URL, headers=headers, json=payload, timeout=60)
            
            if response.status_code == 524:
                console.print(f"   [yellow]⚠ Timeout (524) con {current_model}. Provo il prossimo...[/yellow]")
                continue
                
            if response.status_code != 200:
                console.print(f"   [yellow]⚠ Errore {response.status_code} con {current_model}. Provo il prossimo...[/yellow]")
                continue
                
            data = response.json()
            if "choices" not in data:
                continue
                
            raw = data["choices"][0]["message"]["content"]
            console.print(f"   [dim]Risposta OpenRouter ricevuta ({len(raw)} caratteri)[/dim]")
            
            result = _extract_json(raw)
            result = _validate_and_fix(result, topic)
            return result

        except Exception as e:
            console.print(f"   [dim]Errore con {current_model}: {e}[/dim]")
            continue

    # If all models fail
    console.print("[red]❌ Tutti i modelli OpenRouter disponibili hanno fallito.[/red]")
    return _validate_and_fix({}, topic)

    # If all models fail
    console.print("[red]❌ Tutti i modelli OpenRouter hanno fallito.[/red]")
    return _validate_and_fix({}, topic)

# ── CLI test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Guerra dei chip Cina USA"
    print(f"\nGenerando copy (OpenRouter) per: '{topic}'\n")
    result = generate_copy_openrouter(
        topic=topic,
        category="tech",
        tone="analitico",
        article_context="Scontro tecnologico tra Washington e Pechino per il controllo dei semiconduttori avanzati."
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
