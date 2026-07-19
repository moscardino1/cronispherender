from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EDITORIAL_DIR = Path(__file__).parent.parent / "editorial"
CONSTITUTION_PATH = EDITORIAL_DIR / "constitution.json"
SEMANTIC_MEMORY_PATH = EDITORIAL_DIR / "memory" / "semantic.json"
PROCEDURAL_MEMORY_PATH = EDITORIAL_DIR / "memory" / "procedural.json"

DEFAULT_WEIGHTS = {
    "relevance_to_cronisphere": 0.22,
    "economic_consequence": 0.17,
    "novelty": 0.15,
    "source_strength": 0.13,
    "angle_originality": 0.12,
    "visualizability": 0.09,
    "conversation_potential": 0.07,
    "line_coherence": 0.05,
    "theme_saturation_penalty": 0.15,
    "disinformation_risk_penalty": 0.2,
}

QUESTION_GRID = {
    "facts": [
        "Che cosa e realmente accaduto?",
        "Qual e la fonte primaria, se esiste?",
        "Quali elementi sono ancora incerti?",
        "Quali titoli stanno esagerando la notizia?",
    ],
    "power": [
        "Chi decide?",
        "Quale incentivo materiale possiede?",
        "Chi dipende da chi?",
        "Chi puo imporre un costo agli altri?",
    ],
    "consequences": [
        "Chi guadagna?",
        "Chi perde?",
        "Chi paga?",
        "Qual e l'effetto di secondo ordine?",
        "Cosa cambia per Europa, Italia, imprese o cittadini?",
    ],
    "originality": [
        "Che cosa stanno dicendo tutti?",
        "Quale parte della storia viene ignorata?",
        "Abbiamo una lettura diversa o soltanto parole diverse?",
        "Esiste una visualizzazione capace di dimostrarla?",
    ],
    "challenge": [
        "Qual e la migliore obiezione alla nostra tesi?",
        "Quali fatti potrebbero smentirla?",
        "Stiamo scambiando un'ipotesi per una certezza?",
        "La tesi rimarrebbe valida eliminando gli aggettivi?",
    ],
}

RISK_MARKERS = {
    "rumor",
    "reportedly",
    "could",
    "may",
    "might",
    "alleged",
    "accused",
    "anonymous",
    "sources say",
    "secondo indiscrezioni",
}

ECONOMIC_MARKERS = {
    "fed",
    "ecb",
    "bce",
    "rates",
    "tassi",
    "inflation",
    "inflazione",
    "earnings",
    "utili",
    "ipo",
    "m&a",
    "deal",
    "funding",
    "valuation",
    "private equity",
    "market",
    "markets",
    "stock",
    "stocks",
    "credit",
    "credito",
    "bond",
    "tariff",
    "dazi",
}

TECH_MARKERS = {
    "ai",
    "ia",
    "artificial intelligence",
    "openai",
    "anthropic",
    "nvidia",
    "chip",
    "chips",
    "cloud",
    "data center",
    "llm",
    "model",
    "modello",
    "robotics",
    "cybersecurity",
}

ITALY_EUROPE_MARKERS = {
    "italy",
    "italia",
    "italian",
    "milano",
    "europe",
    "europa",
    "european",
    "ue",
    "euro",
    "ecb",
    "bce",
}

GENERIC_ANGLE_MARKERS = {
    "shares rise",
    "stocks mixed",
    "market update",
    "live updates",
    "what happened",
    "latest news",
    "le ultime",
    "diretta",
}


