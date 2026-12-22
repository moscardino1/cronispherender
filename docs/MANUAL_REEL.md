# Manual Reel operations

Use **Cronisphere: Run one Reel** on `main`. Choose one series and mode. The
normal lineup is Hot News, Tech Files and Daily Brief. Treat three confirmed
Reels as the Toronto-day target. Skip a lane when the reporting, evidence or
existing receipt makes it ineligible. Any assistant starts are separate,
authorized manual dispatches. Before each dispatch, check today's Actions runs
and Instagram receipts, including direct posts. If the approved repo-scoped
Actions write grant and signed-in UI are unavailable, Alessandro can start the
same workflow in GitHub. [GitHub manual starts](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

- **PREVIEW** gives the run ID of a private export. Open the matching draft
  release in the approved private review repository. The archive contains the
  video, cover, caption, reviewed cover frame, quality data and byte digests.
- **PUBLISHED** means Instagram returned a media ID. If the permalink lookup is
  pending, reconcile by the existing receipt before any further send.
- **HELD** identifies the reason and next eligible time when known. For a
  same-day compatible export, select Publish with the exact review run ID after
  resolving the hold. An unknown receipt calls for reconciliation first.
- **FAILED** identifies the failed stage. **SKIPPED** identifies an existing
  receipt or an ineligible episode. Start an explicit fresh build when an old
  export lacks the current contract.

A protected publish dispatch may build and send one new Reel. Hand-picked Hot
or Brief sources require an exact preview with the same URLs and source policy.
Old dated replays and queue IDs are outside the manual workflow. The NYSE
calendar is checked against the published 2026–2028 core schedule. Fresh Daily
Brief reporting is the default when a close is unavailable. Verify any
exceptional exchange closure or early close before using market-close wording.
[NYSE trading hours and holidays](https://www.nyse.com/trade/hours-calendars)

## Private review and audio setup

Configure the `cronisphere-reel-preview` and `cronisphere-reel-publish`
environments on main. Restrict the publish environment to the owner-approved
route. Reuse the provider secrets and preserve public workflow logs as status
only. Provide `REEL_PRIVATE_REPO` and a narrowly scoped
`REEL_PRIVATE_TOKEN` for a separate private repository whose draft releases
hold exports. Reviewers need access to its drafts. The publish environment
also uses the existing scheduled receiver secret, Render URL, a repo-scoped
`REEL_STATE_TOKEN`, and the dedicated `MANUAL_REEL_RECEIVER_SECRET` shared only
with the receiver. [GitHub release API](https://docs.github.com/en/rest/releases/releases)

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
3. Deploy the receiver with `MANUAL_REEL_ONLY=1`,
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
