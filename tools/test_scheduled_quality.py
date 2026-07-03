from tools.scheduled_posts import (
    _hipster_slide_quality_error,
    _matching_instagram_caption,
    _matching_published_story,
    _misrepresented_stale_years,
    _story_entities,
    _story_terms,
)


def test_historical_years_are_allowed() -> None:
    text = (
        "Greenspan guidò la Fed dal 1987 al 2006. "
        "Nel 2008 la crisi ridimensionò la sua eredità."
    )
    assert _misrepresented_stale_years(text, 2026) == []
    assert _misrepresented_stale_years("Oggi, nel 2026, ricordiamo la crisi del 2008.", 2026) == []


def test_old_year_presented_as_current_is_rejected() -> None:
    assert _misrepresented_stale_years("Oggi siamo nel 2024.", 2026) == [2024]
    assert _misrepresented_stale_years("Nel 2024, attualmente, il mercato accelera.", 2026) == [2024]


def test_entity_dedupe_blocks_same_story_with_rewritten_headline() -> None:
    title = "Eide Bailly buys Basten to expand AI consulting practice - TechCrunch"
    previous = {
        "topic": "Intelligenza artificiale, notizia del giorno: Basten joins Eide Bailly in AI services push",
        "fingerprint": "different",
        "terms": _story_terms("Basten joins Eide Bailly in AI services push"),
        "entities": _story_entities("Basten joins Eide Bailly in AI services push"),
    }

    assert _matching_published_story(title, [previous]) == previous


def test_instagram_caption_entity_dedupe_blocks_same_cluster() -> None:
    title = "Eide Bailly buys Basten to expand AI consulting practice - TechCrunch"
    previous = {
        "topic": "Instagram media 123",
        "caption": "Basten entra in Eide Bailly: il segnale e' che i servizi AI stanno consolidando.",
        "terms": _story_terms("Basten entra in Eide Bailly: il segnale e' che i servizi AI stanno consolidando."),
        "entities": _story_entities("Basten entra in Eide Bailly: il segnale e' che i servizi AI stanno consolidando."),
    }

    assert _matching_instagram_caption(title, [previous]) == previous


def test_hipster_slide_quality_requires_title_and_body() -> None:
    slides = [
        "Fed cambia tono: Il mercato legge il segnale come una possibile svolta su tassi, credito, dollaro e rischio nelle prossime sedute. Il punto è capire se la liquidità torna a sostenere multipli e credito, oppure se gli investitori stanno solo riducendo esposizione dopo un rally troppo concentrato. La differenza cambia portafogli e hedging.",
        "Il meccanismo: Meno guidance ufficiale aumenta il peso di rendimenti, dati macro, liquidita e posizionamento degli investitori professionali nelle prossime sedute. Questo cambia il modo in cui il mercato prezza rischio, duration e utili futuri, perché ogni dato diventa un input diretto per allocazione e coperture. La volatilità diventa informazione.",
        "Cosa guardare: Guarda curva dei tassi, banche regionali, titoli growth e reazione del credito sensibile al costo del capitale questa settimana. Se il movimento si allarga, il segnale diventa macro e non solo tecnico, soprattutto per aziende che dipendono da finanziamento economico o multipli elevati. La conferma arriva dai volumi.",
    ]
    assert _hipster_slide_quality_error(slides) == ""
    assert _hipster_slide_quality_error([*slides, "Market Tape NVDA: $194.83 (+2.1%)"]) == ""
    assert "quarta slide" in _hipster_slide_quality_error([*slides, "Extra: non valida"])
    assert "contenuto troppo corto" in _hipster_slide_quality_error(["Titolo valido: poco", *slides[1:]])
    assert "frase completa" in _hipster_slide_quality_error([slides[0].rstrip("."), *slides[1:]])


if __name__ == "__main__":
    test_historical_years_are_allowed()
    test_old_year_presented_as_current_is_rejected()
    test_entity_dedupe_blocks_same_story_with_rewritten_headline()
    test_instagram_caption_entity_dedupe_blocks_same_cluster()
    test_hipster_slide_quality_requires_title_and_body()
    print("scheduled quality tests passed")
