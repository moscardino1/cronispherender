import json
import os
from datetime import datetime, timezone

from tools.scheduled_posts import (
    _canonical_article_url,
    _hipster_slide_quality_error,
    _matching_instagram_caption,
    _matching_published_story,
    _matching_same_day_theme,
    _misrepresented_stale_years,
    _next_due_slot,
    _published_slot_today,
    _retryable_quality_error,
    _scheduled_quality_error,
    _same_day_deck_title_error,
    _slot_editorial_date,
    _slide_title_rules_error,
    _story_entities,
    _story_reuse_lookback_days,
    _story_terms,
)
from tools.editorial_trace import write_decision_trace
from tools.run_manifest import update_run_manifest
from tools.title_quality import safe_title, title_quality_error
from agent.nodes.generate_copy import _fit_title_to_rules, _structure_hipster_carousel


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


def test_article_url_dedupe_blocks_same_source_with_tracking_params() -> None:
    previous = {
        "topic": "Intelligenza artificiale, notizia del giorno: OpenAI firma nuovi accordi compute",
        "fingerprint": "different",
        "terms": _story_terms("OpenAI firma nuovi accordi compute"),
        "entities": _story_entities("OpenAI firma nuovi accordi compute"),
        "source_url_key": _canonical_article_url("https://www.reuters.com/technology/openai-compute-deal-2026-08-14/"),
    }

    assert _matching_published_story(
        "Altman says AI compute deal changes enterprise rollout - Reuters",
        [previous],
        "https://reuters.com/technology/openai-compute-deal-2026-08-14/?utm_source=feed",
    ) == previous


def test_same_day_theme_blocks_same_source_url_even_with_different_title() -> None:
    previous = {
        "topic": "AI Lunch: OpenAI sposta il mercato del compute",
        "fingerprint": "different",
        "terms": _story_terms("AI Lunch OpenAI sposta il mercato del compute"),
        "entities": _story_entities("AI Lunch OpenAI sposta il mercato del compute"),
        "source_url_key": _canonical_article_url("https://www.ft.com/content/abc123"),
    }
    duplicate = _matching_same_day_theme(
        {
            "title": "Tech Signal: cloud vendors brace for a new AI contract cycle",
            "url": "https://ft.com/content/abc123?shareType=nongift",
        },
        [previous],
    )

    assert duplicate
    assert duplicate["match_reason"] == "same_source_url"


def test_same_day_title_check_ignores_history_without_caption(monkeypatch) -> None:
    def recent_published_stories(days: int) -> list[dict]:
        return [
            {
                "timestamp": "2026-09-11T18:00:00+00:00",
                "titles": [],
                "caption": "",
                "source_title": "",
            }
        ]

    monkeypatch.setenv("SCHEDULED_POST_TIMEZONE", "UTC")
    monkeypatch.setattr(
        "tools.scheduled_posts._recent_published_stories",
        recent_published_stories,
    )
    monkeypatch.setattr("tools.scheduled_posts._recent_instagram_captions", lambda days: [])

    slides = [
        "OpenAI cambia passo: Il mercato legge il segnale come una svolta su costi, compute e distribuzione.",
    ]
    assert _same_day_deck_title_error(slides) == ""


def test_recent_theme_blocks_related_crusoe_story() -> None:
    previous = {
        "topic": "Crusoe expands its AI cloud campus after a major infrastructure contract",
        "fingerprint": "different",
        "terms": _story_terms("Crusoe expands its AI cloud campus after a major infrastructure contract"),
        "entities": _story_entities("Crusoe expands its AI cloud campus after a major infrastructure contract"),
    }
    duplicate = _matching_same_day_theme(
        {
            "title": "Crusoe signs another AI data center lease with Oracle",
            "snippet": "The infrastructure agreement expands the company's cloud campus.",
        },
        [previous],
    )

    assert duplicate
    assert "crusoe" in duplicate["match_reason"]


