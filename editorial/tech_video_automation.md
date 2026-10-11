# Automated Tech Files production

The scheduled Tech Origins / Saturday Tech Scandals pipeline prepares the next
three publication dates at 02:10 and 10:10 Eastern. It uses the existing encrypted
OpenRouter, Groq and stock-provider secrets. It needs no per-video approval.
Preparation has no Instagram credentials and cannot publish. Dates, episode IDs,
series, covers, historical sources and publication intents retain their existing
meaning. It does not move a future story into another story's publication date.

## Editorial contract

`tech_video_policy.json` and `prompts/tech_video_*.md` specify the audience, voice,
runtime, prohibited filler, visible subjects and rejection criteria. The first two
source-reviewed narrations remain fixed; the editor improves the concrete ending,
headlines and shot plans. Each scene gets three same-subject search alternatives
and a `visual_contract` describing what must be visible and misleading substitutes.

A separate provider reviews the candidate against the catalog's original narration
and fact notes, with exact supporting quotations for each scene. This is constrained
editing of already reviewed facts, **not** independent web research or an assertion
that a model visited the primary source. New historical stories still require a
source-reviewed catalog entry. The queue warns/fails visibly when that finite
catalog is exhausted; it never invents stories or silently repeats published ones.

The editor has three attempts; failed checks are returned as concrete feedback.
Identity, historical caveats and source changes are forbidden. Narration remains
45–65 words, measured at normal speed, up to 30 seconds before follow/credits.

## Video evidence

Only real licensed video candidates with full provenance are considered. Each
scene has at most six downloaded candidates, with attempts reserved for three
different queries. Three frames spanning the used excerpt are sampled. A free
vision-capable model evaluates the actual visible subject/action, misleading
context, generated/still material and visibility. Scores 1–3 fail. A clear score
5 may stop the search; otherwise the best of two accepted candidates is selected.
The motion check also rejects sampled sequences with no detectable visual change.

The finished MP4 receives another three-frame inspection per narrated scene,
after the opening hold and after captions/cropping. The existing opening, follow
and final-credit frame comparisons, audibility, speech alignment, dimensions,
provenance and duration checks still run. A failed visual plan can be revised once
and rendered again. Provider outages never become a positive verdict.

JSON evidence records the model, sampled timestamps, visible observations, scene
and media hashes, policy version and rejected candidates. Sample sheets are kept
in review artifacts for seven days. This is automated sample-based review, not
human approval or a guarantee that every frame is correct.

## Ready queue and publishing

`prepare-tech-history.yml` prepares dates independently (one failed date does not
cancel the others). It uploads the seven fixed artifact files only after all
checks pass. The name contains the date and a fingerprint of the episode, policy,
editor and renderer. An unchanged ready episode is restored, not regenerated.

`daily-tech-history.yml` first checks the durable publication ledger. Already
published days skip; uncertain attempts reconcile using the original marker.
For an unpublished day it restores a matching ready artifact automatically. If
none exists, the same reviewed preparation runs on demand. A missing/negative
review is never bypassed to make a deadline. Failed preparation can be retried by
the next scheduled preparation or catch-up run without risking a duplicate post.

The receiver requires artifact protocol **3**, a matching policy/catalog, and
hash-bound editorial plus final-scene reviews. It independently rechecks the media
and cards. The exact reviewed MP4 is published; no stock search or model rewrite
runs after approval. Old protocol-2 recovery artifacts must be regenerated.

Run a non-publishing preview with:

```sh
python -m tools.tech_video_queue --date 2026-10-12 --output /tmp/tech-ready
```

The preparation workflow can also be manually dispatched to fill all three slots.
No automatic performance-driven policy rewriting is enabled. Retention analytics
and new-story research are separate extensions; changing editorial policy should
be evaluated against actual examples before becoming a publication requirement.
