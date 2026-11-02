# Cronisphere: current-format audit and growth experiment

Decision date: November 1, 2026, America/Toronto.
Status: baseline audit complete for the sample below. Opening experiment configured
for November 2–15; implementation and delivery must be checked separately.

## Decision

Keep the current black/white/translucent-blue identity, captions during the story,
and up-to-60-second format. Improve the connection between the spoken claim and
what the viewer actually sees before testing cosmetic changes or reducing length.
The older winning posts are references, not a rollback target.

Owner refinement: use the older "Microsoft offers voluntary ..." cover as the
visual reference for the next cover prototype. Its exact image has not yet been
recovered for comparison; do not claim it has been inspected or restore an old
template blindly. Explore a larger identifiable subject, fewer competing labels,
and a concise factual headline in the shared black/white/translucent-blue style.
These are proposed design choices, not measured performance improvements.

Recovery labels belong in internal logs. Newly rendered captions use
`caption_style=story_first_v1` and lead with the story rather than "CATCH-UP".
Original dates and stale-news checks remain; existing approved exports retain
their original caption contract so this cosmetic change cannot break recovery.

Writing tolerance: retain the 105-word target but allow up to 145 draft words,
body sentences up to 36 words, and up to four relevant source-supported figures.
Exceeding the preferred 135 words, 28-word body sentences or two figures logs a
style warning within those bounds instead of triggering another writer call.
The measured 60-second export ceiling, source bindings, attribution, stale-news
checks and story-coherence review remain mandatory. Clearly attributed reported
allegations need not be proven true to report their existence; the reviewer must
still reject treating them as confirmed facts. Numerical repairs preserve valid
figures instead of automatically ordering the writer to remove every number.

The preferred next video experiment is voiceover establishing the story, then
a relevant person's original speech, then voiceover explaining the significance
over directly relevant footage. An interview, demonstration or briefing excerpt
must contribute evidence. Preserve captions and add a restrained speaker/source
label only during the excerpt. This capability is not implemented yet; retain
the normal video format when no verified, reusable excerpt is available.

Positioning: **Understand the technology around you: where it came from, how it
works, and what just changed.** The proposed audience is curious English-speaking
adults who use technology without following industry jargon. This is an editorial
hypothesis, not an audience-demographic finding.

## Evidence and limits

- Metrics were retrieved through Windsor.ai Instagram at **2026-10-31 10:59:39
  EDT**, not November 1. Account: `cronispherenews`, `17841446447881490`.