def build_editorial_package(
    *,
    topic: str,
    articles: list[dict],
    kind: str = "",
    slot: str = "",
) -> dict[str, Any]:
    constitution = load_constitution()
    semantic_memory = _read_json(SEMANTIC_MEMORY_PATH)
    procedural_memory = _read_json(PROCEDURAL_MEMORY_PATH)
    dossier = build_event_dossier(topic=topic, articles=articles, kind=kind, slot=slot)
    scoring = score_topic_candidate(
        kind=kind,
        article=articles[0] if articles else {},
        related_articles=articles,
        dossier=dossier,
        constitution=constitution,
    )
    context = format_editorial_context(
        constitution=constitution,
        semantic_memory=semantic_memory,
        procedural_memory=procedural_memory,
        dossier=dossier,
        scoring=scoring,
    )
    return {
        "constitution_version": _file_digest(CONSTITUTION_PATH),
        "memory_versions": {
            "semantic": semantic_memory.get("version"),
            "procedural": procedural_memory.get("version"),
        },
        "dossier": dossier,
        "scoring": scoring,
        "question_grid": QUESTION_GRID,
        "context": context,
    }


def load_constitution() -> dict[str, Any]:
    return _read_json(CONSTITUTION_PATH)


def build_event_dossier(
    *,
    topic: str,
    articles: list[dict],
    kind: str = "",
    slot: str = "",
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    primary = articles[0] if articles else {}
    event_title = _strip_source_suffix(str(primary.get("title") or topic or "Cronisphere event"))
    event_text = " ".join(_article_text(article) for article in articles)
    normalized = _normalize(event_text)
    publishers = [_publisher(article) for article in articles if _publisher(article)]
    unique_publishers = list(dict.fromkeys(publishers))
    source_count = len(unique_publishers)

    verified_facts = []
    for article in articles[:5]:
        title = _strip_source_suffix(str(article.get("title") or "")).strip()
        publisher = _publisher(article)
        if not title:
            continue
        verified_facts.append(
            {
                "fact": title,
                "source": publisher,
                "published": str(article.get("published") or ""),
                "url": str(article.get("url") or ""),
            }
        )

    possible_angles = _possible_angles(kind=kind, text=normalized, event_title=event_title)
    missing_information = _missing_information(
        source_count=source_count,
        normalized=normalized,
        primary_sources=_primary_sources(articles),
    )
    source_confidence = _source_confidence(source_count, articles, normalized)

    return {
        "event_id": _event_id(event_title, primary.get("published")),
        "event": event_title,
        "slot": slot,
        "kind": kind,
        "first_seen_at": _first_seen_at(articles) or now,
        "actors": _extract_entities(event_title + " " + event_text),
        "verified_facts": verified_facts,
        "claims_in_dispute": _claims_in_dispute(articles),
        "primary_sources": _primary_sources(articles),
        "secondary_sources": _secondary_sources(articles),
        "italy_connections": _marker_hits(normalized, ITALY_EUROPE_MARKERS),
        "economic_consequences": _marker_hits(normalized, ECONOMIC_MARKERS),
        "technology_consequences": _marker_hits(normalized, TECH_MARKERS),
        "possible_angles": possible_angles,
        "missing_information": missing_information,
        "source_confidence": round(source_confidence, 2),
    }


def score_topic_candidate(
    *,
    kind: str,
    article: dict,
    related_articles: list[dict],
    dossier: dict[str, Any] | None = None,
    constitution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    constitution = constitution or load_constitution()
    dossier = dossier or build_event_dossier(
        topic=str(article.get("title") or ""),
        articles=[article, *[a for a in related_articles if a is not article]],
        kind=kind,
    )
    weights = constitution.get("topic_score_weights") if isinstance(constitution, dict) else {}
    if not isinstance(weights, dict):
        weights = DEFAULT_WEIGHTS

    text = _normalize(_article_text(article) + " " + " ".join(_article_text(a) for a in related_articles[:5]))
    source_count = len({_publisher(a) for a in related_articles if _publisher(a)})
    title = _normalize(str(article.get("title") or ""))

    components = {
        "relevance_to_cronisphere": _score_relevance(kind, text),
        "economic_consequence": _score_marker_density(text, ECONOMIC_MARKERS),
        "novelty": _score_novelty(title),
        "source_strength": _score_source_strength(source_count, dossier),
        "angle_originality": _score_angle_originality(title, text),
        "visualizability": _score_visualizability(text, dossier),
        "conversation_potential": _score_conversation_potential(text),
        "line_coherence": _score_line_coherence(kind, text),
        "theme_saturation_penalty": _score_theme_saturation(title),
        "disinformation_risk_penalty": _score_disinformation_risk(text, dossier),
    }

    positive = 0.0
    negative = 0.0
    for key, value in components.items():
        weight = float(weights.get(key, DEFAULT_WEIGHTS.get(key, 0.0)))
        if key.endswith("_penalty"):
            negative += weight * value
        else:
            positive += weight * value
    score = max(0.0, min(1.0, positive - negative))
    confidence = float(dossier.get("source_confidence") or 0.0)
    publishable = score >= float(
        constitution.get("epistemology", {}).get("confidence_threshold_to_publish", 0.72)
    ) and confidence >= 0.55

    return {
        "score": round(score, 3),
        "score_100": round(score * 100, 1),
        "components": {key: round(value, 3) for key, value in components.items()},
        "source_count": source_count,
        "source_confidence": round(confidence, 2),
        "publishable_by_editorial_os": publishable,
        "rationale": _score_rationale(components, dossier),
    }


def format_editorial_context(
    *,
    constitution: dict[str, Any],
    semantic_memory: dict[str, Any],
    procedural_memory: dict[str, Any],
    dossier: dict[str, Any],
    scoring: dict[str, Any],
) -> str:
    identity = constitution.get("identity", {})
    epistemology = constitution.get("epistemology", {})
    style = constitution.get("style", {})
    promise = ", ".join(identity.get("promise", [])[:5])
    avoid = ", ".join(style.get("avoid", [])[:8])
    preferred_questions = constitution.get("editorial_lens", {}).get("preferred_questions", [])[:7]
    procedure = procedural_memory.get("claim_method", [])[:4]
    domain_memory = _domain_memory_summary(semantic_memory, str(dossier.get("kind") or ""))

    lines = [
        "CRONISPHERE EDITORIAL OS - ISTRUZIONI OBBLIGATORIE",
        f"Missione: {identity.get('mission', '')}",
        f"Promessa editoriale: {promise}",
        f"Evitare: {avoid}",
        f"Memoria semantica rilevante: {domain_memory}",
        "",
        "DOSSIER EVENTO (unica base fattuale ammessa):",
        json.dumps(dossier, ensure_ascii=False, indent=2),
        "",
        "SCORING EDITORIALE:",
        json.dumps(scoring, ensure_ascii=False, indent=2),
        "",
        "DOMANDE RICORRENTI DA USARE PRIMA DI SCRIVERE:",
    ]
    lines.extend(f"- {question}" for question in preferred_questions)
    lines.extend(
        [
            "",
            "METODO CLAIM:",
            *[f"- {step}" for step in procedure],
            "",
            "REGOLE EPISTEMICHE:",
            f"- Separare: {', '.join(epistemology.get('separate', []))}.",
            "- Non aggiungere fatti non presenti nel dossier.",
            "- Quando una conseguenza e inferita, scriverla come inferenza.",
            "- La migliore obiezione alla tesi deve comparire almeno implicitamente nella scelta delle parole.",
            "- La visuale deve mostrare un soggetto reale o una struttura informativa, non una atmosfera generica.",
        ]
    )
    return "\n".join(line for line in lines if line is not None)


def automatic_editorial_checks(text: str, dossier: dict[str, Any]) -> list[str]:
    normalized = _normalize(text)
    warnings: list[str] = []
    if not dossier:
        return ["dossier editoriale assente."]
    if float(dossier.get("source_confidence") or 0.0) < 0.55:
        warnings.append("source_confidence bassa: usare linguaggio prudente.")
    if any(marker in normalized for marker in ("e certo", "sicuramente", "senza dubbio")):
        warnings.append("linguaggio troppo certo per un post basato su fonti giornalistiche.")
    if any(marker in normalized for marker in ("complotto", "segreto", "nessuno te lo dice")):
        warnings.append("linguaggio sensazionalistico incompatibile con la costituzione.")
    actors = {str(actor).lower() for actor in dossier.get("actors", [])}
    if actors:
        found = [actor for actor in actors if actor and actor in normalized]
        if not found:
            warnings.append("copy poco ancorato agli attori del dossier.")
    return warnings


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _file_digest(path: Path) -> str:
    try:
        content = path.read_bytes()
    except OSError:
        return ""
    return hashlib.sha1(content).hexdigest()[:12]


def _event_id(title: str, published: object) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", _normalize(f"{published or ''} {title}")).strip("-")
    if not normalized:
        normalized = "event"
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:10]
    return f"{normalized[:70].strip('-')}-{digest}"


def _article_text(article: dict) -> str:
    return " ".join(
        str(article.get(key) or "")
        for key in ("title", "source", "snippet", "description", "url")
    )


def _normalize(text: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in text).split())


