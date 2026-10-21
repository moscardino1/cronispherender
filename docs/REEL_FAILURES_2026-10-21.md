# Reel audit — October 20–21, 2026

All times below are America/Toronto. Audited at approximately 16:00 on October 21.
Publication means a durable Instagram media receipt, not a green workflow badge.

| Date/time | Run | Failure / outcome |
|---|---|---|
| Oct 20 15:24 | [39483219412](https://github.com/moscardino1/cronispherender/actions/runs/39483219412) | Tech Files: speech service returned HTTP 429 through all three bounded attempts. |
| Oct 20 15:58 | [39487988598](https://github.com/moscardino1/cronispherender/actions/runs/39487988598) | Origins fallback on older `cacb988`: title/visual review rejected an AI-game/TikTok mixture. |
| Oct 20 18:31 | [39508700428](https://github.com/moscardino1/cronispherender/actions/runs/39508700428) | Origins succeeded: Bose noise-cancelling headphones, Reel `17934312060407331` plus Story. Intent recorded at 18:35:37. |
| Oct 20 19:08 | [39513047926](https://github.com/moscardino1/cronispherender/actions/runs/39513047926) | Tech Files: initial title too long; revised draft then failed descriptive visual-query length checks. |
| Oct 20 21:31 | [39527785517](https://github.com/moscardino1/cronispherender/actions/runs/39527785517) | News: same Gemini/Android Auto packaging failure. |
| Oct 20 21:34 | [39528111208](https://github.com/moscardino1/cronispherender/actions/runs/39528111208) | Tech Files retry: same Gemini/Android Auto packaging failure. |
| Oct 21 15:25 | [39661454525](https://github.com/moscardino1/cronispherender/actions/runs/39661454525) | Sources/script passed and speech was generated. Caption alignment raised `Speech metadata contains an empty word`. |

Totals: five failed runs on October 20, one on October 21 at this audit. Only
October 20 Origins has a confirmed publication receipt among these two dates.
October 21 news is not due until 19:15; absence before then is not a failure.
The after-midnight green Origins/news jobs explicitly skipped early triggers.

## Corrections

- Caption alignment ignores markers containing only punctuation/whitespace after
  verifying the complete normalized transcript. Script punctuation and real-word
  timestamps remain intact; missing spoken words still fail validation.
- Long phone/email/Android Auto descriptions become short physical video
  subjects before review. The saved second Gemini draft now passes mechanical
  validation without changing its narration or evidence. Independent editorial
  review and actual footage selection are still required.
- The cover query follows the first approved video rather than rejecting the
  story for an unused separate model search.
- The retry cooldown is 20 minutes. The previous 45 minutes could make a 16:10
  check skip a failure ending at 15:28 and defer recovery to 20:10. Four daily
  checks and the three-attempt-per-slot daily limit are unchanged.

Free speech/model services can still throttle. The audit does not establish
that another live post has succeeded after these code changes. No manual
publication retry is part of this investigation.

Validation: 315 tests passed and all changed Python/JSON compiled or parsed.
The saved Gemini draft now has no mechanical validation errors. A synthetic
punctuation-marker replay of today's saved script preserved its full transcript;
the regression also verifies that a missing spoken word is still rejected.
