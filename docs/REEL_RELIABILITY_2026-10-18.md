# Reel delivery audit — 18 October 2026

The requested cadence is two technology Reels plus one news Reel **every day,
including weekends**. Carousel publication remains disabled. Times below use
America/New_York (the same current offset as Toronto).

| Slot | Time | Output |
|---|---|---|
| Morning | 11:30 | Tech Files: one practical explanation |
| Afternoon | 15:30 | Tech Origins / weekly Scandals; another reviewed Tech Files story when that episode cannot be produced |
| Evening | 19:15 | After the Close on weekdays; Daily Brief current news on weekends, or when reliable closing reports are unavailable |

The previous schedule provided only two weekday Reels and one weekend Reel.
Three daily posts were never actually configured. A successful watchdog or a
scheduled job that skipped before its slot was not evidence of publication.

## Confirmed failures

| Run | Eastern start | Cause | Correction |
|---|---|---|---|
| [38974070399](https://github.com/moscardino1/cronispherender/actions/runs/38974070399) | 16 Oct, 18:09 | Kindle episode exhausted eligible stock footage. One real Kindle clip failed the prominent-subject frame gate. | Broader literal queries, metadata ranks rather than discards candidates, unchanged frame gate; reviewed alternate story when footage remains unsuitable. |
| [38990263795](https://github.com/moscardino1/cronispherender/actions/runs/38990263795) | 16 Oct, 21:18 | A valid AP article used “AP Business Writer”; the parser required plural “Writers”. | Accept both forms; source, author, full-body and session checks remain. Live source collection recovered AP and Kiplinger. |
| [39071700976](https://github.com/moscardino1/cronispherender/actions/runs/39071700976) | 17 Oct, 17:37 | All Volkswagen editorial drafts failed a generated visual-contract/subject mismatch. | Compile literal shot contracts from the catalog, review the existing short script first, and prevent models from inventing required props. |
| [39168858356](https://github.com/moscardino1/cronispherender/actions/runs/39168858356) | 18 Oct, 17:40 | The old Wi-Fi draft repeatedly restated the radio-echo problem instead of adding a supported payoff. | Revised the catalog's short explanation; independently reviewed production can choose another tech story if the script or footage remains unsuitable. |

Instagram and durable publication records showed no delivered Reels on 16–17
October at audit time. Runner recovery was handling allocation errors only;
content failures and missing deliveries were not being recovered.

## Implemented reliability changes

- The watchdog checks the three durable publication records, not workflow badge
  colour. It dispatches due missing slots after a 45-minute cooldown, with at
  most three worker dispatches per slot/day and active-job checks. Allocation
  recovery remains limited to jobs that never executed a step.
- Each format has its own Actions concurrency group. The Render publication
  lock and atomic GitHub intent still prevent duplicate posts. A shared status
  endpoint changing job IDs cannot invalidate a confirmed publication receipt.
- A failed job preserves small private checkpoints for one day. Retries validate
  source freshness, script approval, content fingerprints and media digests,
  then reuse completed stages. Approved audio is keyed to the exact words,
  voice and synthesis code. No candidate-download directories or secrets are
  checkpointed; archives are capped at 40 MB per checkpoint.
- Origins production failures before publication can switch to a separately
  reviewed Tech Files story in the **same afternoon ledger slot**. An uncertain
  Instagram intent is reconciled rather than republished. Explicit archived
  recovery and previews do not silently switch stories.
- Current reporting uses attributed full article bodies from approved public
  feeds and two independent publishers. News has a 24-hour weekday / 48-hour
  weekend window; practical explanations have a 48-hour window. Each sentence
  binds to actual source evidence before visual packaging. Later editions
  prefer different source pairs and reject substantial script repetition.
- Writing and independent text review use the existing free Groq allowance;
  free OpenRouter models remain the fallback and visual reviewers. Writer and
  reviewer identities are kept separate. No paid model fallback was added.

## Visual quality and consistency

The existing highlighted Roboto style, 3-second spoken cover, series follow card
and subsequent source credits remain. Narration targets 60–80 words and roughly
30 seconds; ending cards can extend the total. The live recovery example is
32.24 seconds, including six seconds of ending cards.

All narrated scenes require licensed moving footage and provenance. Stock
metadata ranks search results, while actual sampled source frames and rendered
frames decide approval. Photographs are limited to the cover and card design.
Software stories use relevant physical context plus explanatory overlays;
generic chips do not stand in for software. A manually identified wired switch
is specifically blocked from wireless-router scenes after a false model pass.
Subject prominence, real-motion, relevance and synthetic-footage gates remain.
Rendering verifies the actual opening, follow and final frames against their
cards, including the correct publication dates of the source articles.

## External implementations considered

**[MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo)** is the
closest architectural fit: MIT-licensed Python, stock media, Edge TTS and FFmpeg.
Its [task service](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/app/services/task.py)
and [material service](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/app/services/material.py)
illustrate staged work, retained assets, validated downloads and sufficient
footage duration. These patterns informed the changes; no repository migration
or third-party implementation was imported.

[short-video-maker](https://github.com/gyoridavid/short-video-maker) would add a
Node/Remotion and local model stack. [MoneyPrinterV2](https://github.com/FujiwaraChoki/MoneyPrinterV2)
covers broader social automation with a different runtime/licensing scope.
Neither is a better direct replacement for the current production system.

GitHub's [concurrency documentation](https://docs.github.com/en/actions/concepts/workflows-and-actions/concurrency)
explains why sharing one pending group across distinct formats could discard a
queued format. Separate format groups retain the existing publishing lock.

## Cost boundary and validation

No paid API, new hosting service or analytics workflow was introduced. Scheduled
watchdog checks fell from 48 to four per day. Checkpoints and review artifacts
expire after one day; retries and model requests remain bounded. Three daily
renders still consume private-repository Actions minutes and storage. GitHub's
[included allowance](https://docs.github.com/en/billing/reference/product-usage-included)
is shared with the account; a zero-dollar spending stop has **not** been verified
with the available token. Free-only APIs do not by themselves guarantee a zero
GitHub invoice.

Validation includes focused automated tests, Python compilation, workflow YAML
parsing, an actual complete render, artifact validation, inspection of the
opening/follow/final frames, and direct Instagram publication verification.
The new [Tech Files workflow smoke test](https://github.com/moscardino1/cronispherender/actions/runs/39197070231)
completed successfully on revision `94ef5c6`; focused automated validation passed
306 tests.
The recovered morning Tech Files was confirmed as media **17943487926361628**:
[OpenAI Agents Exploit Credentials](https://www.instagram.com/reel/DepLoCVEjTr/),
published 18 October at 13:07 Eastern. Afternoon and evening delivery remain
scheduled targets, not claimed completed posts.
