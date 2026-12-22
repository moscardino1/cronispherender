# Cronisphere News Bot

Cronisphere turns a scheduled editorial slot or Telegram topic into an Italian Instagram carousel. The scheduled production path is designed for Render Free and avoids browser automation:

1. GitHub Actions triggers a scheduled slot on Render.
2. RSS/NewsAPI gather context.
3. OpenRouter writes slide copy, caption, hashtags, and visual prompts.
4. Pexels/Pixabay provide image backgrounds.
5. Pillow renders the carousel slides.
6. The quality gate checks source anchoring, layout constraints, and title rules.
7. Instagram Graph API publishes the carousel directly.

The older Playwright browser publisher is still available locally with `IG_PUBLISH_MODE=playwright`, but Render should use `IG_PUBLISH_MODE=graph`.

## Render Setup

Create the service from `render.yaml` or configure a Docker web service manually:

- Runtime: Docker
- Dockerfile: `Dockerfile.render`
- Plan: Free
- Health check path: `/health`
- Start command: leave blank

Required Render environment variables:

```env
TELEGRAM_MODE=webhook
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
TELEGRAM_WEBHOOK_SECRET=...
DASHBOARD_SECRET=...
DASHBOARD_CACHE_TTL_SECONDS=600
DASHBOARD_MAX_RUNS=20

OPENROUTER_API_KEY=...
OPENROUTERKEY=...
OPENROUTER_MODEL=openai/gpt-oss-120b:free
# Optional independent fallback; use a Groq Free-plan account.
GROQ_API_KEY=...

IMAGE_MODE=search
IMAGE_PROVIDER=api
IMAGE_PROVIDERS=pexels
PEXELS_API_KEY=...
PIXABAY_API_KEY=

IG_PUBLISH_MODE=graph
IG_GRAPH_ACCESS_TOKEN=...
IG_GRAPH_USER_ID=1784...
IG_GRAPH_API_VERSION=v23.0
IG_AUTO_STORY=true
PUBLIC_MEDIA_SECRET=...
```

`IG_GRAPH_USER_ID` must be the Instagram professional account ID from `instagram_business_account.id`, not the Facebook Page ID.

With `IG_AUTO_STORY=true`, every successful Graph API carousel is followed by a
1080x1920 Story built from the cover slide. Story failures are logged separately
and do not mark the already-published feed post as failed.

Do not commit `.env`, `session/*.json`, `output/`, or `cronisphere.log`.

## Render Dashboard

The Flask web service exposes three lightweight routes:

- `/health`: tiny Render/UptimeRobot health check.
- `/`: public safe status page with no quotas, captions, tokens, or errors.
- `/dashboard?token=<DASHBOARD_SECRET>`: private dashboard with provider checks, quotas, recent runs, previews, captions, and publish status.
- `/control-center?token=<DASHBOARD_SECRET>`: private visual control center for editable editorial config, recent Render logs, and per-post tracing.
- `/api/status?token=<DASHBOARD_SECRET>`: private JSON version of the dashboard.
- `/api/format-lab`: private manual lab-only renderer for Margin-inspired Cronisphere visual prototypes. It never publishes to Instagram.
- `/api/scheduled-post?slot=market_open|ai_lunch|tech_signal|power_close|night_dossier|daily_editorial|schedule_announcement`: private trigger used by GitHub Actions. Authenticate with the `X-Scheduled-Post-Secret` header.
- `/api/scheduled-status?token=<SCHEDULED_POST_SECRET>`: private status endpoint polled by GitHub Actions while a scheduled job runs.
- `/api/editorial-highlight`: one-time protected publisher for the five editorial onboarding Stories.

Provider checks are cached in memory for `DASHBOARD_CACHE_TTL_SECONDS` so opening the dashboard does not constantly hit OpenRouter, Pexels, Pixabay, Meta, or Telegram. New output folders get a `run.json` manifest with preview and publish status; older folders still appear with status `unknown`. New traces include the selected story, ranked alternatives, rejected candidates, raw structured copy output, base model slides, parsed final slides, and image sources.