def test_story_reuse_window_defaults_to_two_days() -> None:
    previous = os.environ.pop("CRONISPHERE_STORY_REUSE_LOOKBACK_DAYS", None)
    try:
        assert _story_reuse_lookback_days() == 2
    finally:
        if previous is not None:
            os.environ["CRONISPHERE_STORY_REUSE_LOOKBACK_DAYS"] = previous


def test_published_slot_today_uses_durable_history(monkeypatch) -> None:
    recorded_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    monkeypatch.setattr("tools.scheduled_posts._read_content_history_file", lambda path: {})
    monkeypatch.setattr(
        "tools.scheduled_posts._github_content_history",
        lambda: {
            "posts": [
                {
                    "id": "remote-market-open",
                    "recorded_at": recorded_at,
                    "status": "published",
                    "slot": "market_open",
                }
            ]
        },
    )

    assert _published_slot_today("market_open") == "history:remote-market-open"


def test_next_due_slot_selects_earliest_unpublished(monkeypatch) -> None:
    monkeypatch.setenv("SCHEDULED_POST_TIMEZONE", "America/Toronto")
    monkeypatch.setattr(
        "tools.scheduled_posts._published_slot_today",
        lambda slot: "published" if slot == "market_open" else "",
    )
    now = datetime(2026, 9, 14, 16, 0, tzinfo=timezone.utc)  # 12:00 ET

    assert _next_due_slot(now) == "ai_lunch"


def test_duplicate_title_quality_error_is_retryable() -> None:
    assert _retryable_quality_error("title already used today: 'Distribution Sets the Value'.")
    assert _retryable_quality_error("caption/slides are not anchored to the selected news story: OpenAI safety talks")
    assert not _retryable_quality_error("past years presented as current in copy [2020]")


def test_growth_cadence_does_not_catch_up_paused_slots() -> None:
    from unittest.mock import patch
    with patch("tools.scheduled_posts._published_slot_today", return_value="published"):
        assert _next_due_slot(datetime(2026, 9, 15, 23, 0, tzinfo=timezone.utc)) is None
    with patch("tools.scheduled_posts._published_slot_today", side_effect=lambda slot: "published" if slot == "market_open" else ""):
        assert _next_due_slot(datetime(2026, 9, 15, 23, 0, tzinfo=timezone.utc)) == "ai_lunch"
    from tools.scheduled_posts import SCHEDULED_SLOT_TIMES
    assert {slot for slot, _ in SCHEDULED_SLOT_TIMES} == {"market_open", "ai_lunch"}


def test_late_evening_slot_is_attributed_to_previous_editorial_day() -> None:
    from zoneinfo import ZoneInfo

    timezone_et = ZoneInfo("America/Toronto")
    late_publish = datetime(2026, 9, 14, 5, 27, tzinfo=timezone.utc)  # 01:27 ET

    assert _slot_editorial_date(late_publish, "night_dossier", timezone_et).isoformat() == "2026-09-13"
    assert _slot_editorial_date(late_publish, "market_open", timezone_et).isoformat() == "2026-09-14"


