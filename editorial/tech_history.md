# Tech Origins: daily tech-history Reel

Cronisphere's **flagship Instagram Reel**, scheduled for **15:30 America/New_York**
(daylight-saving aware). The existing 19:15 news recap is unchanged. The workflow
starts rendering at 15:30; publication follows rendering/Meta processing. GitHub
Actions does not guarantee exact-to-the-minute starts.

The reviewed queue runs **28 September–24 October 2026**, one different
episode per day. Sources, original narration, editorial caveats and visual subjects
are in `tech_history.json`. This is evergreen history, **not “on this day”** and
never an input to the current-day news recap.

Starting **10 October**, Saturday's existing slot carries **Tech Scandals**:
Theranos on 10 October and Volkswagen on 17 October. Origins continues on the
other days. The Saturday episode replaces that day's Origins slot; the displaced
Origins episode moves to the next available day. No episode is dropped or repeated,
and dates before 10 October stay unchanged. Append reviewed weekly episodes under
`weekly_series`; after that queue ends, available Origins fill the slot. Never
automatically invent a scandal or treat an unproven allegation as a finding.

Runtime update: the GitHub runner now renders the video, then uploads only the
finished, hash-checked video/cover/cards/caption to Render. Render validates and publishes
without running the expensive compositor. This removes long renders from the
restart-prone free web process. Before rendering, the runner waits for the server
to expose the same reviewed catalog digest, including the scene footage plans.
A catch-up check at 20:15 Eastern
skips an already-published date before rendering. It reduces missed-slot risk but
cannot make GitHub's delayed/dropped schedules an exact-time guarantee.
For a manually reviewed preview, `reuse_run_id` downloads that run's artifact,
revalidates its hashes, date, script, footage provenance and decoded cards, then
uploads the exact video without repeating media selection or rendering.

## Editorial contract

- One story, three connected scenes, 45–65 spoken words. Open with the object
  and its surprising fact, explain the mechanism in plain language, then resolve
  the opening. Keep the discussion question in the caption.
- Narration is **30 seconds maximum**. The separate two-second follow card and
  four-second credits card can take the finished export beyond 30 seconds.
  Measure speech at normal rate.
  Rewrite an overlong script. Never accelerate or truncate speech.
- Every narrated scene is **real licensed video**. Never fill scenes with still
  photos after the opening cover, loop a short clip, or show neutral frames.
  Each scene needs its own reviewed queries and a purpose. Retry alternative
  queries for the same subject across Commons, Pexels and Pixabay. If all fail,
  stop for visual-plan revision; do not broaden to generic offices or buildings.
  For emoji, the opening must visibly show emoji, with emoji/emoticon metadata.
- Archive/stock footage illustrates the narrated subject; it does not establish
  that the pictured object is the actual historical artifact. Metadata checks
  do not replace inspecting the rendered preview. No generated reconstructions.
- Hold the subject cover for the first **three seconds**, with speech starting
  immediately underneath it. The uploaded cover is a frame
  from the opening video, packaged with the separately reviewed subject title
  and optional curiosity subtitle. Continue with moving footage after the hold.
- Keep post typography, full-height footage, an uncropped subject over a blurred
  extension, and speech-boundary captions. Preserve natural punctuation and pauses.
- Continuous English narration uses free Edge speech, Andrew, normal rate/pitch.
  Keep IDs, dates, historical sources and caveats stable when tightening copy.
- The caption contains the complete story in three paragraphs and the discussion
  question. It stands alone without audio; retain the duplicate-protection marker.
- After narration, show a separate two-second follow card, then four seconds of credits:
  **TECH ORIGINS / new story every day. / follow @cronispherenews**.
  Scandals retains its own series identity and tagline. Use the same Roboto font
  and highlighted headline strips as the covers and other posts. Required media attribution
  and the historical source remain readable on the credits card, at least 32px. Keep
  complete asset metadata locally and credits in YouTube descriptions. An overfull
  card stops for revision rather than losing attribution.
- Decode the opening hold, the follow card and the actual last frame of the finished MP4.
  Compare them with their rendered cards. Save `opening_rendered_frame.png`,
  `follow_rendered_frame.png`, `final_rendered_frame.png` and hash-bound verification reports.
  Upload the original follow and credits PNGs with the video. The receiver compares
  decoded frames to those hash-checked cards with a small compression tolerance;
  pixel hashes from different FFmpeg versions need not be identical.
  The receiver checks runtime, audible sound, scene footage provenance, series
  copy, cover hold and the final decoded credits frame. Old combined-card artifacts must be
  regenerated. Already-published Reels are never automatically reposted.
- Each new Reel is also published as a full video Story. Record Reel and Story
  results separately; a Story failure must never republish the Reel.

## Preview and validation

```sh
python -m tools.tech_history --date 2026-09-28 --output /tmp/history-preview
python -m tools.tech_history --check-audio --output /tmp/history-audio-review
python -m pytest tools/test_tech_history.py tools/test_reel_visuals.py tools/test_video_briefing.py
```

The first two commands use free speech/licensed-media APIs; neither publishes.
The audio check measures **every** script and checks that speech metadata covers
all the text. Render checks again on the day, since provider timing can change.
Inspect the MP4, caption, cover and `video_quality.json`. Source availability can
change: a missing relevant licensed visual blocks the Reel, never substitutes
unrelated art. End-card text must fit at a minimum 32px font, without ellipses or
discarded credits; an overfull card fails closed for editorial revision. Inspect
`series_end_card.png`, `final_rendered_frame.png` and the final MP4. A video-hash-bound end-card report is
required before the receiver accepts an artifact with a bibliography-free caption.

## Scheduling and durable duplicate protection

