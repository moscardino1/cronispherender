# Reader explainer experiment

AI Lunch keeps its existing 11:45 Eastern slot, photo cover, fonts and three-slide
renderer. Its `reader_explainer` editorial format replaces `ai_brief`; it does not
add another post. Market Open and both Reel series are unchanged. The optional
market-tape fourth slide is disabled for this format.

The story must earn three slides: reported change, a labelled practical example,
and a limitation plus an observable check. The caption asks one specific question.
All copy remains English, as in the existing live configuration.

The source-support records stay in `content.json`, not in the caption. The checks
require exact source passages, source-backed numerals, complete sentences, short
titles, a labelled example, and a concrete-check structure. These are mechanical
guardrails, NOT independent fact-checking or proof that an inference is correct.
Existing source selection and scheduled quality gates still apply.

The writer gets at most one targeted correction attempt. If it still fails, stop
before rendering/publishing; do not substitute generic paragraphs or truncate
titles. Uses existing providers; no new paid calls or engagement bots.

Evaluate after at least two weeks against previous AI Lunch posts at comparable
actual ages. Track meaningful comments and saves/shares relative to reach where
available, keeping missing metrics distinct from zero. The format ID is recorded
in content history and future analytics snapshots. The saved September 29 store
has unavailable Insights metrics: this experiment does not fix account permissions
or claim that reach/save metrics are currently usable.

Rollback: set AI Lunch's `editorial_format` back to `ai_brief` in `slots.json`.
No calendar, public post, credential or model-price changes are required.