def _strip_source_suffix(title: str) -> str:
    if " - " in title:
        return title.rsplit(" - ", 1)[0].strip()
    return title.strip()


def _publisher(article: dict) -> str:
    title = str(article.get("title") or "")
    if " - " in title:
        suffix = title.rsplit(" - ", 1)[1].strip()
        if suffix:
            return suffix
    return str(article.get("source") or "").strip()


def _first_seen_at(articles: list[dict]) -> str:
    for article in articles:
        published = str(article.get("published") or "").strip()
        if published:
            return published
    return ""


def _extract_entities(text: str) -> list[str]:
    entities: list[str] = []
    ignored = {
        "The",
        "This",
        "That",
        "News",
        "Report",
        "Exclusive",
        "Google News",
        "Reuters",
        "Bloomberg",
    }
    for match in re.finditer(r"\b[A-Z][A-Za-z0-9&.-]{2,}(?:\s+[A-Z][A-Za-z0-9&.-]{2,}){0,3}\b", text):
        entity = match.group(0).strip()
        if entity in ignored or entity.lower() in {"and", "for", "with"}:
            continue
        entities.append(entity)
    return list(dict.fromkeys(entities))[:12]


def _primary_sources(articles: list[dict]) -> list[dict[str, str]]:
    markers = (
        ".gov",
        ".europa.eu",
        "sec.gov",
        "federalreserve.gov",
        "ecb.europa.eu",
        "consilium.europa.eu",
        "commission.europa.eu",
        "investor",
        "press",
        "blog.google",
        "openai.com",
        "anthropic.com",
        "nvidia.com",
    )
    sources = []
    for article in articles:
        url = str(article.get("url") or "").lower()
        publisher = _publisher(article).lower()
        if any(marker in url or marker in publisher for marker in markers):
            sources.append(
                {
                    "source": _publisher(article),
                    "title": _strip_source_suffix(str(article.get("title") or "")),
                    "url": str(article.get("url") or ""),
                }
            )
    return sources[:5]


