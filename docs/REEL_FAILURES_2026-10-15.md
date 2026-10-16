# Reel failures: 15 October 2026

Times below are America/New_York (also Toronto). Inspected through 19:05 EDT.

| Run | Local start | Outcome |
| --- | --- | --- |
| [38682745784](https://github.com/moscardino1/cronispherender/actions/runs/38682745784) | Oct 15, 00:41 | Origins failed: no acceptable clip for its generated visual plan. A delayed schedule had selected the new day's iPod episode. |
| [38818044395](https://github.com/moscardino1/cronispherender/actions/runs/38818044395) | Oct 15, 18:34 | Origins failed: two drafts copied the visual-contract schema placeholder; another demanded a visible iPod-to-computer FireWire transfer. |
| [38682841038](https://github.com/moscardino1/cronispherender/actions/runs/38682841038) | Oct 15, 00:42 | News succeeded only as a stale-schedule skip; no reel was published. |
| [38665760367](https://github.com/moscardino1/cronispherender/actions/runs/38665760367) | Oct 14, 21:27 | Previous evening's news failed searching for “Semiconductor wafer on production line” to illustrate a sentence about Nvidia shares. |

Today's two failed reel jobs concern one missing Origins episode. Recovery-workflow
successes are dispatcher checks, not Instagram publication confirmations. Today's
Origins jobs reached the editor/render pipeline; these failures were not the prior
Render deployment outage.

## Changes and validation

- Removed the copyable placeholder from the editor prompt. Fixed the iPod shot
  requirements in the catalog, allowing illustrative hardware without a specific
  hand gesture, original model, or FireWire reenactment. Replaced the generic ending
  with the already sourced iTunes automatic-sync detail.
- Delayed scheduled Origins jobs now skip before 15:30 Eastern; manual recovery
  remains available. This avoids spending the next day's review quota overnight.
- Nvidia narration paired with a wafer query now searches identifiable graphics
  cards. Wafer-specific stories retain wafer searches. Product titles can omit
  their manufacturer; actual frames still have to pass the visual review.
- Interleaved eligible providers within the existing two-candidate query allowance.
  Previously two failed Commons downloads could prevent any Pexels attempt.
  Added search counts and HTTP status diagnostics; news artifacts retain reviews.
- Blocked Pexels video 9558108 after inspecting the synthetic floating iPod rotation
  incorrectly accepted by the previous frame review. Strengthened the prompt's
  distinction between real filmed products and computer-rendered rotations.

Validation: 200 relevant tests passed; changed Python compiled; diff whitespace
check passed. A live free-only review approved the revised iPod script on attempt 1.
The real news shot test encountered Commons HTTP 429, then downloaded Pexels video
5466792 and passed three-frame review with score 5/5. Manual frame inspection
confirmed a filmed GeForce RTX card. No paid model or increased request allowance
was introduced.

## Remaining limitation

This is not an end-to-end publication confirmation. The inspected free searches
did not establish usable real iPod footage for the opening and closing scenes;
the only directly matching Pexels result was the blocked synthetic rotation.
The script fix does not solve that asset shortage. Do not bypass the video-only
gate or spend repeated rendering attempts on the same unavailable footage.
No new reel was published as part of this investigation, and yesterday's news
was used only as a regression fixture, never republished.

## Later news failure and follow-up

[Run 38834459363](https://github.com/moscardino1/cronispherender/actions/runs/38834459363)
started at 21:19 EDT on Oct 15, using the first fixes. Its first scene searched
only for `TSMC fab plant`. The word `fab` admitted a metalworking workshop, which
the visual reviewer correctly rejected. No alternate search was planned. The
previous Nvidia-specific correction had not addressed this general failure.

The follow-up normalizes chipmakers, cloud facilities, computing capacity and
market activity to physical subjects with three alternatives. Normalization now
happens before editorial review, so the reviewed plan matches the renderer's
searches. Generic words such as `fab`, `plant` and `factory` no longer qualify a
clip on their own. A processor shot explains compute capacity after the adjacent
cloud scene, avoiding a requirement for two scarce distinct server-room clips.

A full render of the failed episode completed and passed artifact validation:
29.33 seconds of narration, 35.331 seconds including ending cards. Its four shots
show an electronic chip, server hardware, a physical CPU and stock-market
screens. The visual gate rejected a protest blimp and two synthetic chip clips.
Headlines were subsequently clarified to distinguish sales growth from stock
gains, and the corrected script passed independent editorial review.

Recovery also exposed a cache bug: a revised headline invalidated a clip's
approval, while usage history then excluded the same unposted clip from new
searches. The selector now re-reviews the unchanged cached file against the new
scene; review outages still fail closed. Relevant regression suite: 169 passed.