The manual `Hourly Format Lab` workflow calls `/api/format-lab` on Render and
refreshes `output/format_prototypes/`. The private control center shows the
latest lab run under `Format Lab` so new visual directions can be reviewed
without posting.

## Private Reel preview rollout

**Cronisphere: Run one Reel** generates one private White Story preview on demand.
The existing scheduled jobs continue to own publishing. See
[manual Reel operations](docs/MANUAL_REEL.md) for setup and cutover.

## Daily Scheduled Posts

Daily Tech Origins/Scandals, Tech Files and news reels have a **60-second total
export limit**, including the opening cover, follow card and credits. Writers
aim for roughly 95–115 spoken words and 45–55 seconds overall when the source
material supports it. The cover holds for three seconds while narration starts;
the two-second follow card and four-second credits follow the full narration.
Normal-speed audio and the final rendered duration are measured before upload.
Sparse stories may finish sooner; scripts must never add filler or new claims
just to reach the target. Rendering keeps the highlighted Roboto style and
licensed moving footage for every narrated scene after the cover. All series
share the Origins cover layout with one factual title, sampled from the opening
video. The story displays timed spoken captions only: no scene headlines, series
badges or source labels. The follow card and credits retain the same typography.

Missed posts can be explicitly replayed through the Tech Files/news workflows:
set `date` to the original editorial date, `replay=true`, `source_run_id` to the
failed original run and `publish=true`. Catch-ups are limited to the preceding
two days, use checksum-verified archived reporting, display the original date on
the cover and caption, and retain the original day's duplicate-protected ledger.
Ordinary scheduled runs still require today's sources. For a same-day retry,
`source_run_id` with `replay=false` restores validated script/audio/footage stages
from the selected run before the normal validation and publishing checks.

GitHub Actions targets three daily Instagram Reels at these Eastern times:

- Tech Files: `09:15 ET`, one practical explainer.
- Tech Origins: `13:30 ET`, with reviewed Scandals when available; Reel + Story.
- News: `17:30 ET`, including weekends. YouTube upload is an explicit manual option.

The shared schedule is `editorial/reel_schedule.json`, using America/Toronto.
Publication is allowed from 09:00 until 21:00 ET. An atomic clock on the existing
state branch enforces three hours between reels across all lanes, including
manual retries. Producers always save validated reels to the delivery queue;
the watchdog dispatches publication. A green queued run is not a published post.
The publication clock does not block preparation: recovery can render and validate
the next missing reel during the gap, then save it for delivery. Render deployment
availability is checked only when transferring an eligible export or reconciling
an existing publication intent. Saved queue entries wait without re-rendering
while the shared publication clock is blocked.

Recovery reacts to failed production runs and checks missing slots at `09:50`,
`13:50`, `17:50`, `20:30` and `20:50 ET`, and every reel workflow completion.
Any queued episode is eligible inside the window once its due time and pacing
allow it, independent of lane times. Today's news has priority; Origins and
Tech Files follow oldest-first. Old news expires with a logged tombstone and
cannot be published by a delayed worker. Evergreen episodes never expire.
Active jobs, queue leases and publication spacing still serialize delivery.
The first failure's completion event can immediately
resume its stages; later attempts retain the cooldown to avoid exhausting the
daily budget in a short outage. Production stays
within three runs per slot/day. Retries receive the failed run's checkpoint,
then validate restored stages with current code. Temporary speech/review outages
retain completed work. Origins retains its historical assignment; it is never
silently replaced with a news explainer. Confirmed publications and active runs are skipped;
uncertain publication intents are reconciled before any new upload. The separate
runner-allocation recovery still permits at most two infrastructure reruns.
Each Python production run writes `PUBLISHED`, `QUEUED`, or `SKIPPED` plus its
episode/reason to the job summary; real failures report `FAILED` and remain red.
See [delivery recovery](docs/REEL_DELIVERY_RECOVERY.md) for validation and limits.

The other carousel formats remain available for manual use but are not part of
the automatic cadence. This is the September 2026 growth experiment.

GitHub cron uses `America/Toronto` and can start late or drop an individual event.
The heartbeat is intentionally redundant: each run checks GitHub-backed publish
history and safely catches up a missed slot without reposting a completed slot.

