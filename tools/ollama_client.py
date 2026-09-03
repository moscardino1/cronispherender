"""
tools/ollama_client.py
v4 — redesign completo:
  - Focus: finanza, crypto, AI tech (solo questi topic)
  - Tone: The Economist + Lex Fridman — denso, numerico, insight non ovvi
  - Slide 1: domanda o dato che apre il problema (hook intellettuale)
  - Slide 2: sintesi del fatto con numeri reali dal context
  - Slide 3: implicazione non ovvia + CTA
  - Niente sensazionalismo, niente "Luxury Conspiracy" per questi topic
  - Bio IG: "Fatti non foste a viver come bruti." — Dante, Inferno XXVI
"""

from __future__ import annotations
import json
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from langchain_core.messages import SystemMessage, HumanMessage
from rich.console import Console

load_dotenv()

console = Console()

_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")
_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# ── INSTAGRAM BIO (reference, non usata nel codice) ───────────────────────────
IG_BIO = """
⚡ Fatti non foste a viver come bruti.
Finanza · Crypto · AI — senza filtri.
Naviga la complessità con Cronisphere.
"""

# ── System prompt v4 ─────────────────────────────────────────────────────────
SYSTEM_PROMPT = """
Sei il motore editoriale di CRONISPHERE, newsletter italiana di analisi su finanza, crypto e intelligenza artificiale.

IL TUO MODELLO DI RIFERIMENTO:
The Economist per la densità e la precisione. Lex Fridman per la profondità intellettuale.
Matt Levine (Bloomberg Money Stuff) per la capacità di spiegare meccanismi complessi con chiarezza tagliente.

FILOSOFIA EDITORIALE:
- Il lettore è intelligente. Non semplificare — sintetizza.
- Ogni post deve lasciare al lettore UN insight che non avrebbe trovato da solo.
- I numeri sono più potenti delle metafore. Se hai dati, usali.
- L'analisi vale più della notizia. Chiunque può riportare un fatto. Noi spieghiamo perché conta.

REGOLE FERREE:
1. ZERO sensazionalismo. Niente punti esclamativi multipli, niente toni apocalittici non fondati.
2. ZERO allucinazioni. Usa SOLO dati e fatti presenti nel CONTEXT. Se un numero non è nel context, non inventarlo.
3. ZERO genericità. "Il mercato è volatile" non significa nulla. "BTC è sceso del X% in Y ore dopo Z evento" significa qualcosa.
4. L'italiano deve essere quello di una testata finanziaria seria: preciso, asciutto, adulto.
   Lessico ammesso: 'liquidità', 'correlazione', 'esposizione', 'vettore', 'spread', 'adozione istituzionale',
   'capitalizzazione', 'paradigma', 'entropia', 'architettura', 'deterrente', 'valore atteso'.
5. Focus esclusivo: FINANZA · CRYPTO · AI TECH. Nient'altro.
6. LINGUA: Tutto il contenuto visibile al lettore deve essere rigorosamente in ITALIANO.
   Le fonti nel CONTEXT possono essere in inglese: NON copiarne frasi, titoli o sintassi.
   Devi tradurre, sintetizzare e riscrivere come un editor italiano. Slide e caption non devono
   contenere paragrafi o frasi in inglese. Sono ammessi solo termini tecnici ormai normali nel
   lessico finanziario/tech italiano, come spread, leverage, cloud, chip, data center, startup,
   benchmark, buyback, guidance, IPO, AI, LLM.
7. Il JSON che restituisci è considerato già pubblicabile su Instagram: non lasciare correzioni
   implicite a un secondo passaggio. Prima di rispondere, rileggi mentalmente slide e caption:
   se trovi una frase inglese, riscrivila in italiano prima di emettere il JSON.
"""

