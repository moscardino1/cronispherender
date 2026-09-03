# Cronisphere contributor guide

## Scope

This repository generates Italian Instagram carousels about finance, crypto, and AI.
The normal feature work is limited to post structure, editorial prompts, source selection,
quality gates, rendering, and publishing.

## Context discipline

- Do not inspect `venv/`, `output/`, `assets/`, `session/`, `__pycache__/`, or `cronisphere.log`
  unless the task explicitly concerns them.
- Do not load the whole repository to answer a feature request. Start with the feature map below.
- Prefer targeted `rg` searches and the smallest relevant file excerpts.
- Treat generated PNGs, runtime logs, cookies, tokens, and `.env` files as data, not source.
- Preserve unrelated working-tree changes.

## Feature map

- Post wording and output schema: `editorial/prompts/copy_system.md`,
  `editorial/prompts/copy_user.md`, `agent/nodes/generate_copy.py`
- Post formats and slot-specific voice: `editorial/prompts/*.md`, `editorial/formats.json`,
  `editorial/slots.json`
- Editorial facts, dossier, and memory: `tools/editorial_os.py`, `editorial/constitution.json`,
  `editorial/memory/`
- News collection and ranking: `agent/nodes/fetch_news.py`, `tools/rss_client.py`,
  `tools/newsapi_client.py`
- Slide layout/rendering: `tools/compositor.py`, `agent/nodes/generate_images.py`
- Scheduling/publishing: `tools/scheduled_posts.py`, `tools/instagram_graph.py`
- End-to-end orchestration: `agent/graph.py`, `main.py`

## Safe change pattern

For prompt or post-structure changes, edit the Markdown prompt files or the relevant
format/slot config first. Keep provider plumbing in `tools/ollama_client.py` and
`tools/openrouter_client.py` generic. Run the smallest relevant tests, then inspect the
diff and generated JSON rather than loading historical output folders.

## Validation

At minimum, compile changed Python files and run the relevant tests. Do not publish or call
external services unless the user explicitly asks for it.