def _secondary_sources(articles: list[dict]) -> list[dict[str, str]]:
    primary_urls = {source.get("url") for source in _primary_sources(articles)}
    sources = []
    for article in articles:
        url = str(article.get("url") or "")
        if url in primary_urls:
            continue
        sources.append(
            {
                "source": _publisher(article),
                "title": _strip_source_suffix(str(article.get("title") or "")),
                "url": url,
            }
        )
    return sources[:8]


def _claims_in_dispute(articles: list[dict]) -> list[dict[str, str]]:
    disputed = []
    for article in articles[:5]:
        text = _normalize(_article_text(article))
        if any(marker in text for marker in RISK_MARKERS):
            disputed.append(
                {
                    "claim": _strip_source_suffix(str(article.get("title") or "")),
                    "reason": "linguaggio condizionale, indiscrezione o accusa da verificare",
                    "source": _publisher(article),
                }
            )
    return disputed


def _marker_hits(normalized: str, markers: set[str]) -> list[str]:
    hits = []
    for marker in sorted(markers):
        if " " in marker:
            if marker in normalized:
                hits.append(marker)
        elif marker in normalized.split():
            hits.append(marker)
    return hits[:12]


def _possible_angles(*, kind: str, text: str, event_title: str) -> list[dict[str, str]]:
    angles = []
    if _marker_hits(text, ECONOMIC_MARKERS):
        angles.append(
            {
                "pillar": "Chi paga?",
                "angle": "Seguire il costo: capitale, margini, credito o prezzi invece del semplice annuncio.",
            }
        )
    if _marker_hits(text, TECH_MARKERS):
        angles.append(
            {
                "pillar": "AI come bilancio",
                "angle": "Trasformare la novita tecnica in domanda su margini, infrastruttura, dati e distribuzione.",
            }
        )
    if _marker_hits(text, ITALY_EUROPE_MARKERS):
        angles.append(
            {
                "pillar": "Europa e Italia",
                "angle": "Chiedere se l'Europa paga, regola, compra o decide.",
            }
        )
    if kind == "finance":
        angles.append(
            {
                "pillar": "Capitale e infrastruttura",
                "angle": "Leggere la notizia come spostamento di liquidita, rischio o potere negoziale.",
            }
        )
    if kind == "ai":
        angles.append(
            {
                "pillar": "Mappa del potere",
                "angle": "Individuare chi controlla compute, talenti, distribuzione o standard.",
            }
        )
    if not angles:
        angles.append(
            {
                "pillar": "La tesi Cronisphere",
                "angle": f"Partire dal fatto: {event_title}; poi chiedere quale conseguenza materiale produce.",
            }
        )
    return angles[:4]


