# Cronisphere Editorial Desk

This folder is the manual control layer for Cronisphere's editorial behavior.
Edit these files when you want to adjust taste, prompts, slot identity, query
focus, or visual assignments without changing Python code.

The Render control center reads these files at runtime:
`/control-center?token=<DASHBOARD_SECRET>`.

The `Format Lab` section in the control center is refreshed by the hourly
lab-only workflow. It compares experimental visual systems such as `data_pulse`,
`power_cover`, `prediction_board`, and `market_meme` before any format is
promoted into scheduled posting.

## Files

- `slots.json`: schedule slots, source queries, visual style, optional cover
  treatment, editorial prompt id, and market tape flags.
- `formats.json`: visual format metadata used by the compositor.
- `prompts/*.md`: editable editorial directions injected into the copy prompt.
- `constitution.json`: stable Cronisphere editorial constitution: identity,
  promise, epistemic rules, scoring weights, workflow, and learning boundaries.
- `memory/semantic.json`: durable domain memory for finance, AI, trusted source
  families, and Italy/Europe markers.
- `memory/procedural.json`: durable method memory for dossiers, claim checking,
  and visual decisions.
- `memory/learning_proposals.json`: append-only home for future learning
  proposals. The runtime does not rewrite the constitution automatically.

## Safe Editing Rules

- Keep slot ids stable: `market_open`, `ai_lunch`, `tech_signal`,
  `power_close`, `night_dossier`, `daily_editorial`, `schedule_announcement`.
- In `slots.json`, `editorial_format` must match a file in `prompts/`.
- In `slots.json`, `visual_style` must match a renderer supported by
  `tools/compositor.py`.
- In `slots.json`, `cover_treatment: "full_image"` makes the first slide a
  full-bleed image cover while keeping the remaining slides in the slot's
  normal visual style.
- In `slots.json`, `title_rules` controls the title range for every slide in
  that slot. Use `min_words`, `max_words`, `min_chars`, and `max_chars` to keep
  titles inside the layout.
- Markdown prompt files can be written naturally. They are passed directly to
  the model as mandatory editorial direction.
- Scheduled Instagram runs publish directly after the quality gate passes.
- The Editorial OS files are read by `tools/editorial_os.py`. They generate a
  structured event dossier, a weighted topic score, recurring editorial
  questions, and model-facing constraints before copy generation.
- No database is required for this layer. Persistent state remains in versioned
  JSON files and output traces.
