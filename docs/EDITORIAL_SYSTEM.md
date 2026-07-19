# Cronisphere Editorial System

This document describes what the automated posts are supposed to be, when they
run, and which layout each slot uses. It is the reference for future visual and
copy changes.

## Daily Schedule

The table shows the target Italian editorial times. GitHub Actions still runs in
UTC, but the cron entries are intentionally about two hours earlier because
GitHub scheduled workflows frequently start late on the free runner queue.

| Slot | Target Italy time | GitHub cron UTC | Topic | Layout | Editorial role |
| --- | ---: | ---: | --- | --- | --- |
| `market_open` | 08:45 | 04:45 | Finance | `hipster_tabloid` | Fast market signal |
| `ai_lunch` | 12:45 | 08:45 | AI | `hipster_field_report` | AI business/product brief |
| `tech_signal` | 15:15 | 11:15 | AI/tech | `hipster_tabloid` | Product, models, chips, infra |
| `power_close` | 17:45 | 13:45 | Finance | `hipster_tabloid` | Capital, incentives, second-order effects |
| `night_dossier` | 21:45 | 17:45 | AI/tech | `hipster_field_report` | Deeper evening analysis |
| `daily_editorial` | 22:30 | 18:30 | Memory | `hipster_field_report` | End-of-day literary editorial |

The YouTube daily Short is scheduled at 18:00 UTC to land near the Italian
evening slot and summarizes the Instagram posts already available before that
cutoff.

The `daily_editorial` slot runs after the normal news cycle. It reads
`output/editorial_memory.json`, updates the current day with the posts already
published, and writes an editorial that treats finance and AI as one cultural
and economic diary rather than as separate headlines.

The manual `schedule_announcement` slot publishes a deterministic timetable
carousel whenever the public schedule changes. It is available in GitHub
Actions manual dispatch and is not part of the daily cron.

Scheduled Instagram runs publish directly after the quality gate passes. They
select a story, generate slides, write a `decision_trace.json` file in the
output folder, and then call Instagram Graph API. Manual workflow runs can set
`publish=false` for a dry run; dry runs do not send Telegram previews.

The editable editorial control layer lives in `editorial/`:

- `slots.json` controls slot labels, source queries, visual style assignments,
  optional cover treatments, editorial prompt ids, title word/character limits,
  and market-tape flags.
- `formats.json` controls visual format labels and palettes.
- `prompts/*.md` contains model-facing editorial directions.
- `constitution.json` defines Cronisphere's stable editorial identity, promise,
  epistemic rules, topic-score weights, workflow, and learning boundaries.
- `memory/*.json` keeps lightweight semantic, procedural, and learning-proposal
  memory without introducing a database.

Manual edits to these files are loaded by the app at runtime; Python constants
remain as fallbacks only.

## Editorial OS

Cronisphere now has a local editorial operating layer in
`tools/editorial_os.py`. It adapts the roast architecture to the current repo
without PostgreSQL, pgvector, or a human approval dashboard. All scheduled
content is treated as approved after automated gates pass.

For every selected story the layer builds an event dossier:

```json
{
  "event_id": "...",
  "event": "...",
  "actors": [],
  "verified_facts": [],
  "claims_in_dispute": [],
  "primary_sources": [],
  "secondary_sources": [],
  "italy_connections": [],
  "economic_consequences": [],
  "technology_consequences": [],
  "possible_angles": [],
  "missing_information": [],
  "source_confidence": 0.0
}
```

It also applies the explicit topic formula from the constitution:

```text
topic_score =
  relevance_to_cronisphere
+ economic_consequence
+ novelty
+ source_strength
+ angle_originality
+ visualizability
+ conversation_potential
+ line_coherence
- theme_saturation_penalty
- disinformation_risk_penalty
```

The scheduler still keeps its existing source authority, recency, dedupe, and
quality gates. The Editorial OS score is added as an extra component, then the
selected dossier and scoring are written into `decision_trace.json`.

The copy node receives the dossier as mandatory context and is instructed not
to add facts, names, numbers, causal claims, or consequences outside that
dossier. Automatic editorial warnings are written into the quality trace when a
post uses over-certain language, lacks dossier anchoring, or carries weak source
confidence. These warnings do not reintroduce human approval; they make the run
auditable.

Title limits are enforced after model generation and again in the scheduled
quality gate. If a title falls outside its configured word or character range,
the run retries before any preview can be approved.

## Carousel Contract

Every Instagram feed post must be exactly three slides.

1. Slide 1: title + content
   - Title: the core news angle.
   - Content: what happened, who is involved, and why it matters today.

2. Slide 2: title + content
   - Title: the mechanism, market logic, or product/business angle.
   - Content: how the story works underneath the headline. This is the main
     knowledge slide and should read like a compact article synthesis.

