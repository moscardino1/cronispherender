# Approved reel cover and runtime update

The owner approved the Netflix cover comparison on November 3: prominent real
imagery, a concise factual headline on highlight strips, and the fixed
Cronisphere chip. Portrait Reel covers now use this shared layout. Wide images
remain uncropped above the headline so recognisable subjects are not cut away.
Carousel posting remains paused; its renderer is unchanged.

November 5 correction: new covers hold for three silent seconds. The complete
captioned footage and voiceover start together afterward. Scene review translates
body-relative timestamps by this three-second offset; no spoken content is hidden.
Rendered-frame QA checks the cover at 2.9 seconds and the final series card.
Previously approved v2/v3 exports remain valid with their original frame checks.

The owner prefers the older lighter white-on-black headline treatment. New cards
use regular-weight Roboto and solid black strips, retaining the large reviewed
photo and fixed blue chip. Captions use white on a black backing. Previous exact
brand contracts stay supported for recovery; unknown or modified tokens fail QA.

New news/explainer scripts request a 6–10-word factual cover headline, at most
12 words, in the existing packaging call. It must summarise the opening passage
and preserve attribution and uncertainty. The existing factual review checks it
alongside the narration, and the published headline retains stored source
evidence. Invalid or verbose metadata falls back to the complete spoken opening
without an extra generation. Previously approved scripts keep their headlines.

The owner also changed runtime policy: aim for about 60 seconds overall, allowing
up to 80 when the story needs it. Normal-speed narration targets 51 seconds and
125 words, with a 180-word drafting ceiling; actual measured audio and the full
export remain authoritative. The existing six-second ending is retained.

Validation includes an actual Netflix preview using its existing audio, decoded
opening/final frames, an encoded transition back to footage, and offline QA of
an existing approved news export. No social post was created for this preview.

This visual/runtime change affects both variants of opening_clarity_v1. Separate
results before and after deployment when interpreting that experiment; the
combined period is not a clean comparison with the previous visual format.

November 5 verification: real encoded short and full-length fixtures check silence
through the cover, audible narration afterward, preservation of the first burned
caption frame at its shifted timestamp, and the final series frame. Receiver and
motion checks use the same offset. Upload capability versions advance so runners
wait for a compatible publisher deployment; legacy approved exports remain valid.
