# Discovery reset: September 25

Verified baseline: 42 followers, 455 posts (read-only Graph account query).
September 15 baseline: 42 followers, 426 posts. Posting volume has increased
without net follower growth. This is not evidence that any specific algorithm
penalty or individual content choice caused the result.

## Implemented content hygiene

- Request 3-5 story-specific hashtags, not 20; prioritize actual entities and
  concrete topics. Enforce at most five unique tags, including the brand once,
  at generation and Graph publication. Do not pad with repeated brand tags.
- Exclude promotional reach-bait tags. No unrelated trending tags or unsolicited
  account mentions. Hashtags are classification, not a growth guarantee.
- Ask for concrete, plain-English consequences and questions a reader can
  actually answer, not abstract questions about global progress or predictions
  of stock returns. Existing fact-grounding rules remain unchanged.

## Next seven days: evaluate usefulness, not output volume

Keep two carousels and one same-day video as the maximum normal cadence.
Do not add a new stream of generic posts. Evaluate whether the opening explains
one real consequence and whether the final slide gives one observable signal
worth saving. Track topic, post URL, format, actual publication time and age.
Use the existing collector's 24-hour and 7-day windows, recording actual
snapshot age; delayed collections must not be presented as exact-age results.
Older cumulative totals are not a fair comparison. This is a directional test,
not a causal A/B experiment.

Measure followers, reach, saves, shares and genuine comments; distinguish
non-follower discovery from existing-follower activity when data is available.
Instagram Insights permission is currently missing from the locally verified
token. Do not report missing metrics as zero or claim that monitoring works
until an authenticated production collection persists successfully.

## Community work: review before sending

Automation may prepare suggested replies to real comments on our own posts,
flag unanswered questions, and summarize recurring reader interests. It must
not impersonate satisfied readers, mass-comment on other accounts, auto-like,
follow/unfollow, buy engagement, or send unsolicited promotional DMs. No such
outreach or auto-reply system was activated by this change.

Ask the owner to check recommendation eligibility in Instagram Account Status.
Collaborations with relevant creators can be proposed individually, not sent
automatically. Neither eligibility nor API compliance guarantees distribution
or freedom from future account restrictions.

References: Meta's Instagram discovery explanation:
https://about.fb.com/ltam/news/2024/05/ayudando-a-los-creadores-a-encontrar-nuevas-audiencias/
Community Guidelines:
https://www.facebook.com/help/477434105621119