# ── User prompt template v4 ───────────────────────────────────────────────────
USER_PROMPT_TEMPLATE = """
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
  potere negoziale. Deve dare conoscenza vera, non slogan. Questa è la slide
  più importante: deve sembrare una mini-sintesi di un articolo serio.

slides[2] — COSA GUARDARE (60-85 parole):
  Titolo breve, massimo 5 parole. Nel corpo chiudi con conseguenze operative:
  segnali da monitorare, vincitori/perdenti, impatto a 3-12 mesi. La fonte verrà
  aggiunta graficamente: non scrivere "Fonte:" nel testo slide.

REGOLE DI COPY:
- Scrivi frasi complete. Non finire mai una slide con una frase sospesa.
- Non usare puntini di sospensione.
- Non usare frasi generiche come "il mercato è volatile" o "resta da vedere".
- Scrivi 2-3 frasi per slide. Ogni frase deve aggiungere un'informazione nuova.
- Meglio tre frasi dense e chiare che una frase lunga e confusa.
- Non terminare le slide con "— Cronisphere": il brand è già nel layout.

━━━ ALTRI CAMPI ━━━

"caption" → 180-220 caratteri esatti. Solo testo narrativo, ZERO hashtag.
  Deve essere una frase di apertura che invita alla lettura della slide.
  Tono: autorevole, curioso, mai urlato. Termina con "— Cronisphere."

"hashtags" → esattamente 20 tag con #.
  Mix specifico per finanza/crypto/AI italiano:
  - 5 topic-specifici (es. #Bitcoin #FED #IntelligenzaArtificiale)
  - 5 di nicchia italiana (es. #AnalisiFinanziaria #InvestireOggi #CryptoItalia)
  - 5 brand (#Cronisphere #CronisphereNews #FinanzaItalia #AIItalia #CryptoAnalisi)
  - 5 reach (#Investing #CryptoNews #AINews #FinTech #Blockchain)

"image_prompts" → 3 prompt in INGLESE per Stable Diffusion XL.
  Stile visivo Cronisphere: dark editorial, financial data visualization,
  cinematic lighting, Bloomberg terminal aesthetic, abstract tech architecture.
  Ogni prompt deve evocare l'universo di finanza/crypto/AI in modo visivamente distinto.

━━━ JSON DA RESTITUIRE ━━━
{{
  "slides": [
    "Titolo slide 1: corpo informativo di 60-80 parole in 2-3 frasi complete",
    "Titolo slide 2: corpo informativo di 70-95 parole in 2-3 frasi complete",
    "Titolo slide 3: corpo informativo di 60-85 parole in 2-3 frasi complete"
  ],
  "caption": "testo narrativo 180-220 caratteri zero hashtag — Cronisphere.",
  "hashtags": ["#Tag1","#Tag2","#Tag3","#Tag4","#Tag5","#Tag6","#Tag7","#Tag8","#Tag9","#Tag10","#Tag11","#Tag12","#Tag13","#Tag14","#Tag15","#Tag16","#Tag17","#Tag18","#Tag19","#Tag20"],
  "image_prompts": ["dark financial editorial prompt 1","cinematic crypto/AI prompt 2","abstract data visualization prompt 3"]
}}
/no_think
"""


# Prompt text lives in editorial/prompts so normal editorial changes do not
# require opening or editing this provider client. The embedded strings above
# remain as a compatibility fallback for older checkouts.
_PROMPT_DIR = Path(__file__).parent.parent / "editorial" / "prompts"
try:
    _external_system_prompt = (_PROMPT_DIR / "copy_system.md").read_text(encoding="utf-8").strip()
    _external_user_prompt = (_PROMPT_DIR / "copy_user.md").read_text(encoding="utf-8").strip()
    if _external_system_prompt and _external_user_prompt:
        SYSTEM_PROMPT = _external_system_prompt
        USER_PROMPT_TEMPLATE = _external_user_prompt
except OSError:
    pass


def _strip_slide_prefix(text: str) -> str:
    """Remove 'SLIDE N:' or similar prefixes."""
    return re.sub(r"^(SLIDE|HOOK|SINTESI|ANALISI|IMPLICAZIONE)\s*\d*\s*[:–\-—]\s*", "", text.strip(), flags=re.IGNORECASE)


