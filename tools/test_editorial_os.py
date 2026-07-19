from tools.editorial_os import (
    automatic_editorial_checks,
    build_editorial_package,
    build_event_dossier,
    score_topic_candidate,
)


def _article(
    title: str,
    source: str = "Reuters",
    snippet: str = "",
    url: str = "https://www.reuters.com/example",
) -> dict:
    return {
        "title": title,
        "source": source,
        "snippet": snippet,
        "url": url,
        "published": "2026-07-19T10:00:00+00:00",
    }


def test_event_dossier_separates_sources_and_consequences() -> None:
    articles = [
        _article(
            "Nvidia signs AI chip supply deal with European cloud group - Reuters",
            snippet="The agreement expands data center capacity and could affect cloud pricing in Europe.",
        ),
        _article(
            "European AI cloud group expands Nvidia chip capacity - Bloomberg",
            source="Bloomberg",
            snippet="Investors are watching data center energy demand and enterprise AI margins.",
            url="https://www.bloomberg.com/example",
        ),
    ]

    dossier = build_event_dossier(
        topic="Nvidia chip supply deal",
        articles=articles,
        kind="ai",
        slot="tech_signal",
    )

    assert dossier["kind"] == "ai"
    assert dossier["verified_facts"]
    assert "nvidia" in dossier["technology_consequences"]
    assert "europe" in dossier["italy_connections"]
    assert dossier["source_confidence"] >= 0.55
    assert len(dossier["secondary_sources"]) == 2


def test_topic_score_prefers_specific_material_story_over_generic_update() -> None:
    strong = _article(
        "OpenAI signs $2 billion data center deal with European energy group - Reuters",
        snippet="The deal links AI infrastructure, energy demand, cloud costs and enterprise margins in Europe.",
    )
    weak = _article(
        "Stocks mixed in latest market update - Reuters",
        snippet="Markets were mixed as investors waited for more news.",
    )

    strong_score = score_topic_candidate(kind="ai", article=strong, related_articles=[strong])
    weak_score = score_topic_candidate(kind="ai", article=weak, related_articles=[weak])

    assert strong_score["score"] > weak_score["score"]
    assert strong_score["components"]["visualizability"] > weak_score["components"]["visualizability"]
    assert weak_score["components"]["theme_saturation_penalty"] > strong_score["components"]["theme_saturation_penalty"]


def test_editorial_package_contains_writer_context() -> None:
    package = build_editorial_package(
        topic="Fed cuts rates",
        kind="finance",
        slot="market_open",
        articles=[
            _article(
                "Fed cuts rates as credit conditions tighten - Reuters",
                snippet="Bond yields, bank lending and inflation expectations moved after the decision.",
            )
        ],
    )

    assert package["dossier"]["event"]
    assert package["scoring"]["score_100"] > 0
    assert "DOSSIER EVENTO" in package["context"]
    assert "Non aggiungere fatti" in package["context"]


def test_automatic_editorial_checks_warn_on_low_confidence_and_overcertainty() -> None:
    dossier = {
        "source_confidence": 0.4,
        "actors": ["OpenAI"],
    }

    warnings = automatic_editorial_checks(
        "Questo e sicuramente il segnale definitivo del mercato.",
        dossier,
    )

    assert any("source_confidence" in warning for warning in warnings)
    assert any("troppo certo" in warning for warning in warnings)
    assert any("attori" in warning for warning in warnings)


if __name__ == "__main__":
    test_event_dossier_separates_sources_and_consequences()
    test_topic_score_prefers_specific_material_story_over_generic_update()
    test_editorial_package_contains_writer_context()
    test_automatic_editorial_checks_warn_on_low_confidence_and_overcertainty()
    print("editorial os tests passed")