def _missing_information(*, source_count: int, normalized: str, primary_sources: list[dict]) -> list[str]:
    missing = []
    if source_count < 2:
        missing.append("Manca una seconda fonte indipendente.")
    if not primary_sources:
        missing.append("Manca una fonte primaria o documento ufficiale.")
    if any(marker in normalized for marker in RISK_MARKERS):
        missing.append("La notizia contiene elementi condizionali o indiscrezioni da trattare con cautela.")
    if not _marker_hits(normalized, ITALY_EUROPE_MARKERS):
        missing.append("Collegamento con Italia/Europa non esplicito: se serve, va presentato come inferenza.")
    return missing[:5]


def _source_confidence(source_count: int, articles: list[dict], normalized: str) -> float:
    score = 0.34
    if source_count >= 2:
        score += 0.22
    if source_count >= 3:
        score += 0.12
    if _primary_sources(articles):
        score += 0.14
    if not any(marker in normalized for marker in RISK_MARKERS):
        score += 0.12
    if any(_publisher(article).lower() in {"reuters", "bloomberg"} for article in articles):
        score += 0.06
    return min(score, 0.98)


def _score_relevance(kind: str, text: str) -> float:
    finance = bool(_marker_hits(text, ECONOMIC_MARKERS))
    tech = bool(_marker_hits(text, TECH_MARKERS))
    if kind == "finance":
        return 1.0 if finance else 0.35
    if kind == "ai":
        return 1.0 if tech else 0.4
    if finance and tech:
        return 1.0
    return 0.72 if finance or tech else 0.25


def _score_marker_density(text: str, markers: set[str]) -> float:
    return min(len(_marker_hits(text, markers)) / 6.0, 1.0)


def _score_novelty(title: str) -> float:
    if any(marker in title for marker in GENERIC_ANGLE_MARKERS):
        return 0.25
    has_number = bool(re.search(r"\b\d+(?:[.,]\d+)?\b", title))
    has_specific_entity = len(_extract_entities(title.title())) >= 1
    return 0.9 if has_number and has_specific_entity else 0.72 if has_specific_entity else 0.55


