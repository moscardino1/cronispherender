"""
AgentState — shared state TypedDict passed through all LangGraph nodes.
"""

from __future__ import annotations
from typing import TypedDict, Optional


class AgentState(TypedDict):
    # ── Input ──────────────────────────────────────────────────────────────────
    topic: str               # Raw topic entered by the user
    lang: str                # Always "en" (English)
    category: str            # e.g. "finanza", "politica", "tech", "sport"
    tone: str                # e.g. "analitico", "urgente", "ironico"

    # ── fetch_news output ──────────────────────────────────────────────────────
    articles: list[dict]     # Top-5: {title, source, url, snippet, published}
    editorial_os: dict       # Constitution/dossier/scoring package for this run
    event_dossier: dict      # Structured dossier built before copy generation
    editorial_context: str   # Model-facing Editorial OS context

    # ── generate_copy output ───────────────────────────────────────────────────
    slides: list[str]        # 3 slide texts (English)
    caption: str             # Instagram caption (English, ≤ 150 words)
    hashtags: list[str]      # 20 English-language hashtags
    image_prompts: list[str] # 3 SDXL prompts (English, editorial style)
    copy_model_used: str     # Provider/model used for the generated copy
    copy_attempted_models: list[str] # Candidate copy models attempted, when available
    copy_raw_result: dict    # Raw structured copy result before final normalization
    copy_base_slides: list[str] # Normalized model slides before layout-specific restructuring
    explainer_support: list[dict] # Internal source passages for the reader-explainer format

    # ── generate_images output ─────────────────────────────────────────────────
    image_paths: list[str]   # Absolute paths to composited PNGs
    google_image_paths: list[str] # Absolute paths to raw downloaded Google Images
    output_dir: str          # Path to this run's output folder

    # ── Control ────────────────────────────────────────────────────────────────
    fast_mode: bool          # True → use sdxl-turbo (fast, lower quality)
    no_gen: bool             # True → skip SDXL, use black background
    no_post: bool            # True → skip Instagram publishing
    openrouter_on: bool      # True → use OpenRouter instead of Ollama for copy
    approved: bool           # True after user types 'y' at approval gate
    posted: bool             # True after successful Instagram post
    error: Optional[str]     # Error message if any node fails