3. Slide 3: title + content + source footer
   - Title: the closing takeaway.
   - Content: what to watch next or the second-order consequence.
   - Footer: source/title label from the selected article.

The generated slide text must use this shape:

```text
Short title: Complete body sentence with real content and no truncation.
```

Target density:

- Slide 1: 60-80 words, usually 2-3 complete sentences.
- Slide 2: 70-95 words, usually 2-3 complete sentences.
- Slide 3: 60-85 words, usually 2-3 complete sentences.

The post should feel like a high-attention-span article compressed for a
low-attention feed: fast to scan, but genuinely informative.

An optional fourth slide, `Market Tape`, can be appended when the post mentions
a recognized ticker and live market data is available. It shows current price,
daily move, and a recent mini-chart. If market data is unavailable, the post
publishes without the fourth slide rather than using fake prices.

Posts should never publish when:

- a slide has no body text;
- a body is too short to contain analysis, currently below 45 words;
- a body is too long for the hipster layout;
- the text looks like a generic fallback;
- the selected source is not reflected in the generated copy.

Every generated run should be inspectable from `/control-center` on Render,
using `?token=<DASHBOARD_SECRET>`. The run trace must show candidate articles,
the selected article and score components, duplicate/theme rejections, copy
model details, raw structured copy output, base model slides, slide parsing,
image sources, recent Render logs, and the final quality-gate result.

## Current Visual Layouts

The refactor introduces three candidate format families for comparison before
they replace the current production layouts.

### `news_cut`

Clean editorial news format inspired by newspaper/front-page hierarchy.

- Real image is the first visual signal.
- Strong but restrained headline.
- Source, date/slot, and issue number are visible without becoming decoration.
- Best for fast market and business stories that need immediate credibility.

### `dossier`

Analytical magazine/report format.

- Image behaves like evidence inside a file.
- Headline is boxed and heavier.
- Body copy has room for mechanism and second-order effects.
- Best for evening analysis, power shifts, and daily editorial synthesis.

### `signal`

Fresh tech/editorial format for product, AI, infrastructure, and model news.

- Dark grid, modular panel, and high-contrast signal color.
- Designed to feel more contemporary and less like a generic card.
- Best for AI product, chip, cloud, startup, and software stories.

Prototype renders can be generated locally with:

```bash
PYTHONPATH=. python3 tools/prototype_formats.py
```

The command writes one sample story through all three families under
`output/format_prototypes/`.

### `hipster_tabloid`

Used by `market_open`, `tech_signal`, and `power_close`.

- Tabloid header with Cronisphere wordmark.
- Large photo block near the top.
- Black highlighted title with yellow, white, or red type.
- Body text below the title in smaller black highlighted lines.
- Source footer on slide 3.

Design note: the photo should be the main visual. Texture is allowed, but it
must not dominate the post.

### `hipster_field_report`

Used by `ai_lunch`, `night_dossier`, and `daily_editorial`.

- Framed field-note page.
- Large tilted photo block.
- Red/black highlighted headline system.
- Smaller body text below.
- Source footer on slide 3.

Design note: this layout should feel like an annotated magazine clipping, not a
generic AI-generated card.

## Editorial Memory

The memory file is `output/editorial_memory.json`. It is regenerated by the
daily editorial run and stores:

- the posts published during the Italian editorial day;
- the source label and compact takeaway for each post;
- recurring words from today and from recent days;
- open questions that should help the next editorial avoid repeating yesterday.

The daily editorial does not fetch a fresh article. Its synthetic source is
`Cronisphere Memory`, built from the day's published posts. Its three-slide
contract is:

1. Slide 1: the thesis of the day.
2. Slide 2: the shared mechanism underneath the finance and AI stories.
3. Slide 3: what Cronisphere learned today and the question left open.

Tone: literary Italian, compressed and sharp, with an early twentieth-century
flavor. The style may be inspired by Montale, Ungaretti, Svevo, and D'Annunzio,
but the copy must remain original, factual, and useful.

## Source Policy

Scheduled sourcing is restricted to selected authoritative outlets:

- Financial Times
- The New York Times
- The Washington Post
- The Economist
- Reuters
- Bloomberg
- The Wall Street Journal
- TechCrunch
- The Verge
- Wired
- MIT Technology Review
- The Information

If no relevant recent story exists from those sources, the slot should skip
instead of publishing filler.

## Visual Direction

The intended direction is hipster editorial, inspired by rough magazine culture:
high contrast, real images, highlighted text, source awareness, and a little
print texture.

Avoid:

- a single graphic motif dominating every post;
- empty slides that only contain a title;
- random text chunks used as slide titles;
- repeated generic lines;
- content that ends mid-thought;
- layouts that look like automated templates filled by accident.
