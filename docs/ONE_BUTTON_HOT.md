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
deployed commit and whether the one-day switch is armed. An authenticated
dispatch while it is off stops before loading music, sourcing or publishing.

## One-post launch

- Load the verified Nautico v2 excerpt ZIP into Render privately. Use an
  existing private mounted path, or `PUT /api/one-button-hot/approved-music`
  with `Content-Type: application/zip` and the existing dashboard secret
  header. The upload accepts only the pinned ZIP and stays on the current
  Render instance. After a restart, deploy or free-tier spin-down, load it
  after the new instance is live and shortly before the dispatch. The
  authenticated upload can be performed while the pilot is off. Keep the ZIP
  out of the repository, Actions artifacts and logs.
- At cutover, pause each old Reel-producing entry point, including scheduled
  and manual legacy workflows, the GitHub completion retry and scheduled
  watchdog, and the two external cron-job.org dispatch jobs. Check for any
  other dispatchers and in-flight sends. Reconcile unresolved Instagram
  receipts and queue leases. Retain all history and the first-send marker.
  The test deployment leaves those schedules running.
- Set `CRONISPHERE_REEL_CUTOVER=1` when retiring the old Render sender routes.
  Only after the separate one-post launch approval, set
  `CRONISPHERE_ONE_BUTTON_HOT=1` and `CRONISPHERE_ONE_BUTTON_HOT_DAY` to
  the Toronto date. Keep shared story claims and separate JPEG URL upload
  active. Use the current 09:00 opening, two-hour minimum gap,
  three-Reel cap and 21:00 cutoff. Direct Reels count toward the cap.
- After the dispatch, confirm the permalink and receipt. Remove the arming
  flag when the pilot closes. The date check and create-only marker also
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