- [Connector report](https://chatgpt.com/c/6ae5e982-fe0c-83e9-8068-3b53890bfcc6).
- [Stored metrics, captions, IDs, and measured durations](../data/reel_audits/2026-10-31-baseline.json).
  Temporary CDN media URLs are excluded from the stored snapshot.
- Selected three most recent records with each explicit caption label: TECH
  ORIGINS, TECH FILES, DAILY BRIEF. This is **not a complete account inventory**.
  Newer posts labelled only After the Close or lacking a label are not represented.
  Their absence here cannot establish missing publications.
- Downloaded all nine actual published videos; measured durations with ffprobe;
  inspected eight sampled frames per video, including first and final frames.
  Read their published captions. This is a sampled visual/text audit, not a full
  playback, voice-performance, retention-curve, or independent fact-check audit.
- Separately inspected two newer GitHub render artifacts at commit
  `5459fd80a4219807698539658091efb54dfa64dc`. They are not joined to published
  media IDs and cannot be assigned audience metrics. The news artifact explicitly
  records queued/not published as of its generation.

| Published sample | Runtime s | Age at snapshot h | Views | Average watch s | Skip rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Origins: ATM | 29.90 | 161.165 | 121 | 6.768 | 0.600 |
| Origins: instant camera | 28.86 | 169.722 | 106 | 3.061 | 0.790 |
| Origins: optical mouse | 29.74 | 234.857 | 105 | 4.959 | 0.706 |
| Files: Reddit | 36.10 | 39.358 | 19 | 2.474 | 0.895 |
| Files: Genie | 53.59 | 62.885 | 9 | 2.287 | 0.750 |
| Files: MacBook | 53.25 | 63.406 | 134 | 9.758 | 0.664 |
| Brief: AI-ad labelling | 53.75 | 133.675 | 139 | 9.404 | 0.485 |
| Brief: MacBook/AirTag | 41.46 | 144.091 | 147 | 4.582 | 0.636 |
| Brief: offline training | 50.25 | 169.752 | 28 | 5.251 | 0.826 |

All nine returned zero saves and shares. Missing metrics were not substituted
with zero. Skip rate is stored in the connector's fractional representation.
These are lifetime values at the listed ages, not historical 72-hour values.
Average watch time divided by runtime would not establish a completion rate.

The MacBook and Genie Files posts are a useful limited comparison: published
31 minutes apart, runtimes within one second, ages approximately 63 hours, and
the same broad brand treatment. They returned 134 versus 9 views and 9.758
versus 2.287 seconds average watch. Length alone cannot explain that difference.
Different subjects, audiences, shots and scripts prevent a causal conclusion.

## Concrete visual and editorial findings

| Evidence | Observation | Action supported by the observation |
| --- | --- | --- |
| [Reddit Files](https://www.instagram.com/reel/DfGNGE2lbi4/), 12.63s / 19.84s | Processor installation and server equipment accompany account/regulation/search explanations; the opening screen is indistinct. | Require a visible relationship to the specific software action. Generic hardware cannot satisfy a software scene merely because both are technology. |
| [Genie Files](https://www.instagram.com/reel/DfDrgiCle4Y/), 1.60s / 8.03s | Mario Kart on monitors accompanies claims about Google's model. | Do not use another recognisable product as apparent evidence of a named model's capabilities. Find authorised relevant footage or choose another visually supportable story. |
| [MacBook Files](https://www.instagram.com/reel/DfDn9PEigOs/), 7.98s / 18.62s | Desktop motherboard footage accompanies claims about a named Apple chip and storage. | Distinguish a broad illustrative computer shot from footage implying a specific component or feature. |
| [MacBook/AirTag Brief](https://www.instagram.com/reel/De698YVDur9/), 22.75s | An ordinary coin appears during the CR2032 battery sentence. | Match the exact physical object when it is the explanation. A coin is not a coin-cell battery. |
| [Optical mouse Origins](https://www.instagram.com/reel/DexOtbVjW6m/), 10.39s / 16.32s | The story explains the sensor, but sampled shots remain hands using mice. | Prefer footage that exposes the feature being explained; otherwise make the visual limitation explicit in planning and choose a supportable angle. |
| [Reddit caption](https://www.instagram.com/reel/DfGNGE2lbi4/) | The opening reads broadly; the select-markets test qualification arrives near the end. | Carry material scope/uncertainty into the title and opening. Verify against source passages before rewriting. |
| All three sampled Files captions | The 'why it matters' sentence repeats the preceding factual paragraph. | Add a distinct supported consequence or omit duplication; do not fill a mandatory slot with repeated copy. |
| [AI-ad Brief](https://www.instagram.com/reel/De8FdqSleVD/) and MacBook/AirTag Brief | Each changes subjects mid-story. | Use one current development and one clear audience consequence per Daily Brief. The newer prompt already asks for this; assess its actual outputs separately. |

These observations show semantic weaknesses; they do not prove which weakness
caused low views. Passing technical rendering QA is not evidence of editorial
quality. Several mismatches predate the newest code and need a current-path
reproduction before claiming they remain unfixed.

### Preserve what has improved

The three sampled Origins videos still have the older covers and credits-only
last frames. The newer Files videos and both newer render artifacts have the
blue/black/white identity and the series end card as the final frame. The current
brand work is real progress. Do not treat the old end card as the desired baseline.

The newer artifacts also reveal remaining opportunities:

- News run `41159849158`, artifact `evening-briefing-41159849158`: 55.86 seconds,
  with 49.859 seconds narration and a six-second combined end-card hold. Its
  cover repeats a long opening sentence for 1.5 seconds. Several shots occupy a
  narrow horizontal band surrounded by blur. Its stored delivery state was
  queued for October 31 at noon EDT, not published at generation time.
- Tech run `41160304917`, artifact `tech-history-41160304917`: the inspected file
  is **tech_backup / TECH FILES**, not an Origins episode. Runtime 34.575 seconds,
  narration 28.57 seconds, and approximately six seconds of the same end card.
  The opening chip illustration and later generic screens do not establish the
  withdrawal/security mechanism in the narration. Inspecting this artifact is
  not proof of an Origins publication or of real camera footage in that first shot.
- Current runtime code uses a 1.5-second spoken cover. `reel_voice.md` and
  `tech_video_policy.json` retain older three-second/separate-credits wording.
  Consolidate these instructions during implementation; do not silently change
  rendering to match the stale prose.

Contact sheets for this audit are local, generated evidence under
`output/reel_audit_2026-11-01/`. They are not new posts or production inputs.

## Editorial operating plan

Keep the three daily lanes; define the audience benefit before selecting a story:

| Lane | Audience benefit | Story shape |
| --- | --- | --- |
| Tech Origins | Understand the origin of a familiar object | Original constraint, specific decision/invention, concrete consequence |
| Tech Files | Understand a useful mechanism | Familiar task, how it works, practical limitation |
| Daily Brief | Understand a development happening now | What changed, who it affects, what is known and uncertain |

For every candidate, record audience relevance, source-supported payoff, a
distinct angle from recent posts, and a feasible licensed video plan. Reject a
candidate whose essential point cannot be represented honestly. Use a bounded
search/rewrite budget, then another suitable candidate; avoid endless retries.

Prioritise actual footage availability before generating an elaborate script.
Exact-feature claims need exact-feature footage or a clearly supportable
illustrative treatment that cannot be mistaken for a product demonstration.
Do not solve missing footage by showing unrelated CPUs, coins, games or blank
screens. Existing automated frame review should evaluate that relationship,
not merely recognise a technology object. It remains fallible; sampled
post-publication audits must continue.

For news recovery, refresh the facts and temporal wording at publication time.
Keep backlog accounting internally. A public CATCH-UP prefix does not explain
the story and should not be the editorial lead. If a story is obsolete, retain
its disposition in the queue ledger and select a current development.

## Order of changes and experiment

1. **Correctness first:** reproduce the subject mismatches against the current
   pipeline, inspect whether checkpoints reuse older scene decisions, and fix
   any remaining acceptance gaps. Do not intentionally publish misleading
   footage as an experiment control. Re-establish a baseline after these fixes.
2. **First growth experiment:** a clearer opening within the current brand.
   Use a short factual headline retaining material qualifications, a prominent
   recognisable subject, and a concrete first spoken sentence. Keep the
   1.5-second cover timing, body, voice, overall duration policy and ending
   treatment stable. This tests an opening package, not each component separately.
3. **Second experiment:** improve footage scale and progression through the body.
   Prefer portrait clips or safe subject-aware crops; never crop away the action
   to eliminate blur. Permit multiple relevant shots per narrative beat when
   justified by the explanation, not a fixed cut-every-two-seconds rule.
4. **Later:** test a shorter series-card hold while preserving credits and the
   verified final frame. Six seconds is a measured opportunity, not proof that
   the ending caused early skips. Do not combine this with the opening experiment.

The initial comparison must use the current format, not October's old winners.
Alternate opening treatments within each eligible lane over approximately two
weeks, balancing slots and duration bands and recording treatment/version before
publication. The first fortnight begins without a new seven-day pre-period, so
it is exploratory and the concurrent control is the reference. Tech Origins
from the finite reviewed catalogue is not in this initial test; the Tech Files
fallback for its slot is eligible. Extend if publication gaps leave too few eligible posts. This is
an observational field test with topic differences, not a randomised test of the
same audience. Do not duplicate/repost the same episode solely to manufacture a
control group. Do not choose winners after seeing their early views.

Use actual observations at 72 hours, with a predeclared tolerance of +/-6 hours
where the daily collection schedule supports it. Missing checkpoints remain
missing; do not interpolate or reconstruct from lifetime totals. Record actual
age, lane, duration, topic, template revision, treatment, publication window,
recovery status and metrics. Do not publish absolute expected view counts.

Primary outcomes: per-Reel views and reach at the matched age. Diagnostic
outcomes: skip rate, average watch time, shares per reached account with raw
counts, and saves. Follow conversions only when an actual per-Reel metric is
available. Report medians, sample sizes and every eligible post. At least seven
eligible posts per treatment per lane is a practical review checkpoint, not a
statistical-power guarantee. Keep the treatment only when improvement is
repeated across several posts without a clear degradation in watch time or
sharing; otherwise extend or revert that treatment, not the whole brand.

Separately report publication delivery and account-level weekly reach when
available. Never add daily reach and label it deduplicated weekly reach. Missing
publications reduce volume; they are not low-performing published videos.

## Automation and cost boundaries

Use the existing read-only Windsor/ChatGPT review for observations and on-demand
audits. No GitHub analytics workflow, new paid subscription, or additional
per-post LLM calls are introduced by this report. Reuse existing source/visual
checks during implementation, keep bounded retries, and record reasons for any
deferred or replaced story. Human approval is not a proposed publishing gate.
No automated check can guarantee aesthetic quality or future reach.

## Real interview footage: next capability

A short excerpt from the actual person in a relevant interview, demonstration,
public briefing or archival recording could carry a story more naturally than
generic stock. Use it when the speaker and quote add a concrete fact or insight,
not as a decorative talking head. Example structure: factual cover, a short
identified original clip, context explaining what it means, and a specific
ending. The existing Cronisphere captions and brand can frame the excerpt.

The current pipeline excludes interviews and replaces footage audio with its own
narration. This is a proposal, not a shipped feature. Enabling it requires:

- A real video source with explicit reuse rights covering editing and Instagram,
  a source URL, rights/attribution details and the actual speaker's identity;
  a news article or a YouTube upload alone is not proof of video reuse rights.
- A timestamped transcript tied to the selected original segment. Verify that
  the excerpt, attribution and surrounding context support the narration;
  never splice unrelated words or imply an illustrative actor is the speaker.
- An audio-aware edit that preserves intelligible original speech, transitions
  cleanly to narration, synchronizes captions to the actual speech, and retains
  the existing duration, publication and visual checks.
- A bounded source search and a normal licensed-footage fallback when a usable
  excerpt is unavailable. Do not make a new external service or paid API a
  prerequisite for a daily post. Record source and attribution with the reel.

Trial the capability separately after the opening test so changes in performance
are interpretable. Automated checks can reduce errors but cannot establish rights
or speaker identity from visual similarity alone.