Each slot has its own editorial prompt and visual identity. Published story fingerprints are compared across the previous seven days; duplicate stories are skipped in favor of the next ranked candidate.

Before generating a publish run, the scheduler checks that the configured Instagram Graph token can access the Instagram account. If GitHub logs `Instagram Graph token expired or invalid` with `code=190` / `subcode=463`, refresh `IG_GRAPH_ACCESS_TOKEN` in Render and rerun the slot.

The end-of-day editorial writes and reads `output/editorial_memory.json`. It summarizes the day's published posts, recurring terms, open questions, and the generated editorial result. The post uses that memory as its source instead of fetching a new article.

The manual `schedule_announcement` slot publishes a deterministic carousel with
the current editorial timetable. It is not scheduled automatically.

Scheduled sourcing is restricted to a premium whitelist: Financial Times, The New York Times, The Washington Post, The Economist, Reuters, Bloomberg, The Wall Street Journal, TechCrunch, The Verge, Wired, MIT Technology Review, and The Information. If no relevant recent story exists from these sources, the slot is skipped instead of publishing lower-quality filler.

The post structure, slot map, and current visual rules are documented in
[`docs/EDITORIAL_SYSTEM.md`](docs/EDITORIAL_SYSTEM.md).

The workflow is `.github/workflows/daily-instagram-posts.yml`. Scheduled runs
publish directly after the quality gate passes. Manual `workflow_dispatch` runs
can set `publish=false` for a dry run: they generate the carousel, write the
decision trace, and stop before Instagram publishing without sending Telegram
previews.

Each generated output folder includes `decision_trace.json`, which records the
candidate stories, ranking scores, rejected alternatives, selected source,
copy/model details, slide text, image sources, and scheduled quality-gate result.
The private dashboard exposes this trace under each recent run.

## Editorial Control

Most editorial knobs are editable without code changes under `editorial/`:

- `editorial/slots.json`: scheduled slot labels, source queries, visual style,
  optional cover treatment, prompt id, title word/character limits, and
  market-tape behavior.
- `editorial/formats.json`: visual format labels and palettes.
- `editorial/prompts/*.md`: model-facing editorial directions for each format.
- `editorial/constitution.json`: Cronisphere's versioned editorial constitution,
  including mission, promise, epistemic rules, topic scoring, workflow, and
  learning boundaries.
- `editorial/memory/*.json`: lightweight semantic/procedural memory and future
  learning proposals. This intentionally avoids PostgreSQL/pgvector for now.

The app loads these files at runtime and falls back to the Python defaults if a
file is missing or invalid.

`tools/editorial_os.py` turns those files into a structured event dossier,
weighted topic score, recurring question grid, and model-facing constraints.
The dossier is passed into copy generation and recorded in `decision_trace.json`
for each run. Scheduled publishing remains automatic after the quality gate; the
old human approval-dashboard idea is not part of this MVP.

Run history, including the selected image source IDs and hashes, is written to
`data/post_history.json`. On Render, set
`GITHUB_CONTENT_LOG_TOKEN` to a fine-scoped GitHub token with contents write
access if you want the service to update that JSON file on GitHub after each
approved dry run or published post. The image files themselves are not stored.
Image reuse is blocked for 14 days; similar stories are blocked for 2 days by
default. Configure the windows with `CRONISPHERE_IMAGE_REUSE_LOOKBACK_DAYS` and
`CRONISPHERE_STORY_REUSE_LOOKBACK_DAYS`.

Scheduled generation retries recoverable OpenRouter/generation failures and
quality-gate failures such as short slide bodies or weak slide titles. Configure
attempts with `SCHEDULED_GENERATE_MAX_ATTEMPTS` (default `2`).

The manual workflow `.github/workflows/editorial-highlight.yml` publishes five
onboarding Stories explaining Cronisphere's editorial promise, daily formats,
method, participation model, and financial-information disclaimer. Instagram
does not expose Highlight management through the publishing API, so after the
Stories appear, add them to a Highlight named `START HERE` from the mobile app.

