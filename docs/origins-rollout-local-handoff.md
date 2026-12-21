# Archive-first Origins: local production-base handoff

This revision is prepared against `moscardino1/cronispherender` main `7214e3758657ab0628c226c80df1173e4913ad54`. It contains the tested archive-first core, a second pinned fixture, and an inactive three-slot planner/atomic-claim primitive. It does not alter a workflow, active schedule, publisher contract, Render configuration, queue, or Instagram. The temporary workflow edits from the TIROS validation branch must not be merged into production.

## What the code establishes

- Both named proofs start from a bounded, byte-pinned primary archive and pinned still. The file is verified before editorial preparation. Existing critic and independent headline-source checks remain required. Archive beats are long enough for the measured speech, use moving source video and cannot call stock search as a silent fallback. Archive trim outputs contain no original audio or source metadata/timecode streams.
- The second proof uses the actual Landsat 1 launch, an on-Earth color-filter demonstration of the scanner output, and people using Landsat imagery for land-use mapping. No scene depicts the mirror in orbit. The USGS false-color cover is the July 25, 1972 first-light Landsat 1 image of Texas, not an image of the New England area discussed in the third clip. The card takes its actual footage source from its bound credit instead of inheriting TIROS's NOAA label.
- `publication_cleared` in the Landsat rights record means the specific verified visuals can be used in factual, non-endorsed editorial work. It does not clear stand-ins for review, promote the private output, certify third-party media outside the selected ranges, or permit advertisements. Both proof ID families and the `archive_preview` marker are rejected by the live artifact validator. TIROS footage's publication rights remain unresolved; TIROS was already posted and is ineligible for a repeat.
- `tools.three_slot_shadow` prints three Toronto slot positions without modifying anything. It prototypes create-only GitHub Contents claims keyed by Toronto date and position, not by lane or trigger. Even if two callers disagree on the lane it returns only one winner; timeout/ambiguity returns a hold, with no blind retry. Tests simulate atomic storage behavior. No cron, workflow, Graph client or credential is attached to the module.

## Proposed three-slot route (not activated)

| Position | Toronto | Proposed route |
| --- | ---: | --- |
| Morning | 09:15 | Existing Tech Files |
| Midday | 13:30 | Brown Tech Origins every other Toronto calendar day, otherwise a fresh eligible Hot story |
| Evening | 17:30 | Existing After the Close / Daily Brief lane |

A Saturday Tech, Drawn episode can replace morning or evening; the planner refuses a fourth position and does not replace eligible Origins. Date parity uses elapsed calendar days from a confirmed first date, not day-of-month or a UTC timestamp. Example shadow run, using a candidate date only:

```sh
python -m tools.three_slot_shadow --date 2026-12-22 --first-origins 2026-12-22 --saturday-drawn off
```

No lane is guaranteed to publish if actual rights, review availability, freshness or factual footage are insufficient. The planning primitive blocks when the live evidence is unknown, the publication window is closed, spacing is not yet available, the story is already published, a worker is queued or active, a publisher intent is ambiguous, or an older authorized delivery is in queue. In the rollout, decide queue precedence and confirm whether retries may consume an already-open slot's reserved budget; they never open a fourth slot.

## Before enabling anything

1. Set the first Origins date from verified Instagram/ledger state. Dec. 22 is a candidate because the most recent visible Origins was the Dec. 20 TIROS manual reel; recheck before anchoring. Decide whether Saturday Drawn replaces morning or evening or stays outside automation. Verify current external scheduler status; select one authoritative clock source and confirm the rollback path. Existing GitHub lane clocks, GitHub watchdog clocks and cron-job.org can all currently contribute. A local shadow plan alone is not a cutover.
2. Verify Landsat against the complete relevant manual and automated history again. A signed-in recent profile review and 49 current GitHub content/Origins state records showed no match under Landsat, ERTS-1, Norwood, or multispectral scanner. This is not proof across the whole Instagram archive.
3. Add a separate reviewed production assignment for the Landsat identity, no preview alias. Build server-side receiver checks that bind authorized day and production assignment, tracked input digest and edited shot recipe, actual reviewer results and heading evidence, brown cover and actual rendered pixels, rendered video and receipt. Keep the current receiver's preview rejection. Verify a distinct run with genuine independent editorial and headline review, and deploy/receiver/pacing/receipt checks only in an explicitly authorized no-publish staging mode. Do not upload or repurpose the local proof. The successful hosted TIROS run proved the archive mechanism, not independent editorial review of Landsat or an end-to-end delivery receipt.
4. Wire chosen clock and watchdog through the same durable slot claim. Combine it with current queued worker, uncertainty, freshness, manual-dedupe and spacing reads; on a claimed dispatch timeout, reconcile the existing run and intent before any authorized retry. Do not delete a claim to manufacture a retry. Test the real adapter and recovery/read-back before activation; this revision only tests the storage-facing atomics against a local model. Guard startup so a new worker does not start without a verified slot claim. The publish ledger remains a second, independent barrier.
5. Disable the old clock producers before enabling the one replacement, after reconciling active runs and queue. Roll back by disabling the new owner before restoring old schedules. Verify the first day from three planned positions, not the number of Actions runs. Off-day Hot requires a timely verified candidate; no stale substitute should be dispatched merely to fill space.

## Primary sources and evidence

- NASA Landsat 1 mission: https://science.nasa.gov/mission/landsat-1/
- NASA Goddard 1973 archive, named visual credit and full master: https://science.nasa.gov/svs/landsatfrom-the-archives/
- NASA editorial media rules: https://www.nasa.gov/nasa-brand-center/images-and-media/
- USGS first-light image and explicit public-domain designation: https://www.usgs.gov/media/images/landsat-1-first-light-image-texas
- USGS instrument and mission details: https://www.usgs.gov/landsat-missions/landsat-1
- Library of Congress instrument technical background: https://blogs.loc.gov/maps/2025/03/the-oscillating-mirror-that-changed-earth-science/
- Prior TIROS manual reel for identity and cadence: https://www.instagram.com/cronispherenews/reel/DhLREizxRdd/
- Successful distinct no-post workflow outcome for the TIROS engineering pilot: https://github.com/moscardino1/cronispherender/actions/runs/50871962875

The locally rendered Landsat proof used the real Edge narration, checked primary source text and real archived footage. The two editorial judgments were stand-ins; finished-video QA checked the original export (`2c965665961c0a796b0ce3827fe717ef33d4aff33c4fe6490a2088f607bf9499`), and the chat copy was re-encoded. No authenticated GitHub, Render receiver, Instagram, schedule, or token operation was done during the Landsat work.
