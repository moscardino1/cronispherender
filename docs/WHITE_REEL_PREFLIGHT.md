# White Meme reel preflight

Tech Files and the midday Daily Brief (the `hot` slot) have independent routes. The evening After the Close workflow uses its existing layout, including weekends when its edition is `daily_news`.

## One future midday Daily Brief trial

1. Choose one Toronto editorial date with time left in the 09:00–21:00 publishing window and room under the existing pacing clock. Check that Hot and Daily Brief have no conflicting claim, queue entry, or unresolved receipt for the development. Verify ordinary Hot delivery and available free runner/provider headroom.
2. Obtain an automatic, same-day private Hot reviewed-input artifact with corroborating independent reports and pinned Andrew narration. A successful run that skipped source selection supplies no eligible input.
3. Review the exact vertical export, exported cover JPEG and its centered 3:4 crop, headline and source evidence, actual opening footage and reuse rights, caption and credits. A painting is optional and needs a reviewed premise and cleared art. Historical fixtures do not qualify.
4. With separate approval for this date and exact export, stage the approved files. Confirm the receiver advertises matching White Hot delivery and News claim capabilities, the `white_follow_version` for the 2.5-second full-screen card, and the fingerprint of this exact approval. Confirm the runner uses the matching shared claim protocol. Only then set its agreed trial date.
5. The scheduled Hot run does the first enqueue. The watchdog only resumes the same bound export. Verify the queue acknowledgement and durable Instagram media ID. If the date, eligibility, approval, timing, or receipt validation fails, hold or skip the trial. A later daily rollout needs a separate decision.

## Tech Files

The runner switch is `TECH_FILES_WHITE`; the receiver advertises the format only with its separate `TECH_FILES_WHITE_RECEIVER` switch. Both are off by default. A new White attempt needs a same-day, publish-intended, reviewed Tech Files checkpoint containing the script, the matching narration and word timing cache, and the cleared visual manifest and assets. The Files checkpoint can retain a `cleared_visuals.json` manifest and assets named `files-asset-0` through `files-asset-4`. These are reviewed inputs, never files fetched automatically as a substitute.

A White Files artifact that exceeds the existing 40 MB recovery limit cannot enter the queue. A missing recovery artifact or a digest mismatch holds the original queue entry. A leased entry uses its original checkpoint run and exact export. Legacy entries use their original format even if the Files switch is enabled. Ordinary Files freshness, pacing, delivery window and one-receipt policy still apply.

To render a non-publishing fixture with staged files and a fixed review clock, use:

```sh
python -m tools.files_white --saved /path/to/input --out /path/to/new-output --now 2026-12-11T09:04:00-05:00
```

The fixture marker blocks delivery. Before a separate Files rollout, verify a genuine reviewed Files checkpoint has the required opening asset and that the deployed receiver advertises the exact format and the matching `white_follow_version`.
