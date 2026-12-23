# Manual Reel operations

The current `main` workflow runs the [one-button Hot News pilot](ONE_BUTTON_HOT.md).
The instructions below describe the earlier preview rollout.

During the preview rollout, use **Cronisphere: Run one Reel** on `main`
and choose one series. The workflow has preview-only permissions and takes
no publish or resume input. Existing schedules and publishing continue.

**PREVIEW** identifies the completed private review export. The preview
archive includes the video, cover, caption, reviewed cover frame, quality
data and file digests. A voice-only preview is expected during this trial.
A failed run identifies the stage that stopped it. For a delivery smoke
test, choose Tech Files and enable the synthetic verification fixture.
That fixture exercises the renderer and private upload with fixture footage
and narration. Normal story and editorial checks still apply to live sourcing.

The NYSE
calendar is checked against the published 2026–2028 core schedule. Fresh Daily
Brief reporting is the default when a close is unavailable. Verify any
exceptional exchange closure or early close before using market-close wording.
[NYSE trading hours and holidays](https://www.nyse.com/trade/hours-calendars)

## Private review and audio setup

GitHub uploads this voice-only preview to Render using a short-lived GitHub
Actions identity token. Render checks the repo, workflow, environment, commit
and run before accepting an archive. Private review downloads are at
`/api/private-reel-previews/<run_id>` using the existing
`X-Dashboard-Secret` header. Render's filesystem can be cleared by a
restart or deploy. Download the archive promptly.
[GitHub Actions OIDC](https://docs.github.com/en/actions/reference/security/oidc)

A separate publish rollout still requires Render publication authentication
and durable, approved storage for exact resume and the Nautico excerpts.

Recover the tested Nautico kit privately from Instinct and obtain owner approval
for the worker-readable store before placing any excerpts there. The loader
accepts a digest-pinned private release asset using
`NAUTICO_PRIVATE_ASSET_ID` and `NAUTICO_KIT_SHA256`. The kit contains
`nautico.json` with the approved start, end and SHA-256 for each of the three WAV
excerpts. Keep masters, raw excerpts and credentials out of the public
repository, Actions artifacts, caches, logs and links. A voice-only result
reports `MUSIC_NOT_APPLIED`. Validate the recovered mixer and encoded audio
against the private audition before enabling publication.

## Owner-approved cutover

1. Inventory active Actions runs, Render jobs, queue leases, shared pacing and
   recent Instagram receipts. Stop superseded runs only when publication
   demonstrably has not started. Reconcile every uncertain Instagram send.
   Retain stale queue entries and receipts as evidence.
2. With the owner's access, pause both cron-job.org dispatch jobs and verify
   their disabled entries. Check any other project or local task that could
   start one of the retired workflows. A dispatch event alone does not
   establish whether a human or external service started it.
3. Enable the publish path in a separately approved change and deploy the receiver with `MANUAL_REEL_ONLY=1`,
   `NEWS_STORY_CLAIMS=1` and the dedicated receiver secret. Verify separate JPEG
   cover transport in URL upload mode. Check that legacy publishing endpoints
   refuse new sends and that private preview has no sender access.
4. After a specific live-send approval, confirm one Reel's workflow run, media
   ID, permalink, grid crop, painted ending, subtitles and sound. Extend to
   the remaining formats after that proof. Three actual same-day receipts are
   the proof for the operating model.

Tech Origins remains a separate editorial exception with archive-first sourcing,
a brown cover and its existing closer. On alternate Origins days it can
replace a lane when its separate path is approved, typically Tech Files. The
three-lane workflow does not deploy the local archive-first Origins candidate
or change its independent audio path.
