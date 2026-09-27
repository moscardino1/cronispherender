# Cronisphere: 30-day growth experiment

Approved September 15, 2026. Goal: 1,000 followers by October 15, starting
from the user-reported 42. Required net growth: 958, approximately 32/day.
These are planning targets, not forecasts or promises.

Baseline status: after the user refreshed the local credential, the Graph API
confirmed @cronispherenews has 42 followers and 426 posts. The initial successful
snapshot is saved at data/instagram_growth/2026-09-15.json. Detailed Insights
access is not yet confirmed; basic follower and post-count collection works.

## Live publishing configuration

- 07:45 Eastern: one market carousel.
- 11:45 Eastern: one AI carousel.
- 19:15 Eastern: one video using that day's published posts.
- Four additional carousel formats paused from automatic scheduling.
- Hooks name the subject and consequence. Explanations use 40–60 words per
  body slide. Captions ask one specific, answerable question.

GitHub schedules use America/New_York for DST. Execution can still be delayed.
Repeated triggers check publication history. Old posts are not deleted.

## Profile changes to apply through Instagram

Display name: Cronisphere | AI & Markets

Bio:
AI & markets, explained in plain English.
What changed. Who benefits. What to watch.
Source-backed stories for curious investors.

Move the timetable out of pinned posts and into a Schedule highlight.
Pin a welcome explaining the reader benefit, the strongest explainer, and a
source/methodology post. START HERE should explain the actual editorial process
and how readers can flag mistakes. Do not imply a human reporting team or
credentials that do not exist. The drafted copy is in instagram_audit_2026-09-15.md.

## Human participation

After the main post, use one native Story poll with a real trade-off from the
story. Answer substantive comments and replies. Spend 15 minutes engaging with
relevant discussions using useful observations, not promotion. Seek one
relevant creator collaboration each week. Outreach must be separately approved;
do not automate comments, solicit bots, buy followers, or spend on ads.

## Measurement and review

Capture follower count daily and post results after 48 hours. Use:

    PYTHONPATH=. venv/bin/python tools/instagram_growth.py --output data/instagram_growth/YYYY-MM-DD.json

This read-only command captures follower counts and recent public interaction
counts using existing credentials. It is not a recurring job. Never treat bot
comments as successful audience growth. Obtain reach, non-follower reach, saves,
shares, profile visits, follows and watch time from the professional dashboard.
Missing metrics remain unknown, not zero. Check recommendation eligibility in
Account Status. Profile edits and native poll creation require live UI access.

Weekly review dates: September 22, September 29, October 6, October 13; final
review October 15. Compare medians at equal post age, not cumulative likes.

- Little non-follower reach: test a stronger opening and an original visual or
  explanation; check recommendation eligibility before assuming suppression.
- Reach without profile visits: make the audience benefit clearer.
- Profile visits without follows: inspect bio, pins and consistency.
- Saves/shares without comments: retain useful content; don't force arguments.
- Repeat winning subjects and formats, while avoiding duplicate news stories.

Do not call the experiment successful on posting volume alone. If growth is
below the target pace, report the gap and change one variable per test. The
1,000-follower target does not justify making unsupported claims or spam.
