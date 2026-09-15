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

Every slide must use this exact form:
"Short title: informative body in 2 complete sentences."

slides[0] - THE FACT (60-80 words):
  Short title, max 9 words. Explain what happened, who the main actors are, and why the story matters now. Use dates, numbers, or concrete entities from the context when present. This is not just a hook: the reader must understand the basic story without opening the article.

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

"caption" -> exactly 180-220 characters. Narrative text only, zero hashtags.
Open with the story's concrete consequence and end with one short, specific question about its trade-off. Keep both sentences complete. Do not add a brand sign-off, generic "Thoughts?", or requests to like, follow, or tag friends.

"hashtags" -> exactly 20 tags with #.
Mix topic-specific tags, niche English-language finance/AI tags, Cronisphere brand tags, and reach tags.

"image_prompts" -> 3 English prompts for Stable Diffusion XL.
Cronisphere visual style: dark editorial, financial data visualization, cinematic lighting, Bloomberg terminal aesthetic, abstract tech architecture.

--- JSON TO RETURN ---
{{
  "slides": [
    "Slide title 1: informative body",
    "Slide title 2: informative body",
    "Slide title 3: informative body"
  ],
  "caption": "A complete, specific takeaway followed by one answerable question, 180-220 characters, zero hashtags.",
  "hashtags": ["#Tag1", "#Tag2", "#Tag3", "#Tag4", "#Tag5", "#Tag6", "#Tag7", "#Tag8", "#Tag9", "#Tag10", "#Tag11", "#Tag12", "#Tag13", "#Tag14", "#Tag15", "#Tag16", "#Tag17", "#Tag18", "#Tag19", "#Tag20"],
  "image_prompts": ["English prompt 1", "English prompt 2", "English prompt 3"]
}}
/no_think
