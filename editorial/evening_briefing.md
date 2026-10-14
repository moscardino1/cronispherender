# After the Close

Replaces the Instagram-post recap with original reporting-based narration. Tech
Origins keeps its curated flagship at 15:30 Eastern, with a weekly Saturday
Scandals substitution from 10 October. After the Close stays at 19:15 on weekdays.

## Sources and writing

`evening_briefing.json` configures public Reuters/AP syndication feeds, with an
original Kiplinger closing report as backup when a wire is missing. Fetch full
article bodies, verify newsroom/byline, require the exact Eastern session date
and a post-16:00 timestamp plus closing-report language. Two reprints of Reuters
are not independent sources. RSS timestamps alone do not establish that every
fact in an article happened that day: the writing/review prompt checks context,
intraday vs final figures, and proposed vs completed events. Reporting remains
attributed; model review is not independent fact verification.

Descriptive headlines naming Wall Street/US stocks can qualify; the full body
still has to confirm a completed session. An Asian overnight report cannot fill
the US-close slot just because it was published on the same Eastern date.

Write one central tech/business story with a concrete hook, context, mechanism
and payoff. A second development belongs only if it explains that same story.
Use a market story when the reports lack a material technology angle; never
invent a connection. `prompts/reel_voice.md` supplies the shared conversational
voice, varied sentence lengths and concrete endings. Four scenes share one
continuous 60–80 word narration.
Titles are written short (2–6 words, at most 48 characters); no character cutting.
Evidence quotes stay internal. Unsupported numbers, copied passages, incomplete
sentences, missing evidence, or failed model review block rendering. Only free
OpenRouter models and a separately configured Groq Free-plan account are authorized.
One measured speech rewrite is allowed; final
audio must last 20–35 seconds at normal speed, without trimming/acceleration.

Choose a capable free model from the provider's ranked live catalog. Once written,
code partitions narration at sentence boundaries; packaging only supplies titles,
visuals and evidence IDs. Code copies the exact source excerpts, so an invented
or shortened model quotation cannot block an otherwise valid briefing. A reviewer
can request up to two targeted narration repairs instead of repeatedly repackaging faulty speech.
Punctuation and short syntax-based pauses remain aligned with the subtitles. The
Instagram caption contains the complete explanation in readable paragraphs.

Real, licensed visuals illustrate each scene. Every narrated shot requires subject-matched video; no photo fallback. Full-height backgrounds preserve the uncropped subject, with
captions near the image and no separate black lower panel. Archive/stock is not today's event
footage. Hold the cover for three seconds while narration begins immediately. The durable publication ledger stores asset
metadata; exclude the last eight sessions' assets on fresh CI runners. Keep
a two-second follow card before editorial/media attribution on the final four-second frame. Speech-word metadata
drives subtitles; the original full narration replaces scene-sliced audio at mux.

## Execution and safety

`.github/workflows/daily-youtube-summary.yml` starts at 19:15 America/New_York on
weekdays, with 20:15 and 21:15 catch-ups. This is a render-start time, not guaranteed
delivery. Holidays without dated closing reports fail visibly; never use an old
session to fill the slot. There is no weekend stock-market recap.

Writing/rendering run on GitHub Actions. OpenRouter/Groq/Pexels/Pixabay keys are
encrypted repository secrets. Instagram and YouTube credentials stay on Render.
Only five fixed artifact fields are uploaded; Render independently rechecks
content, hashes, dates, cover, source card, audio, resolution and duration.

Publication intent is written before Instagram is called, in `evening-briefing/`
on the existing non-deployed history-state branch. An uncertain result requires
reconciliation by caption marker, never a blind re-publication. YouTube upload is manual-only; scheduled runs focus on Instagram.

Manual runs default to **preview only**. `reuse_run_id` publishes the exact files
from a reviewed preview run rather than generating a different video. The one-off
`pilot=true` exception is restricted to the owner-approved September 29 session;
the date and PILOT label appear on both the video/cover and Instagram caption.
Scheduled runs cannot enable this exception and always use the current ET day.

Local unpublished preview:

```sh
python -m tools.preview_evening_briefing --date 2026-09-29 \
  --output /private/tmp/cronisphere-evening-pilot-20260929 --pilot
```

No automatic switch to paid models, headline-only news, carousel narration,
synthetic event footage, or old reports is permitted to rescue a failed job.

## Independent free provider fallback

Create a Groq **Free-plan** account at <https://console.groq.com/keys> and store
its key as the repository Actions secret `GROQ_API_KEY`. Keep billing disabled.
For local previews, set the same variable in the local environment. No extra
SDK is required. The default fallback is `openai/gpt-oss-120b`; the second is
`qwen/qwen3.8-27b`, both listed in Groq's Free-plan limits. An optional
`GROQ_JSON_MODEL` must select one of these supported models.

On an OpenRouter daily quota error, the process remembers the reset time and
uses Groq for subsequent JSON calls without repeatedly probing OpenRouter.
Missing credentials, all-model failures, or unusable JSON also trigger Groq.
Groq has its own limits: honor short `retry-after` values once, bound attempts,
and fail visibly if both services are unavailable. All source, evidence,
originality, factual review, speech duration and publication checks still run.

Rate limits: <https://console.groq.com/docs/rate-limits>.
Free-plan billing: <https://console.groq.com/docs/billing-faqs>.

The evening workflow prefers the configured Groq Free writer, preserving the
OpenRouter daily allowance for video vision checks and Tech Origins. Free
OpenRouter text models remain the bounded fallback, with a zero-price provider
ceiling. Narration generation receives verbatim excerpts about a topic covered
by two independent newsrooms when available; fact review still sees full reports.
Unsupported numerical values are rejected before immutable scene packaging.
