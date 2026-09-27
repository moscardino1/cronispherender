# Reel visual standard

Use the same Roboto font and black-on-white headline strips as the studio-magazine
posts. Keep the actual footage visible. Captions use sentence case. Do not restore
the abstract coloured cover/cards or generic newsroom footage.

The video must illustrate the subjects in its narration. The automatic search uses
concrete company, place or mechanism queries and checks the returned asset's own
description. A query match alone is not proof that footage records today's event.
Archive and stock footage must be labelled accordingly. Metadata screening cannot
guarantee visual relevance or authenticity; inspect a rendered preview after changes.

Use a separate photograph for the Reel cover, excluding recently used post assets.
Long passages use two distinct shots. Never loop a short source clip to fill speech.
If suitable footage cannot be found, use a relevant licensed photograph. If no
relevant licensed photo is available either, stop the video instead of inventing a
scene or silently substituting unrelated imagery.

Automatic sources:

- Wikimedia Commons: asset-level CC BY 2.0/2.5/3.0/4.0 or CC0, with creator and
  original file page preserved. Other licenses require their conditions to be
  handled before adding them to this path.
- Pexels and Pixabay: their stock licenses, with author, source and license URL
  recorded. Stock footage is illustrative, not evidence of the reported event.

Do not download arbitrary broadcaster or social-media clips merely because a
credit can be displayed. Written permission, an applicable license, or a specific
legal exception is needed. Fair use/fair dealing is not an automatic entitlement
for every short or narrated clip. Paid agency footage remains outside the free-only
configuration unless separately approved.

Preserve complete visual credits in the publication caption and video description.
The publishing caption gate blocks overflow rather than dropping required credits.
This work changes visual sourcing and presentation; it does not independently
verify the factual claims in the narration.

Unpublished visual preview (uses free media/speech services, no writing model):

```sh
python -m tools.preview_reel_visuals --topic 'Tariffs and the cost of trade' \
  --narration 'A tariff changes what importers pay at the border.' \
  --output /private/tmp/cronisphere-visual-review
```
