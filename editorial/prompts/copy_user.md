TOPIC: {topic}
CATEGORIA: {category}

CONTEXT — usa SOLO questi fatti e numeri, non inventare altri:
{article_context}

LINGUA OBBLIGATORIA:
- Le fonti possono essere in inglese, ma il carosello finale deve essere in italiano naturale.
- Non copiare titoli inglesi nel corpo delle slide.
- Non scrivere frasi come "The company said", "according to", "investors are watching".
- Traduci e rielabora: "The company said revenue rose" diventa "La società indica ricavi in crescita".
- Un lettore italiano deve percepire il post come scritto da una redazione italiana, non come traduzione grezza.
- L'unica eccezione sono termini tecnici/brand/ticker: AI, LLM, cloud, chip, IPO, guidance, buyback, spread, Nvidia, OpenAI.

CHECK FINALE PRIMA DEL JSON:
1. slides[0], slides[1], slides[2] sono tutte in italiano.
2. caption è in italiano.
3. Nessun corpo slide contiene una frase inglese presa dalla fonte.
4. I prompt immagini restano invece in inglese, perché servono al generatore immagini.
5. Se una di queste condizioni non è vera, correggi internamente e solo dopo restituisci il JSON.

Genera un carosello Instagram da 3 slide. Rispondi SOLO con il JSON, zero testo fuori.

━━━ STRUTTURA SLIDE ━━━

Ogni slide deve avere questa forma obbligatoria:
"Titolo breve: corpo informativo in 2 frasi complete."

slides[0] — IL FATTO (60-80 parole):
  Titolo breve, massimo 9 parole. Nel corpo spiega cosa è successo, chi sono gli
  attori principali, e perché la notizia è rilevante oggi. Usa date, numeri o
  entità dal context quando presenti. Non fare solo hook: deve informare e
  dare al lettore il contesto minimo per capire la vicenda senza aprire l'articolo.

slides[1] — IL MECCANISMO (70-95 parole):
  Titolo breve, massimo 5 parole. Nel corpo spiega come funziona il meccanismo:
  incentivi, pricing, distribuzione, liquidità, compute, regolazione, margini o
  potere negoziale. Deve dare conoscenza vera, non slogan. Questa è la slide più importante.

slides[2] — COSA GUARDARE (60-85 parole):
  Titolo breve, massimo 5 parole. Nel corpo chiudi con conseguenze operative:
  segnali da monitorare, vincitori/perdenti, impatto a 3-12 mesi. La fonte verrà
  aggiunta graficamente: non scrivere "Fonte:" nel testo slide.

REGOLE DI COPY:
- Scrivi frasi complete. Non finire mai una slide con una frase sospesa.
- Non usare puntini di sospensione o frasi generiche.
- Scrivi 2-3 frasi per slide; ogni frase deve aggiungere un'informazione nuova.
- Non terminare le slide con "— Cronisphere": il brand è già nel layout.

━━━ ALTRI CAMPI ━━━

"caption" → 180-220 caratteri esatti. Solo testo narrativo, ZERO hashtag.
Deve essere una frase di apertura che invita alla lettura. Termina con "— Cronisphere."

"hashtags" → esattamente 20 tag con #, misti tra topic-specifici, nicchia italiana, brand e reach.

"image_prompts" → 3 prompt in INGLESE per Stable Diffusion XL.
Stile visivo Cronisphere: dark editorial, financial data visualization,
cinematic lighting, Bloomberg terminal aesthetic, abstract tech architecture.

━━━ JSON DA RESTITUIRE ━━━
{{
  "slides": [
    "Titolo slide 1: corpo informativo",
    "Titolo slide 2: corpo informativo",
    "Titolo slide 3: corpo informativo"
  ],
  "caption": "testo narrativo 180-220 caratteri zero hashtag — Cronisphere.",
  "hashtags": ["#Tag1", "#Tag2", "#Tag3", "#Tag4", "#Tag5", "#Tag6", "#Tag7", "#Tag8", "#Tag9", "#Tag10", "#Tag11", "#Tag12", "#Tag13", "#Tag14", "#Tag15", "#Tag16", "#Tag17", "#Tag18", "#Tag19", "#Tag20"],
  "image_prompts": ["prompt inglese 1", "prompt inglese 2", "prompt inglese 3"]
}}
/no_think
