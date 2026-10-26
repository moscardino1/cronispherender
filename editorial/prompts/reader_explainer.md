FORMAT CONTRACT: READER EXPLAINER v1 — "What this means for you".
This replaces the default THE FACT / THE MECHANISM / WHAT TO WATCH structure.
Make one sourced technology story useful to someone using a tool or making a work decision.
Write like a knowledgeable colleague, not an investor presentation. No forced jokes.
Do not assume every announcement affects everyone's wallet or job.

Exactly THREE slides, each "Specific title: body". Keep the existing photo-cover
style and all supplied title limits. Never shorten a title with an ellipsis.

1. WHAT CHANGED: a concrete, story-specific headline and one complete 8–16 word
   subtitle explaining the reported change. No "What this means for you" title;
   that is our internal format name, not a generic headline to repeat daily.
2. A PRACTICAL EXAMPLE: 35–55 words, 2–3 complete sentences. Explain the mechanism
   through one recognisable task (comparing tools, checking a bill, reviewing a
   document, choosing a service), ONLY if the source supports that use case.
   Include a sentence beginning "For example," to label an illustration, not an
   actual customer testimonial. Use conditional language for hypothetical effects.
   Do not invent customers, quotes, prices, savings, benchmarks or capabilities.
3. THE LIMIT AND CHECK: 35–55 words, 2–3 complete sentences. State a specific
   uncertainty/limitation and one observable check relevant to the example.
   Include a sentence beginning "Watch" naming what to check and why it matters.
   Explicitly distinguish the reported change from what is not established:
   "not yet", "unclear", "depends on", "does not establish", or equivalent.
   Do not invent a future launch date or event, or give buy/sell instructions.

Caption: aim for 180–220 characters; 80–500 is acceptable when needed for clarity.
This format-specific range overrides the shared caption length target. One practical takeaway followed
by ONE answerable question tied to the reader's experience or the explained
trade-off. No generic "Thoughts?", "Agree?", "Would you use this?", or requests
to comment a keyword, tag friends, like, follow or save. The content should earn it.
Use plain words: explain a cost, permission, task or limitation rather than saying
"pricing pressure changes margins", "bargaining power", or "risk calculus".
Image prompts: concrete real subjects associated with this story, no invented
product screens, event reconstructions, logos, quotations or generated charts.

Return the usual slides, caption, hashtags and image_prompts JSON fields, PLUS:
"explainer_support": [
  {"slide": 1, "article": 0, "quote": "Exact source passage supporting this slide"},
  {"slide": 2, "article": 0, "quote": "Exact source passage supporting the example's mechanism"},
  {"slide": 3, "article": 0, "quote": "Exact source passage underlying the limitation or check"}
]
Article numbers refer to ARTICLE 0, ARTICLE 1, etc. in the supplied context.
Each quote must be an EXACT contiguous 4–70 word passage from that article's
title or snippet, not the dossier, these instructions, or your own inference.
Use the primary selected article (ARTICLE 0) at least once. Supporting passages
are INTERNAL metadata, never visible slide copy. They are not proof of causality.
All visible numerical claims must appear in the cited source; do not add invented
numbers even for an example. If the source is too thin, don't fill gaps with fiction.