def _score_source_strength(source_count: int, dossier: dict[str, Any]) -> float:
    confidence = float(dossier.get("source_confidence") or 0.0)
    return min(confidence + min(source_count, 4) * 0.04, 1.0)


def _score_angle_originality(title: str, text: str) -> float:
    if any(marker in title for marker in GENERIC_ANGLE_MARKERS):
        return 0.25
    if _marker_hits(text, ECONOMIC_MARKERS) and _marker_hits(text, TECH_MARKERS):
        return 0.88
    if _marker_hits(text, ITALY_EUROPE_MARKERS):
        return 0.78
    return 0.66


def _score_visualizability(text: str, dossier: dict[str, Any]) -> float:
    actors = dossier.get("actors") or []
    has_market = bool(re.search(r"\b(?:nasdaq|s&p|bitcoin|yield|tassi|fed|bce|stock|shares)\b", text))
    has_infra = bool(re.search(r"\b(?:chip|data center|cloud|energia|supply|fab|server)\b", text))
    score = 0.42
    if actors:
        score += 0.18
    if has_market:
        score += 0.18
    if has_infra:
        score += 0.18
    return min(score, 1.0)


def _score_conversation_potential(text: str) -> float:
    markers = {
        "jobs",
        "lavoro",
        "price",
        "prezzi",
        "privacy",
        "regulation",
        "regolazione",
        "energy",
        "energia",
        "tariff",
        "dazi",
        "openai",
        "bitcoin",
    }
    return min(0.35 + len(_marker_hits(text, markers)) * 0.11, 1.0)


def _score_line_coherence(kind: str, text: str) -> float:
    if kind == "finance" and _marker_hits(text, ECONOMIC_MARKERS):
        return 0.95
    if kind == "ai" and _marker_hits(text, TECH_MARKERS):
        return 0.95
    if _marker_hits(text, ECONOMIC_MARKERS) or _marker_hits(text, TECH_MARKERS):
        return 0.78
    return 0.35


def _score_theme_saturation(title: str) -> float:
    if any(marker in title for marker in GENERIC_ANGLE_MARKERS):
        return 0.8
    if "trump" in title and "tariff" not in title and "dazi" not in title:
        return 0.55
    return 0.18


def _score_disinformation_risk(text: str, dossier: dict[str, Any]) -> float:
    risk = 0.0
    risk += 0.18 * len([marker for marker in RISK_MARKERS if marker in text])
    if len(dossier.get("secondary_sources") or []) < 2:
        risk += 0.22
    if dossier.get("claims_in_dispute"):
        risk += 0.18
    return min(risk, 1.0)


def _score_rationale(components: dict[str, float], dossier: dict[str, Any]) -> str:
    best = sorted(
        ((key, value) for key, value in components.items() if not key.endswith("_penalty")),
        key=lambda item: item[1],
        reverse=True,
    )[:3]
    worst = sorted(
        ((key, value) for key, value in components.items() if key.endswith("_penalty")),
        key=lambda item: item[1],
        reverse=True,
    )[:2]
    return (
        "Forza: "
        + ", ".join(f"{key}={value:.2f}" for key, value in best)
        + ". Rischi: "
        + ", ".join(f"{key}={value:.2f}" for key, value in worst)
        + f". Confidenza fonti: {float(dossier.get('source_confidence') or 0.0):.2f}."
    )


def _domain_memory_summary(memory: dict[str, Any], kind: str) -> str:
    domains = memory.get("domains") if isinstance(memory, dict) else {}
    domain = domains.get(kind) if isinstance(domains, dict) else None
    if not isinstance(domain, dict):
        return "nessuna memoria specifica; usare missione generale."
    entities = ", ".join(domain.get("core_entities", [])[:8])
    terms = ", ".join(domain.get("watch_terms", [])[:8])
    return f"entita: {entities}; termini da osservare: {terms}"
