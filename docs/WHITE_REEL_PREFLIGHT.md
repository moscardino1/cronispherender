# White Meme reel preflight

## Scheduled White Story

The regular Tech Files (09:15), Hot News (11:30) and After the Close (17:30) workflows
prepare the White Story format on new episodes in America/Toronto. These use the ordinary
review, queue, pacing, and receipt checks, with standing approval for the presentation.
Origins and the dated preview/trial paths use their existing formats. A queued episode keeps
its original presentation. The runner checks that Render supports White Story before starting
a White job. Set the repository variable `SCHEDULED_WHITE_STORY=0` to pause new White Story
selection. Existing approved queue records can still resume.

White Story uses licensed moving footage, the deterministic Bricolage/Plex cover and caption
plates, and a 2.5-second follow overlay. It shows the sourced number or a matching labeled
painting where the material supports it. A story without either still renders with moving
footage and full speech captions.

## Dated trial and private previews

This branch is a private implementation and verification pass. Both White paths stay off by default. Midday Daily Brief means the 11:30 America/Toronto Hot workflow, with effective slot `hot` and edition `daily_news`. After the Close, Origins including its backup, Tech, Drawn and existing schedules keep their current paths.

## Approval and the served export

Review the exact video, exported cover JPEG and centered 3:4 crop, caption, source evidence, reuse rights and resolved artifact hashes. Check speech on a phone, including the moving opener, the middle and any parody. A source needs independent reporting where the lane requires it. A staged historical, private or synthetic fixture is ineligible. Both receivers must advertise the matching White format, `white_spoken_version` and `white_follow_version` before a new export is sent. The current edit is voice-only.

For an optional joke, review the exact fictional dialogue against the [Instagram Community Guidelines](https://help.instagram.com/477434105621119) and the [Meta Community Standards](https://transparency.meta.com/policies/community-standards/) on the release date. Inspect current policy pages, save the checked links, Toronto date, reviewer, decision and proposal SHA-256 in `white-meme-policy.json` beside the saved reviewed input. The record expects `official_references`, `date`, `reviewer`, `decision` (`allowed`) and `proposal_sha256` from `tools.news_card_visuals.meme_digest`. The saved field records the operator's review of the precise joke. It conveys neither general compliance certification nor authority to publish. Missing review or uncleared art produces the actual factual export. Recheck policy at release. If a different cut is needed, review and approve that new export.

Get Alessandro's explicit approval in the trusted conversation for the release actions and one exact post. Record the lane, Toronto date and slot, account, exact video/cover/caption or their bound hashes, and the settings or staging actions being authorized. Changes to code, artifact bytes, date, audience or scope require a new approval for the affected action. Deploy with both routes off only when separately authorized, then verify the receiver before applying a dated runner activation.

## First release, one midday Daily Brief trial

1. Confirm a viable same-day opportunity at 11:30 Toronto and room under normal pacing before the 21:00 cutoff. Check free headroom, ordinary Hot receipt health and no conflicting Hot/Brief claim, queue or unresolved intent. Obtain an automatic, independently corroborated same-day reviewed input. If selection skips, skip that date.
2. Review and approve the exact export. Only on separate authorization stage it with the existing guarded Hot path. Confirm the receiver advertises the White format and delivery, the matching News claim protocol, the caption and follow versions, and the exact approval fingerprint. Only then set `HOT_WHITE_TRIAL_DATE` to the one agreed Toronto date.
3. The scheduled slot does the first enqueue. The watchdog resumes that exact `YYYY-MM-DD-hot` item. Pacing, eligible recovery triggers and cutoff still apply, so allow for delay. Keep White Files off for this first confirmation. A green job or queue record alone is insufficient evidence.
4. Confirm the exact queue item and the `hot-news` ledger carry the same Instagram media ID. Verify its permalink plays the approved cut, then report Toronto time, lane and link. On uncertain send reconcile the original intent before any retry. Remove only the approved dated activation after reconciliation or expiry. A recurring rollout requires its own approval.

## Later separate Tech Files trial

The intended slot is 09:15 Toronto. The branch currently exposes the broad `TECH_FILES_WHITE` runner switch and its separate `TECH_FILES_WHITE_RECEIVER` control. **The runner lacks a supported date-scoped Files activation and a separate new-attempt stop that leaves an in-flight White resume eligible.** The current switch is checked on both initial selection and queued White resume. Treat this as a blocker to a controlled Files release. Leave both controls off. An ordinary run or the existing broad switch cannot substitute for the one-date trial.

After resolving that gap and reviewing the first Hot receipt, prepare one separately approved, same-day, publish-intended reviewed Files checkpoint with the exact script, pinned Andrew speech cache and timed words, `cleared_visuals.json` and cleared assets named `files-asset-0` through `files-asset-4`. Verify the receiver and capability first. Use the existing `YYYY-MM-DD-tech_files` queue, `tech-files` ledger and pacing. Legacy entries keep their original formats. A missing or changed checkpoint holds the original export. The exact 40 MB recovery boundary still applies. Confirm the queue and ledger agree on the durable media ID, then verify the actual approved cut through its Instagram permalink. An ambiguous outcome needs reconciliation before any retry or switch change.

A local, ineligible Files preview can be rendered with:

```sh
python -m tools.files_white --saved /path/to/input --out /path/to/new-output --now 2026-12-11T09:04:00-05:00
```