def test_compact_ai_layout_preserves_unique_model_section_titles() -> None:
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_format = os.environ.get("CRONISPHERE_EDITORIAL_FORMAT")
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "studio_magazine"
    os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = "ai_brief"
    try:
        slides, _ = _structure_hipster_carousel(
            [
                "Claude Targets Financial Advisors: Anthropic is taking Claude into wealth-management workflows with a dedicated tool for financial advisors.",
                "Advisory Workflows Become Distribution: The product puts Claude inside research, client preparation, and portfolio analysis, turning workflow access into the competitive mechanism for Anthropic. Firms will judge the tool on accuracy, permissions, integration, and whether it saves professionals enough time to justify recurring enterprise spending.",
                "Advisors Will Test the Economics: Watch adoption by large wealth managers, pricing, compliance controls, and evidence that the tool improves advisor output without introducing unacceptable errors. Those signals will show whether Anthropic has found a defensible vertical market or simply added another interface to a general-purpose model.",
            ],
            ["advisor using AI in a modern financial office"],
            "Artificial intelligence, story of the day: Anthropic Pitches New Claude Tool for Financial Advisors - Bloomberg.com",
            "ai",
            {"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 50},
        )
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_format is None:
            os.environ.pop("CRONISPHERE_EDITORIAL_FORMAT", None)
        else:
            os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = previous_format

    assert slides[1].startswith("Advisory Workflows Become Distribution:")
    assert slides[2].startswith("Advisors Will Test the Economics:")
    assert slides[1].count("Advisory Workflows Become Distribution") == 1
    assert slides[2].count("Advisors Will Test the Economics") == 1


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
    assert _hipster_slide_quality_error(["Titolo cover: Deck breve ma leggibile per una cover editoriale pulita", *slides[1:]], relaxed_cover=True) == ""
    assert "frase completa" in _hipster_slide_quality_error([slides[0], slides[1].rstrip("."), slides[2]], relaxed_cover=True)
    assert _hipster_slide_quality_error([slides[0], slides[1].rstrip("."), slides[2]], relaxed_terminal_punctuation=True) == ""
    compact_slides = [
        "Cover title: Deck breve ma leggibile per una cover editoriale pulita",
        "Il meccanismo: Il punto operativo passa da annuncio a controllo di filiera, margini e responsabilita.",
        "Cosa guardare: La conferma arriva da policy, contratti enterprise, costi di compute e tempi di adozione.",
    ]
    assert "contenuto troppo corto" in _hipster_slide_quality_error(compact_slides)
    assert _hipster_slide_quality_error(
        compact_slides,
        relaxed_cover=True,
        relaxed_terminal_punctuation=True,
        min_body_words=8,
    ) == ""
    assert "contenuto troppo corto" in _hipster_slide_quality_error(
        compact_slides,
        relaxed_cover=True,
        relaxed_terminal_punctuation=True,
        min_body_words=24,
    )


def test_clean_editorial_title_rules_allow_short_section_labels(tmp_path) -> None:
    update_run_manifest(
        tmp_path,
        scheduled_slot="ai_lunch",
        editorial_format="ai_brief",
        visual_style="clean_editorial",
    )
    slides = [
        "OpenAI cambia passo: Deck compatto ma leggibile per una cover editoriale pulita.",
        "Il meccanismo: Il punto operativo passa da annuncio a controllo di filiera, margini e responsabilita.",
        "Cosa guardare: La conferma arriva da policy, contratti enterprise, costi di compute e tempi di adozione.",
    ]
    assert _slide_title_rules_error(slides, str(tmp_path)) == ""


def test_studio_magazine_title_rules_allow_short_section_labels(tmp_path) -> None:
    update_run_manifest(
        tmp_path,
        scheduled_slot="tech_signal",
        editorial_format="tech_signal",
        visual_style="studio_magazine",
    )
    slides = [
        "Prezzo AI in guerra: OpenAI e Anthropic abbassano i listini senza chiudere il tema dei margini.",
        "Il meccanismo: Il punto operativo passa da annuncio a controllo di filiera, margini e responsabilita.",
        "Cosa guardare: La conferma arriva da contratti enterprise, costi di compute e tempi di adozione.",
    ]
    assert _slide_title_rules_error(slides, str(tmp_path)) == ""


def test_clean_editorial_does_not_turn_body_fragments_into_titles() -> None:
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_format = os.environ.get("CRONISPHERE_EDITORIAL_FORMAT")
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "clean_editorial"
    os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = "daily_editorial"
    try:
        slides, _prompts = _structure_hipster_carousel(
            [
                "AI and capital converge: The day shows that infrastructure and models now matter together.",
                (
                    "when capital enters servers, cables, and energy, technology stops looking immaterial "
                    "and becomes a geopolitics of margin"
                ),
                (
                    "reading the news as isolated announcements is no longer enough, because the point is "
                    "which constraints are becoming markets"
                ),
            ],
            ["data center"],
            "Artificial intelligence, story of the day: OpenAI rogue agent - Reuters",
            "AI",
            {"min_words": 3, "max_words": 6, "min_chars": 12, "max_chars": 40},
        )
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_format is None:
            os.environ.pop("CRONISPHERE_EDITORIAL_FORMAT", None)
        else:
            os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = previous_format

    assert slides[1].startswith("Distribution sets the value:")
    assert slides[2].startswith("Adoption tests the thesis:")
    assert len(slides[1].split(":", 1)[1].split()) >= 34
    assert len(slides[2].split(":", 1)[1].split()) >= 34


def test_generic_watch_title_is_replaced_with_source_aware_title() -> None:
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_format = os.environ.get("CRONISPHERE_EDITORIAL_FORMAT")
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "hipster_tabloid"
    os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = "ai_brief"
    try:
        slides, _prompts = _structure_hipster_carousel(
            [
                "Wall Street faces rates: The market is repricing liquidity, duration, and risk appetite.",
                "The mechanism: Rates change the cost of capital and the price of future growth.",
                "What To Watch: Follow yields, credit, and positioning across the next sessions.",
            ],
            ["rates market"],
            "Wall St Week Ahead Investors brace for possible rate hike at uncertain Fed meeting - Reuters",
            "Finance",
        )
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_format is None:
            os.environ.pop("CRONISPHERE_EDITORIAL_FORMAT", None)
        else:
            os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = previous_format

    assert not slides[2].lower().startswith("what to watch:")
    assert slides[2].lower().startswith("rates set the next test:")


def test_clean_editorial_expands_sam_altman_short_followup_slides() -> None:
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_format = os.environ.get("CRONISPHERE_EDITORIAL_FORMAT")
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "clean_editorial"
    os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = "ai_brief"
    try:
        slides, _prompts = _structure_hipster_carousel(
            [
                (
                    "OpenAI sotto pressione: Il punto non e il titolo: e cosa cambia per capitale, "
                    "tecnologia e potere negoziale nelle prossime settimane."
                ),
                "Safety test volontari: Washington prova a capire chi controlla l'agente.",
                "Cosa guardare: policy, contratti enterprise e fiducia dei clienti.",
            ],
            ["OpenAI safety policy meeting"],
            (
                "OpenAI's Sam Altman to discuss voluntary AI safety tests with Trump officials "
                "after agent went rogue - Reuters"
            ),
            "AI",
            {"min_words": 2, "max_words": 6, "min_chars": 10, "max_chars": 42},
        )
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_format is None:
            os.environ.pop("CRONISPHERE_EDITORIAL_FORMAT", None)
        else:
            os.environ["CRONISPHERE_EDITORIAL_FORMAT"] = previous_format

    assert len(slides[1].split(":", 1)[1].split()) >= 34
    assert len(slides[2].split(":", 1)[1].split()) >= 34


def test_clean_editorial_quality_rejects_two_line_followup_slides() -> None:
    slides = [
        "OpenAI sotto pressione: La cover resta breve ma leggibile per questo controllo.",
        "Safety test volontari: Washington prova a capire chi controlla l'agente.",
        "Cosa guardare: policy, contratti enterprise e fiducia dei clienti.",
    ]
    assert "slide 2 contenuto troppo corto" in _hipster_slide_quality_error(
        slides,
        relaxed_cover=True,
        relaxed_terminal_punctuation=True,
        min_body_words=34,
    )


def test_title_quality_rejects_malformed_daily_editorial_title(tmp_path) -> None:
    update_run_manifest(
        tmp_path,
        scheduled_slot="daily_editorial",
        editorial_format="daily_editorial",
        visual_style="dossier",
    )
    bad_title = "FINANZA E AI SEgnALI DI CONVERGENZA"
    assert "maiuscole/minuscole" in title_quality_error(bad_title)
    assert "tronco" in title_quality_error("Finanza e AI segnali di convergenza: il 10")
    assert "tronco" in title_quality_error("Finance moves toward")
    assert title_quality_error("EasyJet changes course") == ""
    assert title_quality_error("Finance Meets AI") == ""
    assert title_quality_error("OpenAI Rethinks Wall Street") == ""
    assert title_quality_error("Anthropic's AI hacked three companies during tests") == ""

    slides = [
        f"{bad_title}: Il mercato legge insieme capitale, modelli e infrastruttura con un lessico meno separato. La giornata dice che credito, chip, cloud e piattaforme non sono capitoli diversi, ma una stessa catena di potere economico. Quando il denaro cerca produttivita, l'AI diventa bilancio, non ornamento narrativo.",
        "Il meccanismo comune: Le storie del giorno mostrano che l'innovazione pesa quando entra nei vincoli reali di margini, energia, dati e distribuzione. La tecnologia promette efficienza, ma il capitale chiede ritorni, difese competitive e tempi verificabili. In mezzo nasce il segnale: chi controlla infrastruttura decide velocita e rendita.",
        "La domanda aperta: Resta da capire se questa convergenza produce produttivita diffusa o solo nuove rendite concentrate. Cronisphere osserva proprio quel passaggio: quando una promessa tecnica diventa prezzo, lavoro, potere negoziale e disciplina finanziaria. La domanda non e quanto corre l'AI, ma chi puo permettersi di usarla bene.",
    ]
    assert "maiuscole/minuscole" in _slide_title_rules_error(slides, str(tmp_path))

    rules = {"min_words": 2, "max_words": 8, "min_chars": 10, "max_chars": 56}
    assert safe_title(
        "FINANZA E AI SEgnALI DI CONVERGENZA: IL 10",
        rules=rules,
        fallback="Finance and AI Converge",
        generic_fallback="Signals Converge",
    ) == "Finance and AI converge"


def test_title_fitting_repairs_dangling_preposition() -> None:
    rules = {"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 32}
    title = _fit_title_to_rules(
        "AI aperta cambia la gara con",
        rules,
        fallback="AI aperta cambia la gara con OpenAI e Anthropic",
    )
    assert title == "AI aperta cambia la gara"
    assert title_quality_error(title) == ""


def test_scheduled_quality_allows_english_title_and_rejects_cut_body() -> None:
    good_body = (
        "Il mercato legge il segnale come una prova su distribuzione, sicurezza e potere negoziale. "
        "La notizia non conta solo per il prodotto, ma per il modo in cui clienti, regolatori e "
        "piattaforme ridisegnano fiducia, costi di compute e margini attesi nelle prossime settimane."
    )
    english_title_slides = [
        f"Anthropic's AI hacked three companies during tests: {good_body}",
        f"Il meccanismo: {good_body}",
        f"Cosa guardare: {good_body}",
    ]
    assert _hipster_slide_quality_error(
        english_title_slides,
        relaxed_cover=True,
        relaxed_terminal_punctuation=True,
        min_body_words=34,
    ) == ""

    cut_body_slides = [
        "Sicurezza AI sotto pressione: Il mercato rilegge i multipli mentre KKR ha riportato vendite di.",
        f"Il meccanismo: {good_body}",
        f"Cosa guardare: {good_body}",
    ]
    assert "finisce con 'di'" in _hipster_slide_quality_error(
        cut_body_slides,
        relaxed_cover=True,
        relaxed_terminal_punctuation=True,
        min_body_words=34,
    )


def test_scheduled_quality_rejects_missing_real_images(tmp_path) -> None:
    slides = [
        "OpenAI changes access: OpenAI and Anthropic face new pressure on model distribution because wider availability moves competitive advantage toward price, integration, and demand control. The point is not only who has the strongest model, but who can turn access into defensible margins.",
        "The mechanism underneath: When AI becomes more accessible, value moves from technical novelty to the commercial supply chain. Cloud channels, enterprise distribution, inference costs, and platform deals decide who captures margin. That is why a model story becomes a distribution-power story.",
        "What to watch now: Confirmation arrives if OpenAI and Anthropic change prices, enterprise bundles, or infrastructure deals in the next months. If broader access reduces perceived scarcity, competition shifts toward trust, integration, and the ability to sustain compute costs without burning margins.",
    ]
    caption = (
        "OpenAI and Anthropic are not competing only on the model: they are competing on distribution, "
        "price, trust, and compute cost. This dry run must fail if real imagery is missing."
    )
    (tmp_path / "caption.txt").write_text(caption, encoding="utf-8")
    (tmp_path / "content.json").write_text(
        json.dumps(
            {
                "slides": slides,
                "caption": caption,
                "hashtags": ["#cronisphere"],
                "visual_style": "signal",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_decision_trace(
        tmp_path,
        {
            "images": {
                "mode": "search",
                "background_count": 0,
            }
        },
    )

    error = _scheduled_quality_error(
        str(tmp_path),
        "OpenAI Anthropic",
        [{"title": "OpenAI and Anthropic face wider AI availability - Reuters"}],
    )
    assert "no real image found" in error


if __name__ == "__main__":
    test_historical_years_are_allowed()
    test_old_year_presented_as_current_is_rejected()
    test_entity_dedupe_blocks_same_story_with_rewritten_headline()
    test_instagram_caption_entity_dedupe_blocks_same_cluster()
    test_article_url_dedupe_blocks_same_source_with_tracking_params()
    test_same_day_theme_blocks_same_source_url_even_with_different_title()
    test_recent_theme_blocks_related_crusoe_story()
    test_story_reuse_window_defaults_to_two_days()
    test_duplicate_title_quality_error_is_retryable()
    test_growth_cadence_does_not_catch_up_paused_slots()
    test_late_evening_slot_is_attributed_to_previous_editorial_day()
    test_compact_ai_layout_preserves_unique_model_section_titles()
    test_hipster_slide_quality_requires_title_and_body()
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        test_title_quality_rejects_malformed_daily_editorial_title(Path(tmp))
        test_clean_editorial_title_rules_allow_short_section_labels(Path(tmp))
        test_studio_magazine_title_rules_allow_short_section_labels(Path(tmp))
        test_scheduled_quality_rejects_missing_real_images(Path(tmp))
    test_clean_editorial_does_not_turn_body_fragments_into_titles()
    test_clean_editorial_expands_sam_altman_short_followup_slides()
    test_clean_editorial_quality_rejects_two_line_followup_slides()
    test_title_fitting_repairs_dangling_preposition()
    test_scheduled_quality_allows_english_title_and_rejects_cut_body()
    print("scheduled quality tests passed")


def test_short_cover_deck_is_rewritten_before_giving_up():
    assert _retryable_quality_error('slide 1 deck cover troppo corto.')
    assert not _retryable_quality_error('nessuna fonte reale')


def test_reader_explainer_rejection_gets_a_fresh_generation_attempt():
    from tools.scheduled_posts import _retryable_generation_error
    assert _retryable_generation_error('RuntimeError: Reader explainer blocked before rendering: slide 1 needs complete, short sentences')


def test_paused_carousels_do_not_generate_or_publish(monkeypatch):
    from tools.scheduled_posts import run_scheduled_post
    monkeypatch.setattr("tools.publishing_policy.carousels_enabled", lambda: False)
    monkeypatch.setattr("tools.scheduled_posts._next_due_slot", lambda: pytest.fail("Must stop before selecting news"))
    result = run_scheduled_post(slot="catch_up", publish=True)
    assert result["skip_reason"] == "carousel_publishing_paused"
    assert result["published"] is False
