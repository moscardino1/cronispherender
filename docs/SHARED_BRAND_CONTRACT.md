# Cronisphere shared brand and publication contract

`tools/brand.py` owns the production reel and carousel template: `#07090D`,
`#65A9FF`, variable Roboto at weight 900 for headlines and 300 for body copy.
Change `ACCENT` in that module to change the accent everywhere. Old cached exports
then fail the token check and must be regenerated. The fixed top-left square and
CRONISPHERE chip have identical pixel coordinates and size in both formats.

Carousel covers use a source-supported complete opening sentence, translucent blue highlight
strips with white type and licensed topic photography. Internal slides use the same measured
text primitives. The former selectable carousel styles and still-card reel
renderer are retired. Carousel **publishing remains paused** by the existing
reels-only policy; rendering a preview does not resume it.

All four lanes share the cover, spoken captions and series ending. The opening
cover replaces the first 1.5 seconds of visuals while narration starts immediately.
The final six seconds hold the series identity, daily-story line, blue follow
line and a small source/footage footer. The closing composition is centred, with
a softly lit translucent panel, two-level lane typography and a separate follow
row. Captions use white type over a translucent navy surface; contrast is checked
against its worst-case bright background. Both historically named ending PNGs now
contain the same series card: there is no credits-only final screen. Full source
and licence records remain stored; required attribution goes into the caption.

Captions contain a factual hook, three or four short fact paragraphs, a
why-it-matters line, optional attribution and the duplicate-protection marker,
then a direct viewer question and the verified publisher Source line. They are
never truncated to fit. Selection covers general technology, including AI.

## Publication checks

`tools/prepublish_qa.py` runs after rendering, when artifacts reach the server,
and at the Graph/browser publication boundary. It checks current tokens, image
checksums, actual chip/highlight pixels, measured glyph bounds, contrast >=4.5,
stored supporting source passages, caption structure and publisher identity,
licensed moving-footage reviews and actual encoded-body motion, exact approved cover-frame provenance, the
encoded frame at 0 and 1.4 seconds, and the decoded last frame. The outgoing
video, caption and cover must match the checked artifact.

Topic relevance and factual support use the existing free automated reviewers;
unavailable or incomplete required reviews cannot become approvals. These
semantic judgements remain model-based. Layout, checksums, timestamps, stored
passages, licence fields and final-frame comparisons are deterministic checks.
Rejections stop publication, write `prepublish_qa.json`, log the reason, annotate
the Actions failure and retain diagnostic artifacts for the existing GitHub
failure notifications. There is no human approval gate.

## Eastern delivery window and durable queue

Main slots are 12:15 Tech Files, 15:30 Origins/Scandals and 19:15 Daily Brief,
America/Toronto. Recovery may publish from noon until 20:59:59. A final window
check immediately before `media_publish` prevents a prepared upload crossing
21:00 from posting late. Ambiguous requests still use the existing reconciliation
path and are never retried blindly.

Late episodes retain their full script and sources under
`reel-delivery-queue/YYYY-MM-DD-SLOT.json` on `cronisphere-history-state`, with
next-noon eligibility. The watchdog leases due entries, respects the existing
three-attempt daily budget and acknowledges delivery only with an Instagram
media ID. Failed attempts remain queued. Existing short-lived media checkpoints
are reused where available; otherwise the saved episode is rendered again.
Queued news keeps its original reporting date and is labelled as a catch-up.
Paused carousel entries remain retained; the reels-only scheduler does not
restart carousel publication.

## Verification performed on 2026-10-26

- A complete Origins render about Edwin Land's instant-camera question, using
  the Harvard Polaroid primary source, actual licensed moving Pexels footage and
  real narration, passed both render and receiving-artifact validation. Runtime:
  28.803 seconds; the 60-second ceiling remains the production limit.
- The actual carousel node rendered three slides from the same source, with a
  licensed Polaroid topic photo. All slides and the final caption passed QA.
- Four separately encoded lane-format fixtures reused the reviewed Origins
  footage/narration to isolate packaging. Each decoded last frame matched its
  lane's series card. These are format tests, not four newly researched stories,
  and carry no publishable artifact manifest.
- Negative cases reject altered pixels/tokens, lost highlight strips, clipped
  text, insufficient contrast, missing evidence/photo, off-topic approval,
  invented publishers and still-photo scenes before publication. Window/DST,
  duplicate protection, queue retention and upload-boundary tests also run.
- Shared contract CI runs `tests/test_shared_brand.py`; relevant integration tests
  and real MP4 exports were also checked locally. Samples were not published.
- The blue revision was checked in a complete local visual preview, all three
  carousel slides and four encoded lane endings, reusing the already reviewed
  footage and narration without provider calls. It also checks centred text,
  spacing and translucent-caption contrast. Preview files are marked separately
  and do not carry a publishable artifact manifest.

Reproduce lane export checks with:

```
python -m tools.verify_brand_pass --origins PATH_TO_REVIEWED_ORIGINS --output TEMP_OUTPUT
```
