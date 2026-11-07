# November 6: mixed stock clips restarted the opening-card timeline

The failed Tech Files run 42302229124 reached the export-duration guard. Its
50.182-second narrated body should export to 59.182 seconds with the silent
three-second opening and six-second ending. It instead exported 35.433 seconds.
The Origins backup and the November 5 news recovery failed at the same guard.

The production body concatenates 25fps stock clips with different colour
metadata (smpte170m and bt709). FFmpeg reinitialized the final filter graph at
those boundaries, resetting STARTPTS and tpad state. The previous continuous
30fps test source could not expose this production input condition.

The card export now disables video-filter reinitialization for its fixed-size
portrait body, preserving timing across colour metadata changes. The duration
guard remains strict and reports expected/measured/body/opening/ending seconds.
No speech, frame verification or evidence checks are bypassed.

A new encoded regression concatenates two 25fps clips with different colour
matrices, a fractional duration and 96kHz audio. It fails with the original
exporter and passes with the fix, including silence during the cover, the first
captioned frame after the cover, and the final series card. It runs in CI.
The actual failed Tech Files body also exports successfully at 59.182 seconds.

Production was also floating on ubuntu-latest (the failed run used Ubuntu 26.04
and FFmpeg 8), while render validation uses Ubuntu 22.04. The four production
Reel workflows now use the same named runner image as validation. Existing
ffmpeg/ffprobe installations are reused instead of updating packages every run.


## November 7 follow-up

Instagram confirmed the November 6 news recap, but neither tech slot. Tech Files
recovery 42313461788 was cancelled during package setup; the runner pin and
conditional FFmpeg installation now avoid that unbounded installation. Origins
fallback runs 42316914611 and 42345085054 exhausted script repair on copied
passages and excessive numerical facts. Successful early-morning scheduled runs
only skipped before their slot; they are not publication receipts.

The writer's model rotation only changed an OpenRouter preference while Groq
remained the primary provider. Generic JSON routing now reports the effective
model and accepts exclusions. The existing final editorial retry excludes models
that produced rejected narration, including the actual Groq model. This adds no
editorial attempts and preserves free pricing and all factual checks. Regression
checks exercise the actual routing boundary, model identity and zero-price
OpenRouter payload rather than just a mocked model-name argument.

Series endings now share the cover's regular white Roboto on black highlight
strips, with left alignment, a neutral backdrop, white follow line and small
source footer. All four lanes were visually checked; encoded opening, silence,
body timing and final-frame checks pass, including mixed-colour stock footage.

The first November 7 retry confirmed real model rotation, but all writers still
returned a number-heavy archived story. Before packaging, grounded technology
drafts can now omit entire secondary numerical sentences, preserving their
opening and payoff, at least four complete claims, and two source newsrooms.
No values, wording or evidence are changed; original and edited claims are
recorded. Factual, copying, coherence and measured-duration gates still apply.
On the actual failed draft this reduces ten figures/144 words to four figures/87
words. Removing the only corroborating source or too much of the story is refused.
The rewrite instruction also no longer simultaneously demands removing excess
figures and preserving every valid figure.


Final-output inspection found a retained "Those discounts" sentence after its
premise was removed. Numerical edits now treat pronoun/demonstrative sentences
and their preceding context as inseparable groups. The affected unpublished
queue item is rebuilt and reviewed before its delivery window.

Queue recovery also counted pre-noon preparation and skipped scheduled runs
against the three-attempt publication budget. It now counts in-window runs;
the per-item dispatch cap, active-job exclusion, lease and receipt checks remain.
Tests cover early runs followed by a permitted delivery and three in-window
attempts still blocking further automatic dispatch.
