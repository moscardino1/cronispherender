# Reel failures — 19 October 2026

## Confirmed production failures

- [Tech Files 39321097213](https://github.com/moscardino1/cronispherender/actions/runs/39321097213): started 16:39 Toronto, failed 16:42. Source selection joined an Anthropic/METR evaluation-access article with an unrelated OpenCode breach. A revision passed spoken/factual checks but proposed a stock-exchange shot for publishing research findings. Packaging exhausted its two attempts before rendering or Instagram upload.
- [Origins 39321616569](https://github.com/moscardino1/cronispherender/actions/runs/39321616569): started 16:42, failed 16:46. The USB ending was generic; model repairs introduced unsupported claims about saved time or uninterrupted work. The automatic afternoon fallback did execute, but inherited the same unrelated source pair and then failed visual planning.
- At investigation time, neither slot had a publication intent or media ID for 19 October. The evening news slot was not yet due. These were generation failures, not evidence of an Instagram credential or upload failure.
- The morning workflow's scheduled trigger arrived at 16:39 for an 11:30 slot. This timing is separate from the editorial failures; runner generation lasted only a few minutes.

## Corrections

1. Source ranking now gives substantially more weight to a shared headline subject than broad vocabulary buried in article bodies. Replaying today's collected reports selects two independent accounts of Apple's upcoming event, instead of stitching together unrelated AI stories.
2. Software visual planning uses both the scene and the full narration. Later sentences about findings or approval retain the actual story's computer/software context. A stock-exchange query no longer overrides that context. Explicit chips, routers, cryptocurrency wallets and other physical subjects retain their distinct plans.
3. A single concrete subject such as `laptop` is normalized into a valid search before review, including on the cover. No writer call is needed merely to add a second query word.
4. The USB catalog now uses its existing seven-company fact in the hook and reserves supported hot-plugging for the ending. Shot plans and factual limits remain fixed.
5. A live fresh-story test exposed a separate sentence-boundary defect: valid speech ending in a closing quotation mark was rejected as incomplete. Sentence parsing now preserves closing quotes and still rejects fragments. The saved failed response passes the corrected schema without a new writer request.
6. Corrected production retries selected the proper source pair, then rejected 58- and 54-word narrations solely for missing arbitrary minimum word counts. Technology/current-news scripts now use recorded audio duration as the length gate, while still requiring complete sentences, at most 80 words, evidence, editorial approval and an actual 20–35 second voice track. Short useful scripts do not need filler to reach a word threshold. Regression tests confirm a short script can reach review and that a 19.5-second recording still fails the audio gate.
7. [39325190452](https://github.com/moscardino1/cronispherender/actions/runs/39325190452) completed generation and rendering, then failed HTTP 400 at the publisher because the five-file evening artifact contract omitted the two PNG cards needed for the receiver's actual-frame checks. The contract now carries both cards, verifies their hashes and dimensions, and advertises upload version 2. Retained artifacts also include both cards. A clean-directory upload test reproduces this cross-machine boundary; the completed video can be recovered from its existing checkpoint without re-generation.
8. The Origins retry exposed ungrounded criticism that confused a silent headline with the protected narration. The resulting unnecessary rewrite introduced unsupported flash-drive claims. Negative editorial verdicts now need an exact quote from the identified scene field. Malformed criticism triggers another free reviewer against the unchanged script, within the existing three-attempt budget; it cannot approve a script or request speculative changes. The USB opening explicitly names the cable. It passed a live reviewer on its first attempt after this change.
9. Source-pair scoring excludes generic headline words such as `your` and normalizes plurals, preventing the afternoon fallback from treating an in-car tracker and a USB-disconnection article as one subject merely because both headlines address the reader.

The existing factual, provenance, actual-frame and publication-deduplication gates remain. No paid service or additional scheduled workflow was added. Yesterday's live GitHub check proved duplicate prevention only; it did not prove a new story could pass all generation stages.
The artifact version is now `daily_reels_v4`, so a worker waits for the receiver's updated validation contract before sending a short-script artifact.

## Verification

- Changed Python compiled and JSON parsed; focused regression tests passed.
- The actual failed checkpoints were inspected; source selection and quoted-sentence handling were replayed with their saved inputs.
- The revised USB script passed live independent editorial review, with exact supporting evidence for all scenes.
- Production retries must use a new workflow dispatch on the corrected `main` revision. Rerunning the old failed run would execute its old revision.
- [Recovery 39326298272](https://github.com/moscardino1/cronispherender/actions/runs/39326298272) reused the exact saved checkpoint without new model generation and completed publication. Instagram directly confirmed the 26.8-second Tech Files Reel at 17:19 Toronto: [Apple Teases Pro and Tell Event](https://www.instagram.com/reel/DesNSUdjfy6/), media ID `18110701004579049`.