Required GitHub repository secrets:

```env
CRONISPHERE_PUBLIC_URL=https://your-render-service.onrender.com
SCHEDULED_POST_SECRET=the-same-value-configured-on-render
```

Required Render environment variable:

```env
SCHEDULED_POST_SECRET=...
```

Scheduled Instagram runs do not use Telegram by default. Set
`SCHEDULED_POST_NOTIFY_TELEGRAM=true` only if you explicitly want lightweight
scheduled error notifications in Telegram; carousel previews are not sent.

The scheduled endpoint runs on Render, not inside GitHub Actions, so Instagram Graph API can fetch the generated carousel images from the same `/media/...` URLs already used by manual publishing.

## Daily YouTube Short

Cronisphere turns the Instagram posts already published on the same Eastern
calendar day into one calm, vertical YouTube briefing of about 60 seconds:

```text
Published Instagram run manifests
  -> daily story collector
  -> deterministic Italian video script
  -> branded 1080x1920 frames
  -> free Italian narration
  -> FFmpeg H.264/AAC Short
  -> YouTube Data API upload
```

GitHub Actions triggers Render every day using
`.github/workflows/daily-youtube-summary.yml` at 19:15 Eastern, after the two carousel slots.
The video condenses the completed posts into Markets, AI, and the big picture,
rather than mechanically replaying each carousel. It has no dated intro or
outro and uses normal-speed narration. If GitHub starts after midnight, it does
not fall back to yesterday's posts; it safely skips until the current ET day has
published content. Rerunning the workflow is safe: once a YouTube video ID has
been stored for a date, another upload is skipped.

Render's free filesystem can be recycled during deploys. The collector therefore
uses local run manifests when available and falls back to Instagram Graph API
media for the requested date, downloading carousel covers into a temporary
daily recovery directory before rendering.

The Render preset uses 24 fps, one FFmpeg thread, and ultrafast H.264 encoding
to stay within the free instance's memory and CPU limits. GitHub polling retries
temporary Render 502/503 responses.

The protected endpoints are:

- `POST /api/youtube-daily`: start rendering, optional upload, and optional Instagram Reel/Story publishing with `publish_instagram=true`.
- `GET /api/youtube-status`: inspect the running job and final result.

Render needs FFmpeg, which is installed by `Dockerfile.render`. Narration uses
the free `edge-tts` client on Render and macOS `say` for local previews. If
narration is unavailable, rendering continues with a silent audio track.
The default `YOUTUBE_VOICE_STYLE=italian_market_radio` uses a more conversational
Italian script, `it-IT-IsabellaNeural`, slower pacing, and a light FFmpeg vocal
polish. Use `YOUTUBE_TTS_VOICE`, `YOUTUBE_TTS_RATE`, and `YOUTUBE_TTS_PITCH` to
tune it. Set `YOUTUBE_USE_MACOS_SAY=0` locally to preview the same Edge voice
used on Render.

### YouTube OAuth Setup

1. Create or select a Google Cloud project.
2. Enable **YouTube Data API v3**.
3. Configure the OAuth consent screen.
4. Create an OAuth client with application type **Desktop app**.
5. Set the client values locally:

```env
YOUTUBE_CLIENT_ID=...
YOUTUBE_CLIENT_SECRET=...
```

6. Install the local requirements and run:

```bash
python3 -m tools.youtube_oauth
```

7. Authorize the Cronisphere YouTube channel and copy the printed refresh token.
8. Add these variables to Render:

```env
YOUTUBE_CLIENT_ID=...
YOUTUBE_CLIENT_SECRET=...
YOUTUBE_REFRESH_TOKEN=...
YOUTUBE_PRIVACY_STATUS=private
```

Uploads default to `private`. API projects created after July 28, 2020 may be
restricted to private uploads until Google completes its compliance audit.
After a private test succeeds, change `YOUTUBE_PRIVACY_STATUS` to `public`.

To render locally without uploading:

```bash
python3 -m tools.youtube_daily --date 2026-06-23 --no-upload
```

## Meta Token Setup

In Meta Graph API Explorer:

