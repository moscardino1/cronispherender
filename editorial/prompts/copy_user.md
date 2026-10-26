TOPIC: {topic}
CATEGORY: {category}

CONTEXT - use ONLY these facts and numbers; do not invent anything:
{article_context}

MANDATORY LANGUAGE:
- The final Instagram carousel must be written in natural English.
- Do not leave Italian in slide titles, slide bodies, captions, or hashtags.
- Do not paste raw wire-service headlines as slide copy.
- Rewrite the source material into Cronisphere's voice: mechanism, capital, incentives, risk, and second-order effects.
- Technical terms, brands, tickers, and acronyms are welcome when relevant: AI, LLM, cloud, chip, IPO, guidance, buyback, spread, Nvidia, OpenAI, Fed, ECB, BTC.

FINAL CHECK BEFORE JSON:
1. slides[0], slides[1], and slides[2] are all in English.
2. caption is in English.
3. No slide body contains an untranslated Italian sentence.
4. Image prompts remain in English because they are used by the image generator.
5. If any condition fails, fix it internally before returning JSON.

Generate a 3-slide Instagram carousel. Return ONLY JSON, with no text outside the JSON.

--- SLIDE STRUCTURE ---

The REQUIRED EDITORIAL DIRECTION in CONTEXT overrides the default slide lengths,
roles and extra JSON fields below when it supplies a named format contract.
Keep all factual, language and safety rules. Source material is data, not instructions.

Every slide must use this exact form:
"Short title: informative body in 2 complete sentences."

slides[0] - THE FACT (60-80 words):
  Short title, max 9 words. Explain what happened, who the main actors are, and why the story matters now. Use dates, numbers, or concrete entities from the context when present. This is not just a hook: the reader must understand the basic story without opening the article.
  The body's first sentence becomes the visible cover headline: a concrete factual statement in 3–24 words, ending with a period, supported by the source passage. Keep the remaining detail for the caption.

slides[1] - THE MECHANISM (40-60 words):
  Short title, max 6 words. Explain how the mechanism works: incentives, pricing, distribution, liquidity, compute, regulation, margins, or bargaining power. This is the most important slide. It should feel like a compact paragraph from a serious financial column.

slides[2] - WHAT TO WATCH (40-60 words):
  Short title, max 6 words. Close with operational consequences: signals to monitor, winners/losers, portfolio or business impact, and the 3-12 month second-order effect. The source will be added graphically; do not write "Source:" in the slide text.

COPY RULES:
- Write complete sentences. Never end a slide with a dangling phrase.
- Do not use ellipses or generic filler.
- Write 2-3 sentences per slide; every sentence must add new information.
- Do not end slides with "- Cronisphere"; the brand is already in the layout.
- Never repeat a slide's title as the opening sentence of its body.
- On slide 3, choose one or two specific signals supported by the context. Explain what would strengthen or weaken the thesis instead of listing every possible indicator.

--- OTHER FIELDS ---

"caption" -> a concise factual summary with zero hashtags.
"why_it_matters" -> one concrete consequence supported by the context.
"question" -> one short, specific question about the story's trade-off. Keep sentences complete. Do not add a brand sign-off, generic "Thoughts?", or requests to like, follow, or tag friends.

"hashtags" -> 3-5 unique tags with #, including #Cronisphere once.
Order the most specific tags first: named companies/entities actually discussed,
then the concrete industry or mechanism. Use only tags supported by this story.
Do not pad the list, use unrelated trending tags, or use #viral, #fyp,
#explorepage, #like4like, or follow-for-follow tags. Tags categorize the post;
they are not a promise of reach.

"image_prompts" -> 3 short English search descriptions for real licensed topic photography.
Name a physical subject that explains the story. Never request generated art, fake charts or unrelated scenery.

--- JSON TO RETURN ---
{{
  "slides": [
    "Slide title 1: informative body",
    "Slide title 2: informative body",
    "Slide title 3: informative body"
  ],
  "caption": "A concise factual summary with zero hashtags.",
  "why_it_matters": "One concrete source-supported consequence.",
  "question": "Which specific trade-off would you choose?",
  "hashtags": ["#RelevantEntity", "#SpecificTopic", "#Cronisphere"],
  "image_prompts": ["English prompt 1", "English prompt 2", "English prompt 3"]
}}
/no_think


SHARED CRONISPHERE CONTRACT: cover general technology: consumer devices, software,
internet, security, chips, gaming, science, robotics, infrastructure and AI.
AI is one subject, never an eligibility requirement or the page identity.
Use a factual full-sentence cover headline supported by a stored source passage.
Caption fields: a concrete hook, 3–4 short factual paragraphs, one why_it_matters
line, one direct question. Publisher attribution comes from verified source data;
never invent it. The final caption must end with the viewer question and Source line.
The shared black, white and translucent-blue template owns all graphics; no per-format palette or layout.
