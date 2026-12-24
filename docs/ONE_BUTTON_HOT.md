# Hot News one-button pilot

Use **Cronisphere: Run one Reel** on `main`. Instinct can dispatch the same
workflow with no inputs when asked. The worker checks recent Instagram posts
and shared history, selects one corroborated development, and builds the
White Meme export. Render verifies the archive from that same Actions run and
serves the checked video and JPEG only through the authenticated media route
during delivery. An ambiguous response triggers receipt lookup. Keep the
existing first-send marker even if the result is uncertain. A successful
run reports the Instagram permalink.

The receiver is off by default. `GET /api/one-button-hot/status` reports the
deployed commit and whether the short pilot grant is currently active. An
authenticated normal dispatch while off stops before music, sourcing or publish.
Only the matching `moscardino1` GitHub actor ID can call the pilot endpoints.
Select `verify_only` on the same workflow to check the exact deployed SHA,
Instagram account, approved kit, current history and unused marker, then
build one real Reel using the normal free-provider path. Render verifies the
same run's exact video, JPEG cover, caption and audio. The check uses a
separate OIDC audience, deletes its temporary archive and media, and does
not reserve a send or call Instagram publish.
Use `voice_only` to test Andrew's audio and word timings from the GitHub
runner without selecting a story or contacting Render. It takes precedence
over the full verification option.
Both full modes use the same OpenRouter-first free text routing, including
Groq Free when the existing key is configured. An unavailable script-review
route stops with `HELD hot_script_provider_unavailable`. Exhausted review
budget reports `HELD hot_script_review_budget_exhausted`. Neither hold
selects another story or starts media preparation.
The normal live flow remains one dispatch, not a verification click followed
by a mandatory second step. The pilot always claims the shared News history
and uses a separate JPEG through URL transport. These choices apply only to
the authenticated pilot. They do not change the old senders or make those
senders participate in claims when their settings are off. Keep the existing
cutover and overlap checks before arming a live pilot.

## One-post launch

- When no private mount is configured, an authorized run loads the pinned
  Nautico v2 excerpt ZIP from the same GitHub release as the private preview
  workflow. It verifies the exact size and SHA-256 before installing a private
  cache on the current Render instance. A restart or spin-down can clear the
  cache; the next authorized run can reload it without another upload. A bad
  download or invalid configured mount holds rather than substituting audio.
  Advanced setup can use `CRONISPHERE_NAUTICO_KIT_PATH` or the existing private
  `PUT /api/one-button-hot/approved-music` upload. The verify-only check can
  populate the music cache while off without writing publication state.
- At cutover, pause each old Reel-producing entry point, including scheduled
  and manual legacy workflows, the GitHub completion retry and scheduled
  watchdog, and the two external cron-job.org dispatch jobs. Check for any
  other dispatchers and in-flight sends. Reconcile unresolved Instagram
  receipts and queue leases. Retain all history and the first-send marker.
  The test deployment leaves those schedules running.
- Set `CRONISPHERE_REEL_CUTOVER=1` when retiring the old Render sender routes.
  Only after the separate one-post launch approval, set
  `CRONISPHERE_ONE_BUTTON_HOT=1`, `CRONISPHERE_ONE_BUTTON_HOT_DAY` to
  the Toronto date, and `CRONISPHERE_ONE_BUTTON_HOT_START` and
  `CRONISPHERE_ONE_BUTTON_HOT_EXPIRES` to explicit ISO timestamps with offsets.
  Both must be on that Toronto date, nonempty, at most one hour apart, and
  inside the pilot day; rechecked right before Instagram sends. Keep shared
  story claims and separate JPEG URL upload
  active. Use the current 09:00 opening, two-hour minimum gap,
  three-Reel cap and 21:00 cutoff. Direct Reels count toward the cap.
- After the dispatch, confirm the permalink and receipt. Remove the arming
  flag when the pilot closes. The short window and create-only marker also
  prevent this pilot from becoming a recurring sender.

## Staged five-post timing

The separate cadence model uses Toronto targets at 07:00, 11:30, 15:30,
17:00 and 20:00, a minimum 80-minute gap, up to ten minutes after each
target, five total Reels including direct posts, and the 21:00 cutoff.
The first planned manual start is 06:30. The timing tests cover a render
ready early, a 15:40 receipt followed by 17:00, late cutoffs and the cap.
Live sourcing and provider processing time still need to be measured.
Multiple same-day episodes need separate durable keys and a follow-up
activation after the first confirmed Reel.

## Local diagnostic (no delivery authority)

`python -E -m tools.hot_export_diagnostic --snapshot /private/hot-snapshot.json
--music-kit /private/nautico-excerpts-v2.zip` is a separate command, not an Actions
mode. Supply the pinned Nautico kit and a current local editorial snapshot with
exactly `as_of` (timezone-aware ISO timestamp), `recent_colors` (newest first),
`history` (at least one item with `title`, `narration` and `urls`), `last_track`
(track name or null) and `previous_meme_art` (list of previously used IDs).
Include recent editorial stories, including the known pending development, so
it is excluded without making any delivery decision or changing its record.
The snapshot is not an account, pacing, or publication-clearance check.

Use only existing eligible free model routes and separately scoped credentials:
`OPENROUTER_API_KEY`, optional `GROQ_API_KEY` for an existing Free account, and
optional `PEXELS_API_KEY` / `PIXABAY_API_KEY` for media lookup. The command does
not read `.env` or inherit delivery authority. Do not run it with a publisher
workflow or hand it publishing credentials. The existing strict and live paths
still enforce all delivery requirements. A local pass checks the exact export
bytes, keeps no media or delivery archive, and does not produce a preview run
ID, a permit, a publish result, or a verified account readiness claim.
