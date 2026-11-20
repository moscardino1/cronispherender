# Reel delivery recovery

The objective is confirmed delivery of the three scheduled slots. Passing a unit
test or completing a watchdog run is not evidence that a reel was published.

## November 19–20 delivery audit (Eastern time)

- November 19 Tech Files was scheduled for 09:15 but the scheduled run was created
  at 17:11. It published at 17:24 (run `44626161098`). Origins was ready at 19:55
  but queued until 20:24 because of spacing. The next scheduled recovery arrived
  at 22:45, outside the 21:00 cutoff. News was also prepared after the cutoff.
- November 20 Tech Files was scheduled for 09:15; the run was created at 16:51:12
  and its runner started at 16:51:14. This isolates the long delay to trigger
  creation, not runner startup or Render. No account quota exhaustion was reported.
- Its first attempt (`44823946072`) failed visual planning: every scene used
  typing footage for a screenshot/privacy story. Its next (`44824402965`) failed
  licensed-footage search for Mac app windows, photo folders, and changing icons.
  Neither reached publication. These are content feasibility failures.
- The November 19 Origins first attempt lacked required visual-contract fields;
  its next export passed. News first rejected unsupported numbers, then produced
  a validated export. Those successes were queued, not published.
- Five retained records (November 17 news, November 18 news/Origins, November 19
  news/Origins) had zero queue dispatches at audit time. They were gated until
  20:30 during the day, and blocked after 21:00 when recovery finally ran.
- Render returned HTTP 200 on `/health`; no deploy coincided with these failures.
  This does not establish that every hosting request succeeds, but does rule out
  attributing these pre-upload production errors to a Render deployment.
- The November 19 Origins checkpoint omitted its 30,519,751-byte finished video:
  raw clips were packed first, leaving insufficient room within the 40 MB cap.
  Approved final exports now precede replaceable clips. Repacking the real
  episode retained the identical MP4 in a 37,682,505-byte payload and passed
  full artifact validation after restoration, without new model calls.

## Preparation independent of publication

November 20 audit: five queue records had zero dispatches because older episodes
were restricted to 20:30–21:00 while GitHub's scheduled recovery arrived after
22:30 or before 09:00. Saved episodes can now fill a lane 20 minutes after its
scheduled time if the lane has no current-day publication or uncertain intent.
An active worker, queue lease, publication gap, or existing daily retry cap still
prevents dispatch. A previously delivered queue episode also fills that lane for
daytime recovery. The night slot remains available for additional backlog.

The three-hour publication clock now holds delivery of saved episodes without
blocking preparation of a missing daily reel. The watchdog still starts at most
one production workflow at a time and keeps the existing per-slot attempt cap.
Workers validate the completed export before queuing it; failed QA cannot become
a ready episode. During a publication gap, neither worker needs to contact Render.
Deployment compatibility is checked when delivery is eligible, or before
reconciling an uncertain existing publication intent.

If Origins loses its Render job status, it now checks the durable receipt before
reporting a restart failure. An absent or uncertain receipt still blocks blind
republication. These changes do not guarantee GitHub cron punctuality or bypass
source/footage rejection, provider outages, or free-tier quotas.

## November 17 reliability and cadence

Three new reels remain scheduled: Tech Files 09:15, Origins 13:30, Daily Brief
17:30 America/Toronto. Older queued episodes use the 20:30 recovery window with
a light 20:50 follow-up. An atomic shared publication clock reserves the publish
attempt before Instagram is called and records a three-hour gap after a receipt.
Competing lanes queue instead of racing; uncertain outcomes retain a conservative
reservation and the existing per-episode reconciliation protection. Queue entries
are retained after 21:00. Morning publishing now begins at 09:00.

The November 17 Origins failures came from unsupported details added to a broad
Wikipedia lead, followed by malformed reviewer feedback on the last rewrite.
Writers now focus on a single explicit source example; reviewer instructions
accept a concrete factual example without demanding invented drama or mechanisms.
All quoted reviewer defects are fed back intact. At most two malformed-review
retries are separate from the three script attempts, within the existing provider
budget. A malformed review never approves the script or forces a fourth rewrite.
Wikipedia writing now uses its own source-to-story instructions, instead of also
inheriting the catalog editor's contradictory requirement to preserve three
existing beats. A string-valued footage subject is normalized to a one-item
anchor list without regenerating otherwise valid narration.

The historical slot stays historical. Earlier references below to replacing
Origins with Tech Files describe superseded behavior; new failures preserve
the Origins assignment for recovery.

## November 18 source and review recovery

The morning Tech Files run revisited the already-covered Nvidia CEO comeback;
its next attempt paired two unrelated Palmer Luckey stories using only his name.
The selector now excludes attributed speaker names when comparing headline
developments, including during cheap feed ranking. The CEO-return cooldown also
handles name aliases collapsing to a single company token and reinstatement
paraphrases. Neither repair weakens the two-independent-newsroom requirement.

The November 17 Origins export completed, but its third final-scene review hit
the existing 24-request allowance. Final scene approvals now resume only when
video bytes, scene text, timestamps and review policy all match, and the stored
verdict still passes validation. The two approvals in run 44230419510 were replayed
locally against its actual export without issuing a model request. Changed bytes
or evidence require fresh review; the request allowance remains unchanged.

## Failure handling

