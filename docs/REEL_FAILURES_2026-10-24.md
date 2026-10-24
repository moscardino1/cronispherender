# Reel delivery audit — October 22–24, 2026

Times use America/Toronto. Checked October 24 at approximately 09:00.
GitHub run history, durable publication receipts and Instagram's media API agree:

| Editorial day | Tech Files | Origins slot | News |
|---|---|---|---|
| October 22 | Missing | Missing | [Published at 21:40](https://www.instagram.com/reel/De0ZdHHDrJk/) |
| October 23 | Missing | Missing | Missing |

Five of six daily slots were missed across these two completed days. There were
14 failed production/recovery runs, seven per editorial day. Green recovery jobs
and after-midnight schedule skips did not represent additional publications.
October 24's first slot is not due until 11:30.

## Causes established from logs and saved checkpoints

- [October 23 Tech Files](https://github.com/moscardino1/cronispherender/actions/runs/40010851361)
  and both retries stopped in speech synthesis: `WSServerHandshakeError`, HTTP 200
  instead of a WebSocket upgrade. GitHub installed `edge-tts 7.3.1`, whose v2
  authentication was incompatible with our old 7.2.8 host override. Local tests
  had used 7.2.8, hiding that dependency mismatch. The upstream fix is
  [Sec-MS-GEC v2 support](https://github.com/rany2/edge-tts/pull/492), released in
  7.3.0; the supported library endpoint must remain paired with its v2 token.
  The code also retried only HTTP 429. These errors occurred before Instagram.
- [October 23 Origins](https://github.com/moscardino1/cronispherender/actions/runs/40015244244)
  unnecessarily expanded the complete 62-word instant-camera catalog story.
  Generated wording added the unsupported qualifier `first` and exhausted the
  editorial revision budget. The original source-reviewed catalog script can
  pass through the same independent editorial review without forced expansion.
  A subsequent catalog review requested the explicit object name `instant camera`
  in the opening. The catalog wording now supplies it while preserving Land's
  attribution and the original historical facts from the Harvard archive.
- [The Origins fallback](https://github.com/moscardino1/cronispherender/actions/runs/40034051557)
  and [its retry](https://github.com/moscardino1/cronispherender/actions/runs/40037556133)
  kept the same `cyan car marker light` search. The story described a proposed
  autonomous-driving light; returned stock was unrelated traffic, too short, or
  did not show the required signal. Rejected footage was correctly kept out.
- [October 23 news](https://github.com/moscardino1/cronispherender/actions/runs/40050246618)
  replaced one copied source passage with a different copied passage on its sole
  rewrite. Neither draft reached rendering. Other October 22 failures involved
  long openings, excess figures and evidence/packaging checks.
- Recovery is bounded to three attempts per slot per day. The watchdog correctly
  reported `attempt_budget_reached` for the tech slots, but its green status did
  not mean those slots were delivered. Delayed after-midnight schedules also
  skipped before the next day's due window.

## Corrections

- The existing three speech attempts now also cover temporary connection errors,
  HTTP-200 handshake failures, selected service errors and timeouts. Every retry
  clears partial audio and timestamps; persistent failures still block export.
- Runner, Render and general requirements pin `edge-tts==7.3.1`; the obsolete
  endpoint mutation is removed. Regression checks preserve the library's
  endpoint/authentication pair, including its original host with a v2 token.
- Daily grounded writing has one final bounded free-model attempt, with targeted
  sentence repair and a different automatically selected free model when available.
  Copying, evidence, factual review, word budgets and runtime checks stay in place.
- Vehicle-light searches try three real lighting-hardware alternatives. Generic
  traffic is not a valid substitute, and footage must not imply that a proposed
  cyan autonomous-driving signal is already deployed.
- Complete catalog Origins stories receive editorial review before any expansion.
  The preferred length no longer forces a rewrite of a sufficient short story.
- Dated checkpoint steps retain the requested original editorial date instead of
  accidentally labeling replay checkpoints with the current runner date.

Validation: 315 relevant tests passed across writing, speech, visual review,
rendering, dated recovery and both free model clients. Changed Python files
compile and workflow/catalog files parse. Regression
cases reproduce the HTTP-200 speech failure, partial audio/timestamp reset,
bounded retries, repeated copied passages and the short instant-camera story.
No paid provider or additional scheduled workflow was introduced. Live recovery
results must be confirmed separately; a code push alone does not establish delivery.

Explicit dated replay now restores the selected verified checkpoint before writing.
An already approved, date-neutral script with exactly the archived sources can
retain its narration and evidence. Relative-current wording, failed reviews,
changed source sets, dates and versions still force rejection/regeneration.
Dated cover/caption and actual media quality are rendered and checked again.
The preserved October 23 Tech Files script passed this resume check unchanged
(79 words), avoiding another full rewrite of already approved reporting.

## Confirmed live recoveries

- October 23 news: [published October 24 at 09:14:30](https://www.instagram.com/reel/De4NtIMAY-U/),
  Reel `18149608807560571`, workflow `40096834173`. Measured export 50.251 seconds;
  dated cover, captions-only body, follow card and final credits inspected after posting.
- October 23 Origins: [published October 24 at 09:16:20](https://www.instagram.com/reel/De4N87RlbYL/),
  Reel `17988197669881461`, workflow `40096832126`; Story also confirmed. Measured
  export 28.803 seconds. Opening, follow card and final decoded frame inspected.
- Tech Files resumed its approved 79-word script and generated 34.53 seconds of
  narration in `40097506352`. Two scenes passed; scene 2 exhausted its single
  autonomous-vehicle query. Robotaxi and driver-interior subjects now have three
  distinct same-subject searches. The verified checkpoint retains the audio and
  approved clips for another bounded recovery; no unrelated traffic fallback.

The next Tech Files attempt (`40097951728`) resumed the saved 34.53-second audio
but received no approval from the available free visual-review providers. This
is distinct from a clip being reviewed and rejected; no unreviewed footage was
published. Provider failures now retain their HTTP status or parsing/truncation
reason in the GitHub exception instead of hiding everything behind the generic
`providers unavailable` message. Request caps and zero-price routing are unchanged.

Final Tech Files recovery: [published October 24 at 09:33:10](https://www.instagram.com/reel/De4P1fYkqIa/),
Reel `17962702902251499`, workflow `40098247182` (success). Instagram media API
confirmed all three October 23 catch-ups live. The two missing October 22 slots
have not been replayed in this recovery. Routine October 24 slots remain scheduled.