1. Select the `cronispherenews` Meta app.
2. Select `Token utente`, not `Token dell'app`.
3. Generate a token with these permissions:

```text
pages_show_list
pages_read_engagement
instagram_basic
instagram_content_publish
business_management
```

4. Run:

```text
me/accounts?fields=id,name,access_token,instagram_business_account{id,username}```

5. Copy `instagram_business_account.id` into `IG_GRAPH_USER_ID`.

The token is short-lived unless you exchange it for a long-lived token. Rotate any token that was pasted into chat or logs.

## Telegram Flow

From Telegram:

1. Send `/start`.
2. Send a topic, for example `hantavirus`.
3. Reply `ok`.
4. Wait for the 3 preview images and caption.
5. Reply `Y` to publish or `N` to cancel.
6. Use `/stop` to interrupt a running job.

On Render, the bot always uses OpenRouter Cloud mode. It does not ask for local/cloud engine selection because local Ollama is not available on Render.

## Render Free Wake Strategy

Render Free services sleep after inactivity. Two workable options:

1. Smoother: add a free UptimeRobot monitor that pings:

```text
https://cronisphere-news-bot.onrender.com/health
```

every 5 minutes.

2. Manual: open the `/health` URL from your phone, wait until it loads, then send `/start` to Telegram.

The webhook is configured with `drop_pending_updates=false`, so wake-up messages should not be intentionally discarded.

## Local Testing

Activate the virtual environment and use an existing output folder:

```bash
source venv/bin/activate
python3 tools/test_graph_publish_local.py output/2026-05-04_23-07 --tunnel ngrok
```

Publish for real:

```bash
python3 tools/test_graph_publish_local.py output/2026-05-04_23-07 --tunnel ngrok --publish
```

This starts the local Flask app, opens an ngrok tunnel, verifies the public media URL, and then calls Instagram Graph API when `--publish` is present.

## Troubleshooting

`Invalid OAuth access token - Cannot parse access token`

The token is malformed. Use a plain user access token only. No quotes, no `Bearer`, no JSON.

`data: []` from `/me/accounts`

The user token has no accessible Facebook Pages. Confirm the Facebook user has Page access and regenerate the token with `pages_show_list` and `business_management`.

`Unsupported post request ... does not support this operation`

`IG_GRAPH_USER_ID` is probably a Facebook Page ID. Use `instagram_business_account.id`.

`Instagram Graph token expired or invalid (code=190, subcode=463)`

The Meta token was expired or invalidated. Generate a fresh Instagram Graph token, update `IG_GRAPH_ACCESS_TOKEN` in Render, redeploy, and rerun the missed slot.

`Missing Render env vars`

Render started, but one or more required variables are absent. Add them in Render Environment and redeploy.

Image backgrounds are plain/dark

Check `PEXELS_API_KEY` and `IMAGE_PROVIDERS=pexels`. Pixabay is optional as a fallback.

## Instagram Insights Scorecard

Analytics scheduling is disabled at the owner's request (4 October 2026).
The manual-only `.github/workflows/instagram-insights.yml` job calls the protected
`POST /api/instagram-insights` endpoint on Render. The collector reads published
Instagram media IDs from `data/post_history.json`, takes one snapshot after 24
hours and one after 7 days, and writes `data/instagram_insights.json` through the
existing `GITHUB_CONTENT_LOG_TOKEN` persistence path. Render's ephemeral disk is
not used as the history of record.

Likes, comments, and the daily follower count work with the current
`instagram_basic` token. The collector also attempts reach, views, saves, shares,
total interactions, follows, and profile activity. Unsupported metrics are
recorded as unavailable rather than failing the publishing pipeline. Add
`instagram_manage_insights` to the Meta user token to enable those metrics.

Local scorecards are generated at:

```text
output/analytics/instagram_scorecard.json
output/analytics/instagram_scorecard.csv
```

Protected endpoints:

- `POST /api/instagram-insights`: start collection.
- `GET /api/instagram-insights-status`: inspect the job status.

Run the collector locally with `python3 -m tools.instagram_insights`. Stories are
excluded because their short insights lifetime needs a tighter schedule.