Workflow: `.github/workflows/daily-tech-history.yml`. It uses the existing
`CRONISPHERE_PUBLIC_URL` and `SCHEDULED_POST_SECRET` repository secrets. A scoped
`GITHUB_TOKEN` with Contents write is passed only for the duration of the job;
Render must have `GITHUB_CONTENT_LOG_REPO` set to this repository. Manual local
publication can use the existing `GITHUB_CONTENT_LOG_TOKEN` instead.

The runner also needs **owner-approved** `PEXELS_API_KEY` and optionally
`PIXABAY_API_KEY` in encrypted Actions secrets. Do not copy credentials to a new
store without approval. Scheduled Instagram credentials stay on Render. Finished
files are retained as a private Actions artifact for two days for review and
recovery; the legacy preview endpoint remains available for local diagnostics.

Authenticated `/api/tech-history-capabilities` reports upload support. POST
`/api/tech-history-artifact?date=YYYY-MM-DD&publish=true` accepts seven fixed fields
under upload protocol 3: `video`, `cover`, `follow_card`, `credits_card`, `script`,
`quality`, `caption`. Each has a size limit; supplied
filenames are ignored. It verifies the catalog script/date and all media digests,
then independently checks duration, dimensions and audible sound. Publication
still requires the durable intent. A lost response is never a reason to blindly
publish twice.

Endpoints: authenticated POST `/api/tech-history`, GET `/api/tech-history-status`.
POST defaults to **preview**, and the scheduled workflow explicitly requests
publication. Future/past dates can be previewed, but only today's Eastern date can
be published. History shares the news renderer's application lock and the existing
workflow concurrency group. Status polling matches a unique job ID, not stale
success from an earlier run.

Before calling Instagram, a publication intent is atomically created in
`tech-history/YYYY-MM-DD.json` on **`cronisphere-history-state`**, a separate branch
created on first publication. This avoids publishing-state writes redeploying
`main`, and survives Render's ephemeral disk. Never configure that branch as the
deployed branch. Do not merge it back into `main`.

A lost response or interrupted publish leaves an uncertain intent. A retry searches
Instagram for the exact episode/date marker. If found, it records the media ID;
if not found, it **blocks**, rather than risk publishing twice. Check the account
and original run before manually clearing an intent; absence from the first API
response is not proof that a publish failed. Missing credentials, GitHub permission
errors and competing intent writes also block publication.

## Keep the queue useful

**Append** new source-reviewed episodes; do not reorder existing IDs or move the
launch date. Weekly insertions shift only future Origins dates as described above.
Check the historical source yourself, write a complete spoken script,
choose concrete visual subjects, run the full audio check and inspect a video.
Do not turn a famous anecdote into an unsupported “first ever” claim. Dates in the
source are historical dates; the queue date is the publication date.

The job warns when three or fewer future episodes remain. When the 27-story queue
ends it fails visibly in Actions and publishes nothing. It does not recycle the
season or ask a free model to invent more history. Add the next reviewed batch
before **25 October 2026** for uninterrupted daily publication.

## Direction after the first week

Keep one flagship Reel per day and its automatic Story repost. The owner
prioritises stories people want to send to someone. The next four episodes use
familiar objects with a concrete surprise: the save icon's physical origin,
the Walkman's removed recording feature, the iPod's spinning storage, and
Kindle's built-in bookshop. Each new entry records its `share_reason` for editors.

Start with the surprising fact, explain how it happened, and deliver the payoff
before the closing question. The full caption must stand alone. Avoid generic
requests to like, tag or share; give the viewer a specific fact worth retelling.
Do not turn manufacturer marketing claims into unsupported "first ever" claims.
Keep existing episode IDs stable. Use `prompts/reel_voice.md` for manual script
review: ordinary spoken language, varied rhythm and a concrete ending instead of
a repeated moral about innovation. The news writer reads the same voice guide.

The October 4 rollout uses local validation only: existing licensed files and
recorded speech exercise the new full renderer. New/edited scripts pass text,
source and scheduling checks, but have not received a fresh Edge speech preview.
Their normal production duration and audibility gates still apply. Do not label
those unrecorded scripts as audio-approved.

The reported 111, 81 and 407 figures are views, not shares. The supplied RAMAC
screenshot shows 407 views, two shares and one repost. This is encouraging early
feedback, not proof of a fixed distribution rule. Automated analytics is off;
use the owner's voluntary feedback to guide editorial choices. Preserve the
daily volume while testing the weekly Scandals substitution.

The October 18–24 extension covers Wi-Fi, USB, Bose headphones, the optical mouse,
compact discs, instant photography and ATMs. Primary institutional/company sources
are linked per episode. Modern stock is explicitly illustrative; fixed scene subjects
prevent searches drifting into unrelated buildings or impossible historical reenactments.

## Direct upload recovery

When Render cannot deploy or serve media, an authorized local recovery can set
`IG_VIDEO_UPLOAD_MODE=resumable` and call `run_tech_history` with `publish=True`,
`prepared_dir` pointing to the validated artifact, and the existing state token.
This uses locally configured Instagram credentials; it does not copy them into
GitHub Actions. Meta accepts the video bytes directly. If a custom cover is
provided, its match to frame zero is checked before upload, and that frame becomes
the thumbnail. The opening three-second cover, quality checks, date guard, durable
intent and separate Story state all still apply. A missing processing status or
ambiguous publication response cannot trigger a second publish attempt.

On October 14, the latest Actions retries stopped at the deployment/catalog
check during Render's reported platform-wide deployment outage. Earlier failures
also exposed malformed visual-review responses, padded review frames and overly
specific footage plans. Native-aspect review, explicit coordinate units, a bounded
malformed-response retry and fixed illustrative subjects address those failures.
The corrected Walkman export passed locally at 29.616 seconds, including decoded
opening/follow/credits frames and final scene review, then published via direct upload.
