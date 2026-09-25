# Three-video cover and opening experiment

## September 25 reliability correction

The experiment's three-Reel limit still controls experimental lead-story
selection. It no longer disables the explicit cover or story-first opening:
every daily video requires those, including after the experiment ends.
Outside the experiment, the existing lead story is retained. A missing or
invalid cover blocks Instagram publication and requires regeneration.
This changes the post-test baseline; it is not evidence of improved engagement.
The image recovery and headline-fit corrections from PR #4 are preserved.

Approved September 16, 2026. Only the lead-story selection, Reel cover, and first
three visual seconds change. Voice, narration text, duration limits, captions,
posting time, and all remaining video scenes retain the current configuration.
The wider continuous-narration revision is preserved in the named Git stash
`Draft continuous video revision paused for three-video hook experiment`.

Choose the highest-ranked available story from today's published posts; fall
back to their existing order when ranking data is absent. Reuse the actual post
image, show its specific headline at large size, and keep branding secondary.
Use no invented amounts or unsupported "who wins" promises. The opening visual
starts on frame zero, with the original audio continuing underneath.

Instagram receives an explicit custom cover URL. Successful Reel publications
since the configuration's start timestamp consume the three-video budget;
failed renders and ordinary carousel posts do not. Manual Reels also consume
the budget, so don't add unrelated Reels during this small test. Counting reads
Instagram rather than relying on Render's temporary filesystem. An unavailable
counter blocks the run instead of silently exceeding the test limit.

Record each Reel URL and views at 48 hours. Compare against the three preceding
Reels at that same age if available. The reported five-view baseline has unknown
age and is only a rough reference. Do not substitute Story views for Reel views.

| Video | URL | Published ET | Views at 48h | Notes |
| --- | --- | --- | --- | --- |
| Trial 1 | pending | pending | unknown | |
| Trial 2 | pending | pending | unknown | |
| Trial 3 | pending | pending | unknown | |

Detailed Insights access is unverified; missing view counts stay unknown, never
zero. If API access remains unavailable, record the values shown in Instagram.
Use median views and record topic differences. Three videos provide an early
signal, not proof that a cover caused growth. Review before expanding the test.
