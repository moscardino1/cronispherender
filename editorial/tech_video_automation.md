# Reels-only publishing (14 October 2026)

Carousel publishing is paused in `editorial/publishing.json`, the scheduled-post
API and the worker. Its Actions workflow is disabled and has no cron trigger;
the runner recovery workflow excludes it. Previews remain possible.

Priority: Tech Origins at 15:30 Eastern and After the Close at 19:15 on market
weekdays. Origins has one 20:15 catch-up, after the October UTC quota reset.
News has 20:15/21:15 catch-ups and refuses stale sessions. GitHub schedules may
arrive late. A successful skipped job is not a publication confirmation; require
the durable ledger and an Instagram media ID. Weekends retain the existing
Origins/Saturday Scandals slot; there is no invented weekend market close.

Reserve the free quota for today's reels: tomorrow's preparation is manual-only,
and the old October 11 recovery launcher is disabled. Routine YouTube uploads
are off. There is no paid-model fallback or analytics workflow.

Frame review sends three native-aspect images in one request, with explicit
coordinate units converted to 0–1. Every timestamp, subject area and relevance
check still must pass. Landscape clips are never shrunk by artificial portrait
padding. Source plus finished-cut review needs six successful calls for a
three-scene Origins episode, instead of eighteen, plus editorial calls/retries.
The per-episode 24-request ceiling remains. This reduces usage; it cannot
promise delivery during a free-provider outage or exhausted account quota.

## Editorial contract

`tech_video_policy.json` and `prompts/tech_video_*.md` specify the audience, voice,
runtime, prohibited filler, visible subjects and rejection criteria. The first two
source-reviewed narrations remain fixed; the editor improves the concrete ending,
headlines and shot plans. Each scene gets three same-subject search alternatives
and a `visual_contract` describing what must be visible and misleading substitutes.
Where the catalog already defines a visual contract, its shot contract, queries
and visual note are fixed. The editor cannot replace obtainable illustrative
subjects with an exact reconstruction of a historical process.

A separate model reviews the candidate against the catalog's original narration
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
4 or 5 is required for each frame; the first fully accepted candidate is selected.
All three individual frames are reviewed together. Missing observations or a rejected frame fail the candidate.
The motion check also rejects sampled sequences with no detectable visual change.
Raw stock labels are not a typography gate; any essential subject detail must
still be identifiable for a relevance score of 4–5. Readable composited headlines
and captions remain mandatory in every finished-frame review.

The finished MP4 receives another three-frame inspection per narrated scene,
after the opening hold and after captions/cropping. The existing opening, follow
and final-credit frame comparisons, audibility, speech alignment, dimensions,
provenance and duration checks still run. A failed visual plan can be revised once
and rendered again. Provider outages never become a positive verdict.

JSON evidence records the model, sampled timestamps, visible observations, scene
and media hashes, policy version and rejected candidates. Sample sheets are kept
in review artifacts for two days. This is automated sample-based review, not
human approval or a guarantee that every frame is correct.

## Ready queue and publishing

`prepare-tech-history.yml` prepares one upcoming episode. It uploads the seven
fixed artifact files only after all
checks pass. The name contains the date and a fingerprint of the episode, policy,
editor and renderer. An unchanged ready episode is restored, not regenerated.

`daily-tech-history.yml` first checks the durable publication ledger. Already
published days skip; uncertain attempts reconcile using the original marker.
For an unpublished day it restores a matching ready artifact automatically. If
none exists, the same reviewed preparation runs on demand. A missing/negative
review is never bypassed to make a deadline. Failed preparation can be retried by
a manual preparation or scheduled catch-up run without risking a duplicate post.

The receiver requires artifact protocol **3**, a matching policy/catalog, and
hash-bound editorial plus final-scene reviews. It independently rechecks the media
and cards. The exact reviewed MP4 is published; no stock search or model rewrite
runs after approval. Old protocol-2 recovery artifacts must be regenerated.

Run a non-publishing preview with:

```sh
python -m tools.tech_video_queue --date 2026-10-12 --output /tmp/tech-ready
```

The preparation workflow can also be manually dispatched to prepare tomorrow.
Analytics are pulled on demand outside Actions; no analytics workflow or automatic
performance-driven policy rewriting is enabled.

## Cost controls

Tech video editing and visual review use only models advertised with zero prices,
with explicit zero-dollar provider ceilings for prompt, completion, image and
request charges. There is no Groq or paid-model fallback in this path. Each episode
has at most 24 model requests across editorial, footage and final-frame reviews,
including revisions. Missing free capacity fails the run and leaves publication
for a later attempt; it never bypasses checks or selects a paid model.

Manual preparation times out after 30 minutes and reuses valid ready
artifacts. Ready videos and review evidence expire after two days. These limits
reduce Actions usage but do not enforce an account spending cap.

For this private repository, the account owner must set an Actions budget of $0
with **Stop usage when budget limit is reached** in
[GitHub billing budgets](https://github.com/settings/billing/budgets).
See [GitHub's budget instructions](https://docs.github.com/en/billing/how-tos/set-up-budgets).
Until that control is enabled, zero GitHub spending is not guaranteed. It is a
one-time account setting, not a human approval gate for posts. Exhausting included
capacity can delay posts; quality and daily delivery cannot both be guaranteed
when free providers or runner capacity are unavailable.

The October 11, 2026 camera recovery has a temporary quota-reset launcher in
`recover-tech-origin-oct11.yml`: 20:10 Eastern, at most two scheduled launcher
runs, skipping a date already marked published. It dispatches the normal recovery
pipeline and retains its editorial, visual, media and duplicate checks. After two
launcher runs, its job skips without allocating a runner. Scheduled start times
can be delayed by GitHub; a queued retry is not confirmation of publication.

Subject framing uses the union of the three reviewed boxes with a 12% margin,
then fits that crop in a 1080×1050 area below the headline. The finished Origins
cut is reviewed again after cropping. After the Close uses the same source-frame
review and crop selection; its metadata and duration remain independently checked
by the publisher. Follow/credits/cover comparisons inspect actual decoded frames.
