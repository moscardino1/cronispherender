# Tech Origins: daily tech-history Reel

Cronisphere's **flagship Instagram Reel**, scheduled for **15:30 America/New_York**
(daylight-saving aware). The existing 19:15 news recap is unchanged. The workflow
starts rendering at 15:30; publication follows rendering/Meta processing. GitHub
Actions does not guarantee exact-to-the-minute starts.

The reviewed queue runs **28 September–17 October 2026**, one different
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
finished, hash-checked video/cover/caption to Render. Render validates and publishes
without running the expensive compositor. This removes long renders from the
restart-prone free web process. Catch-up checks at 16:12, 17:12 and 18:12 Eastern
skip an already-published date before rendering. They reduce missed-slot risk but
cannot make GitHub's delayed/dropped schedules an exact-time guarantee.

## Editorial contract

- One story, four connected scenes, direct spoken hook, a complete ending.
- The Instagram caption tells the complete narrated story in four readable
  paragraphs, followed by the episode question. It must make sense without audio.
- Narration keeps its natural punctuation and gets short clause, sentence and
  scene pauses only where the speech provider has not already left enough room.
  Subtitles retain that punctuation and break at clauses or speech pauses.
- Each new Reel is also published as a full video Story. Reel and Story outcomes
  are recorded separately; a Story failure must never republish the Reel.
- Continuous English narration: free Edge speech, Andrew, normal rate/pitch.
  No writing-model calls, paid services, audio acceleration or sentence truncation.
- Measured 45–60 seconds of narration, audible audio, 1080×1920,
  speech-boundary captions. No 30-second cap. Four seconds of source credits and
  a two-second series ending follow the story: final exports are 51–66 seconds.
  Neither card replaces speech or accelerates it to meet a duration target.
- Real licensed photos/video; post typography and white headline strips. No
  generated historical reconstructions or downloaded broadcaster clips.
- Full-height photographic layout with an uncropped subject over a blurred
  extension, a translucent lower scrim, and captions closer to the subject.
  Covers use the same composition and identify the series. The old black lower
  panel is removed from Origins, Scandals and After the Close.
- Covers use a separately reviewed `cover_title`: name the invention or subject,
  never a curiosity question alone. Use 2–7 words, at most 48 characters, two
  large white lines on solid black highlights. `cover_subtitle` is the optional
  curiosity hook below it: one line, smaller type, never clipped. A title without
  a subtitle is valid; a subtitle without a title blocks generation.
  Example: "The Origin of the Mouse" / "How far ahead was this?" The episode
  still describes the mouse's 1968 public debut, not an invention date claim.
  TECH ORIGINS and TECH SCANDALS identify their respective series. Text stays
  inside the central portrait/square grid crops. The exact uploaded cover stays
  visible for the first **three seconds**, with narration starting immediately
  underneath it. This replaces the opening picture, not the audio: no silent
  pre-roll or extra three seconds. Speech-timed scene captions follow the cover.
  Subject-relevant footage remains preferred; a real-photo fallback is allowed,
  so moving historical footage is not guaranteed for every episode.
- Scene-specific artifact searches take priority. For each subject, try a licensed
  video then a photograph before broadening to the next reviewed subject. A real
  photo of the device is preferred over loosely related moving footage.
- `visual_queries` can be set per scene. Otherwise the episode's reviewed subjects
  rotate in priority. All video IDs are distinct within an episode. Fresh photos
  are preferred, but when all searches fail, reuse the already-selected episode
  cover photo with its verified attribution. Log that fallback internally; never
  show a blank "Editorial text frame" or provider/debug labels. A failed search
  for footage alone does not block publication. If even the cover has no relevant
  licensed photograph, stop for review instead of publishing an empty frame.
- Source and media credits appear on a four-second, pauseable card after the
  complete narration, not in the Instagram caption. Required creator, work, source,
  licence and modification credits are retained. Optional stock credits are
  grouped by provider, with full asset records kept locally. Text sources do **not**
  grant visual reuse rights. The end card carries the illustration disclaimer;
  generic visuals must not be described as footage of the historical event.
  The Engelbart demo source, for
  example, explicitly does not grant redistribution rights to its video.
- Credits and outro share the cover's raw topic photograph, post font, and white
  text on black highlights. The credits retain at least 32px type and a pause-to-read
  note. The photograph never replaces any required attribution.
- The final two seconds are a silent, consistent photographic series card:
  TECH ORIGINS / "The inventions that changed everything." /
  "Follow @cronispherenews". Scandals uses its own series name and evidence-led
  tagline. No daily-frequency promise is embedded in the Origins card because
  Saturdays carry Scandals. The ending does not obscure any required credits.
- The receiver checks the current cover contract, hash-bound three-second spoken
  opening, matching photographic card style, and series ending. Old artifacts
  with question-only covers, plain cards or no follow card must be
  regenerated. Already-published Reels are not edited or automatically reposted.
- Automated subject matching checks metadata, not image truth. Inspect previews;
  do not claim the system has performed a human visual review.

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
`source_end_card.png` and the final MP4. A video-hash-bound end-card report is
required before the receiver accepts an artifact with a bibliography-free caption.

## Scheduling and durable duplicate protection

Workflow: `.github/workflows/daily-tech-history.yml`. It uses the existing
`CRONISPHERE_PUBLIC_URL` and `SCHEDULED_POST_SECRET` repository secrets. A scoped
`GITHUB_TOKEN` with Contents write is passed only for the duration of the job;
Render must have `GITHUB_CONTENT_LOG_REPO` set to this repository. Manual local
publication can use the existing `GITHUB_CONTENT_LOG_TOKEN` instead.

The runner also needs **owner-approved** `PEXELS_API_KEY` and optionally
`PIXABAY_API_KEY` in encrypted Actions secrets. Do not copy credentials to a new
store without approval. Instagram credentials stay only on Render. Finished
files are retained as a private Actions artifact for seven days for review and
recovery; the legacy preview endpoint remains available for local diagnostics.

Authenticated `/api/tech-history-capabilities` reports upload support. POST
`/api/tech-history-artifact?date=YYYY-MM-DD&publish=true` accepts five fixed fields:
`video`, `cover`, `script`, `quality`, `caption`. Each has a size limit; supplied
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

The job warns when three or fewer future episodes remain. When the 20-story queue
ends it fails visibly in Actions and publishes nothing. It does not recycle the
season or ask a free model to invent more history. Add the next reviewed batch
before **18 October 2026** for uninterrupted daily publication.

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
