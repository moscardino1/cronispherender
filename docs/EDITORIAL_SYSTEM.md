# Cronisphere Editorial System

This document describes what the automated posts are supposed to be, when they
run, and which layout each slot uses. It is the reference for future visual and
copy changes.

## Daily Schedule

GitHub Actions runs in UTC. In Italian daylight-saving time, add two hours.

| Slot | UTC | Italy summer time | Topic | Layout | Editorial role |
| --- | ---: | ---: | --- | --- | --- |
| `market_open` | 06:45 | 08:45 | Finance | `hipster_tabloid` | Fast market signal |
| `ai_lunch` | 10:45 | 12:45 | AI | `hipster_field_report` | AI business/product brief |
| `tech_signal` | 13:15 | 15:15 | AI/tech | `hipster_tabloid` | Product, models, chips, infra |
| `power_close` | 15:45 | 17:45 | Finance | `hipster_tabloid` | Capital, incentives, second-order effects |
| `night_dossier` | 19:45 | 21:45 | AI/tech | `hipster_field_report` | Deeper evening analysis |

The YouTube daily Short runs at 19:00 UTC and summarizes the Instagram posts
already available before that cutoff.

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

## Current Visual Layouts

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

Used by `ai_lunch` and `night_dossier`.

- Framed field-note page.
- Large tilted photo block.
- Red/black highlighted headline system.
- Smaller body text below.
- Source footer on slide 3.

Design note: this layout should feel like an annotated magazine clipping, not a
generic AI-generated card.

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
