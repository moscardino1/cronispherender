# Reel failure audit — October 20, 2026

The latest failing news run was [39355235262](https://github.com/moscardino1/cronispherender/actions/runs/39355235262),
started October 19 at 21:45 Toronto time, on `cacb988`. It failed before media
rendering or an Instagram upload. Its final error was a 150-word rewrite against
the 125-word editorial maximum. The preceding rewrite was requested after three
numerical facts exceeded the two-figure budget.

The saved reports reveal the more consequential selection defect: CoreWeave's
debt and robot-vacuum privacy were combined as independent sources for one story.
Both headlines contained “problem”, which the ranking code treated as a shared
subject. The reviewer correctly rejected an unsupported bond claim and unrelated
vacuum footage. Selection now excludes generic headline words and requires a
concrete shared headline subject before ranking novelty or previously used URLs.
This is a conservative candidate filter; factual review still decides whether
the reports support the actual explanation.

The earlier [Origins run 39338717653](https://github.com/moscardino1/cronispherender/actions/runs/39338717653)
reused its saved USB footage rejection and tried the Tech Files backup. That
backup failed editorial review for assigning another company's hardware control
capability to Microsoft's platform. No publication was confirmed by that run.

The green news/Origins runs at 00:43/00:52 Toronto time on October 20 skipped
because their delayed scheduled triggers arrived before the new day's windows.
They do not establish that a missing reel was published.

The accompanying format update unifies the subject-first cover, samples its
image from the opening approved video, and removes scene titles, badges and
source labels from narrated footage. Timed Roboto captions remain. Cover teasers
are removed; the complete follow/credits sequence stays inside the 60-second
export ceiling. New artifact layout/version checks reject the older layout.

Validation: 363 tests passed, including the exact unrelated source pair, shared
cover, caption-only overlays, actual FFmpeg output and receiver-side runtime
checks. A further 154 relevant checks passed after the final prompt wording
changes. A local test-pattern export was inspected at the cover, captioned story,
follow card and final credits; the 50-second export regression also passed.
No production publishing retry is part of this audit.