| Failure | Recovery |
|---|---|
| Temporary review HTTP 429/5xx or connection interruption | Retry the same request once, respecting a bounded Retry-After and the existing 24-request/150-second review limits. |
| Daily free review quota exhausted | Stop immediately; never route to a paid model or attempt to bypass the daily limit. |
| Origins speech/review service unavailable | Preserve approved editorial work, audio and accepted clips. Do not mark the story unfilmable or start an unrelated replacement. |
| Story/footage rejected or Origins catalog exhausted | The Origins worker owns selection of the separately reviewed alternative. Its checkpoint is retained in the same run. |
| First daily production run fails | Its completion event can dispatch one retry immediately, passing source_run_id. Later attempts retain the cooldown, preserving the last attempt through short outages. |
| Current code fingerprint differs from the failed run | Restore only the selected slot/day's checksummed, size-limited, allowlisted data. Current script, media and publication validation still runs. No archived code executes. |
| Explicit ready preview selected | Validate that export without overwriting it with a partial checkpoint. |
| Job crosses midnight | Name its checkpoint using the actual script/source/work directory date, preserving original-day recovery data. |
| Last watchdog arrives after midnight | Before 06:00 Eastern, also check yesterday's slots. Resume only a listed failed run, within the same attempt cap, using explicitly dated catch-up inputs and original-source validation. |
| A news/explainer scene exhausts footage searches | Make one source-grounded editorial revision to omit the unfilmable detail, with all factual, voice and footage checks retained. Its pending/completed state is checkpointed; provider outages do not trigger this revision. |
| Search returns clips shorter than the scene | Use provider duration metadata to exclude them before consuming candidate/model attempts; still measure downloaded video with ffprobe. |
| Publication intent already exists | Reconcile it using durable state. Never clear it or blindly upload another copy. |

The scheduler no longer chooses a fresh fallback merely because Origins failed
twice. That duplicated the worker's fallback decision and treated provider
outages as editorial rejection. Automatic recovery now returns to the same
worker, which can restore its original or alternative-story checkpoint.

## Scope and cost controls

- Three production workflow runs per slot/day remain the limit. No new periodic
  workflow, provider, credentials or human approval gate was added.
- Every HTTP retry counts toward the existing per-episode review request cap.
- The source_run_id must come from that slot's listed failed workflow run. A
  missing, expired or rejected normal retry checkpoint allows a fresh run; it
  does not approve stale or unverified content.
- Explicit historical news catch-ups retain their stricter original-report and
  date-label validation. Ordinary retries continue to use ordinary date guards.
- Voice cache v2 keys include text, voice/rate/pitch settings and the timing
  contract/pacing implementation. Unrelated speech-client edits no longer
  invalidate recordings. Old v1 metadata refreshes once; changed voice, narration,
  pacing or audio bytes still invalidates the cache.
- The Origins catalog is still finite. This change fixes delivery/recovery;
  it does not introduce automatic historical research or a new content pipeline.
- Search synonyms retain the same physical subject. Currency footage cannot
  stand in for a coin-cell battery. A shared manufacturer alone cannot join
  unrelated news reports, such as a MacBook rumour and an AirTag battery guide.

## Verification

- Replayed the real October 23 Tech Files failure-completion timestamps: the
  periodic check still reports cooldown, while the matching failed-run event
  dispatches the same slot with its source_run_id. Active jobs, stale events,
  delivered slots and the daily attempt limit remain protected.
- Downloaded real failed run 40097506352 through the new restore path. Its script
  passes current replay validation; script, saved audio and two accepted clips
  match the original checkpoint byte for byte. No model or publish request was
  made during this check. Its old audio-cache metadata requires the one-time v2
  refresh described above.
- Used a real local HTTP server for fault injection: a provider HTTP 429 followed
  by HTTP 200 completes successfully with the same payload. Daily quota
  exhaustion stops after the first request. Both cases preserve zero-price
  routing and the request cap.
- Verified that transient speech/review exceptions retain Origins work and do
  not enter the replacement-story path. Actual story rejection still can.

These checks establish the corrected recovery behavior. Sustained reliability
must be evaluated from subsequent scheduled publication receipts; free-provider
or GitHub outages can still prevent delivery.

## October 24 follow-up

Tech Files and Origins have durable publication receipts. News runs 40149238908
and 40149636119 failed on footage: the 12.542-second stylus scene spent attempts
on shorter clips; the later battery scene searched only “coin cell battery” and
returned currency. The second run did restore its approved script, audio and
accepted opening clip. The last watchdog (40162176643) arrived at 00:31 Eastern
on October 25 and only checked the new day, leaving the last recovery attempt
unused. Regression checks replay these timestamps and candidate durations.

The fixed retry 40203738735 published the dated catch-up on October 25 at 10:54
Eastern (Instagram media 18113144657272636). Instagram independently confirms
the post. The export is 41.405 seconds, with the three-second narrated cover,
follow card and final credits verified. Post-publication visual inspection found
that Pexels 19428465 is a currency quarter despite a positive free-vision verdict.
Battery scenes now reject coin-only metadata before cached approvals or model
review, and artifact validation enforces the same rule before uploading even an
older ready export. The frame instructions also explicitly distinguish mint dates and
currency portraits from battery markings. The published catch-up still contains
that incorrect shot; its publication record is retained to prevent duplicates.
