"""
Node 1 — intake
Parses the topic, detects the Italian category, and sets the editorial tone.
"""

from __future__ import annotations
import re
from agent.state import AgentState
from rich.console import Console

console = Console()

# Category → tone mapping (used by generate_copy for voice calibration)
# Order matters: more specific categories must come before broader ones.
CATEGORY_MAP: dict[str, tuple[str, str]] = {
    "finance":   (["market", "stocks", "crypto", "bitcoin", "fed", "ecb", "rates",
                   "inflation", "bank", "nasdaq", "wall street", "trading", "earnings",
                   "bonds", "yield", "liquidity", "credit", "borsa", "mercato", "azioni", "btp", "spread",
                   "inflazione", "banca", "fed", "bce", "hedge", "squeeze",
                   "gamestop", "short", "nasdaq", "investimento", "recessione",
                   "wall street", "trading", "dividendo", "obbligazione"],
                  "analytical, sharp"),
    "sport":     (["calcio", "serie a", "champions league", "formula 1",
                   "tennis", "nba", "moto gp", "olimpiadi", "milan", "juventus",
                   "inter", "napoli", "roma fc", "atleta", "allenatore",
                   "trasferimento calcio", "gol", "pallacanestro"],
                  "appassionato, tribale"),
    "tech":      (["ai", "artificial intelligence", "openai", "anthropic", "deepmind", "startup",
                   "silicon valley", "algoritmo", "blockchain", "cybersecurity",
                   "robotica", "chip", "semiconduttore", "data center", "llm",
                   "machine learning", "apple inc", "google", "microsoft"],
                  "clear, technical"),
    "esteri":    (["ucraina", "russia", "cina", "trump", "biden",
                   "medioriente", "israele", "iran", "diplomazia", "sanzioni",
                   "geopolitica", "conflitto armato", "accordo bilaterale",
                   "nato alleanza", "g7", "g20"],
                  "sobrio, internazionale"),
    "economia":  (["pil", "disoccupazione", "export", "import", "produzione",
                   "manifattura", "energia", "petrolio", "gas naturale",
                   "salario", "lavoro", "sindacato", "istat", "ocse"],
                  "critico, pragmatico"),
    "politica":  (["governo", "parlamento", "elezioni", "partito", "premier",
                   "presidente", "legge", "decreto", "unione europea",
                   "referendum", "senato", "camera deputati", "ministro",
                   "guerra", "nato", "coalizione", "voto"],
                  "critico, diretto"),
    "cultura":   (["arte", "cinema", "musica", "libro", "festival", "teatro",
                   "mostra", "premi", "oscar", "sanremo", "letteratura"],
                  "raffinato, curioso"),
}

DEFAULT_CATEGORY = "current affairs"
DEFAULT_TONE = "informed, direct"


def detect_category_and_tone(topic: str) -> tuple[str, str]:
    """
    Return (category, tone) by word-boundary keyword matching on the topic.
    Uses regex to avoid substring false positives (e.g. 'ai' inside 'Ucraina').
    """
    topic_lower = topic.lower()
    for category, (keywords, tone) in CATEGORY_MAP.items():
        for kw in keywords:
            pattern = r"\b" + re.escape(kw) + r"\b"
            if re.search(pattern, topic_lower):
                return category, tone
    return DEFAULT_CATEGORY, DEFAULT_TONE


def intake(state: AgentState) -> dict:
    """
    LangGraph node — intake.
    Normalizes the topic, detects category and sets English editorial tone.
    """
    topic = state["topic"].strip()
    category, tone = detect_category_and_tone(topic)

    console.print(f"\n[bold cyan]🎯 INTAKE[/bold cyan]")
    console.print(f"   Argomento : [bold]{topic}[/bold]")
    console.print(f"   Categoria : [yellow]{category}[/yellow]")
    console.print(f"   Tono      : [green]{tone}[/green]")

    return {
        "topic": topic,
        "lang": "en",
        "category": category,
        "tone": tone,
        "articles": [],
        "slides": [],
        "caption": "",
        "hashtags": [],
        "image_prompts": [],
        "image_paths": [],
        "output_dir": "",
        "approved": False,
        "posted": False,
        "error": None,
    }