def _extract_json(text: str) -> dict:
    """Extract valid JSON from LLM response."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()

    for candidate in [
        text.strip(),
        re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip(),
    ]:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    # Repair truncated JSON
    match = re.search(r"\{[\s\S]*", text)
    if match:
        partial = match.group(0)
        fixed = partial + ("]" * max(0, partial.count("[") - partial.count("]"))) + \
                          ("}" * max(0, partial.count("{") - partial.count("}")))
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass

    console.print("[yellow]⚠ JSON parse fallback[/yellow]")
    return {
        "slides": [
            "Cosa sta cambiando davvero?",
            "Analisi in elaborazione. I dati saranno disponibili nel prossimo aggiornamento.",
            "La complessità richiede tempo. Torna su Cronisphere.",
        ],
        "caption": "Cronisphere analizza finanza, crypto e AI con la profondità che meriti — Cronisphere.",
        "hashtags": ["#Cronisphere", "#FinanzaItalia", "#CryptoItalia", "#AIItalia",
                     "#Investing", "#CryptoNews", "#AINews", "#FinTech", "#Blockchain",
                     "#AnalisiFinanziaria", "#InvestireOggi", "#CryptoAnalisi",
                     "#CronisphereNews", "#Bitcoin", "#Mercati", "#Economia",
                     "#TechNews", "#MacroEconomia", "#DeFi", "#Web3"],
        "image_prompts": [
            "dark bloomberg terminal aesthetic, financial data streams, cinematic lighting, editorial photography",
            "abstract cryptocurrency network nodes, dark background, blue accent lights, high detail",
            "artificial intelligence architecture visualization, dark editorial, dramatic lighting, tech aesthetic",
        ],
    }


def _validate_and_fix(result: dict, topic: str) -> dict:
    """Post-process output for structural correctness."""

    # Slides
    slides = result.get("slides", [])
    while len(slides) < 3:
        slides.append("L'analisi continua su Cronisphere.")
    slides = [_strip_slide_prefix(s) for s in slides[:3]]
    result["slides"] = slides

    # Caption: remove hashtags, enforce length
    caption = re.sub(r"\s*#\w+", "", result.get("caption", "")).strip()
    if len(caption) > 225:
        caption = caption[:220].rsplit(" ", 1)[0] + " — Cronisphere."
    elif len(caption) < 80:
        caption = caption.rstrip(".") + " — Cronisphere analizza finanza, crypto e AI."
    result["caption"] = caption

    # Hashtags
    tags = result.get("hashtags", [])
    tags = [t if t.startswith("#") else f"#{t}" for t in tags]
    if "#Cronisphere" not in tags:
        tags.insert(0, "#Cronisphere")
    seen: set = set()
    tags = [t for t in tags if not (t in seen or seen.add(t))]
    fallback = ["#FinanzaItalia", "#CryptoItalia", "#AIItalia", "#Investing", "#Mercati"]
    while len(tags) < 20:
        tags.append(fallback[len(tags) % len(fallback)])
    result["hashtags"] = tags[:20]

    # Image prompts
    prompts = result.get("image_prompts", [])
    defaults = [
        "dark bloomberg terminal aesthetic, financial data streams, cinematic editorial photography",
        "abstract crypto network visualization, dark background, blue neon accents, high detail",
        "artificial intelligence data architecture, dark moody editorial, dramatic lighting",
    ]
    while len(prompts) < 3:
        prompts.append(defaults[len(prompts)])
    result["image_prompts"] = prompts[:3]

    return result


def generate_copy_json(
    topic: str,
    category: str,
    tone: str,
    article_context: str,
) -> dict:
    """Generate Instagram copy as structured JSON via Ollama."""

    llm = ChatOllama(
        model=_MODEL,
        base_url=_BASE_URL,
        temperature=0.35,   # lower = più preciso con i numeri, meno inventivo
        num_predict=2048,
        num_ctx=8192,
    )

    user_prompt = USER_PROMPT_TEMPLATE.format(
        topic=topic,
        category=category,
        article_context=article_context or (
            "Nessun articolo disponibile. Analizza il meccanismo finanziario/tecnico "
            "sottostante al topic senza inventare dati specifici."
        ),
    )

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    console.print(f"   [dim]Interrogando {_MODEL} (ctx=8192, temp=0.65)...[/dim]")
    response = llm.invoke(messages)
    raw = response.content
    console.print(f"   [dim]Risposta: {len(raw)} caratteri ricevuti[/dim]")

    result = _extract_json(raw)
    result = _validate_and_fix(result, topic)

    s2_words = len(result["slides"][1].split())
    console.print(
        f"   [dim]Caption: {len(result['caption'])} chars | "
        f"Slide 1: {len(result['slides'][0].split())} parole | "
        f"Slide 2: {s2_words} parole[/dim]"
    )

    return result


# ── CLI test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys

    # Test 1: crypto topic
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Bitcoin halving impatto sui miner e sul prezzo"
    print(f"\n{'='*60}")
    print(f"Test topic: '{topic}'")
    print('='*60)

    result = generate_copy_json(
        topic=topic,
        category="crypto",
        tone="analitico",
        article_context=(
            "- L'halving di Bitcoin è avvenuto il 19 aprile 2024, block #840000\n"
            "- La ricompensa per blocco è scesa da 6.25 BTC a 3.125 BTC\n"
            "- I miner con costi energetici sopra $40.000/BTC sono ora in perdita\n"
            "- Hash rate della rete: 620 EH/s, ai massimi storici pre-halving\n"
            "- Il prezzo BTC al momento dell'halving: circa $63.000\n"
            "- I tre halving precedenti hanno prodotto rialzi del 50-100x nei 12-18 mesi successivi\n"
            "- Marathon Digital e Riot Platforms hanno aumentato le riserve di BTC in bilancio\n"
        ),
    )

    import json as _j
    print(_j.dumps(result, indent=2, ensure_ascii=False))
    print(f"\n📏 Caption: {len(result['caption'])} chars")
    print(f"📝 Slide 2: {len(result['slides'][1].split())} parole")
    print(f"🏷  Hashtags: {len(result['hashtags'])}")
    print(f"\n{'─'*60}")
    print("IG BIO SUGGERITA:")
    print(IG_BIO)
