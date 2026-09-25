# September 25: publishing and cover verification

## Confirmed production evidence

- PR #4 (cover photo recovery/headline fitting) and PR #5 (Insights token
  forwarding/persistence) are merged. Render deployment 6665907540 for commit
  2bd23c4 reports success at 2026-09-25 17:00:40 UTC.
- Instagram runs 36156531353 and 36180553999 failed before generation with
  Graph authentication error 190/460. The user confirmed the production token
  has not yet been renewed. Renew IG_GRAPH_ACCESS_TOKEN in Render and deploy;
  never commit credentials. Code changes cannot repair a revoked token.
- Insights run 36154344055 also failed authentication. Yesterday's run
  36020178771 reported 44 snapshots, but data/instagram_insights.json is absent
  from GitHub. The persistence correction is deployed but has not yet been
  verified with a successful authenticated collection.
- Reel run 36082508470 published media 18116434690958083 with
  hook_experiment=null. The original three-Reel gate also disabled explicit
  cover creation, so improving render_cover alone could not affect that path.
- History records September 24 Market Open at 11:52:28 ET and AI Lunch at
  15:34:06 ET. Today's first listed Instagram workflow began at 11:47:20 ET.
  Current cron checks :07/:22/:37/:52; it does not guarantee :45 publication.
  Why scheduled invocations are this sparse has not been established. Do not
  label the schedule fixed or attribute the entire delay to a proven cause.

## Narrow follow-up correction

- Retain PR #4's implementation and the three-Reel experimental ordering limit.
- Require an explicit photo/headline cover and first-three-second overlay for
  every new daily video, independently of the experiment budget.
- Reject Instagram publication if the cover is absent or invalid.
- Normalize appended hashtags when matching recovered captions to original
  story photos in durable history.
- 41 focused cover/video/Insights tests pass; changed Python compiles and diff
  whitespace validation passes. An unpublished cover was visually inspected
  using September 24's actual AI post source photo. No live post was triggered.

## Growth is not established

The September 15 baseline was 42 followers. The user reports no gain; current
counts cannot be independently refreshed while authentication is broken.
Do not call posting volume, passing tests, or a non-black cover growth success.
The reviewed preview still uses a generic AI stock photograph and a long
news headline. Visual relevance and concise, source-faithful copy still need
editorial evaluation, separately from the rendering correction.

After credentials are restored: verify one publication, persist a fresh
account/Insights snapshot, and review reach, saves, shares, genuine comments
and follows. Missing data is unknown, not zero. Do not run bulk retries,
publish duplicate posts, buy followers, or automate promotional comments.

Existing uncommitted growth_plan.md changes and data/instagram_growth/ were
left untouched to avoid interfering with parallel work.
