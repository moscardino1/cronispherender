# Spoken Reel rollout status

## Production fixes

- Abbreviation-aware speech splitting: `U.S.`, `U.K.`, titles and decimals are
  not treated as standalone sentence endings. Incomplete question fragments fail.
- The legacy extractor no longer reads the article headline before its explanation.
  **It remains extractive**, not an original spoken-script generator.
- Stock-video subtitles use the final speech's actual WordBoundary metadata.
  Missing/incomplete timing blocks the render; there is no evenly spaced fallback.
- No post-synthesis audio acceleration in this path. The subtitle clock and voice
  clock are the same; the metadata is saved beside each recorded passage.
- Covers and Instagram captions include all represented topics. Editorial and
  media citations go on the end card, as requested, not in the Instagram caption.

## Original writing: experimental, disabled

`YOUTUBE_SPOKEN_SCRIPT_ENABLED=false` in Render. `tools/reel_script.py` uses only
free writing/review models. Its prompt lives in `prompts/spoken_reel.md`.

The candidate writes 1–3 original topical passages covering every supplied
same-day published post. Checks include source evidence, unsupported numbers,
copied passages, complete sentences, a short viewer-stake hook, readable cover
labels for all topics, and a separate model consistency/editorial review. A
reviewer's approval is not independent fact verification.

All speech is preflighted against one measured 45–60 second budget. One measured
rewrite is permitted; the approved text is never silently trimmed or accelerated.
The candidate fails closed on model, review or duration failures; it does not
automatically fall back to carousel copy.

On 28 September, free-only trials against the published 27 September FX/Australia
posts were inconsistent. A 54.148-second voice preview fit technically, but its
opening remained headline-like. Stronger-hook trials then failed sentence length,
coverage, or clarity checks. **Do not enable this candidate on that evidence.**

Unpublished diagnostic (calls free writing and speech services, never Instagram):

```sh
python -m tools.preview_spoken_reel --date 2026-09-27 --output /tmp/spoken-review
```

The command reads actual publication timestamps from `data/post_history.json`;
it does not substitute yesterday's posts for a requested day. Review the saved
drafts, final script, voice recordings and word-timed captions before enabling.
Archived dates are diagnostic-only; publishing still requires the current day.
