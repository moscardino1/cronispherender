import os

from tools.image_sources import _clean_image_query, _image_search_queries


def test_clean_image_query_removes_scheduler_prefix_and_source_suffix() -> None:
    query = (
        "Intelligenza artificiale, notizia del giorno: "
        "Why Apple's Lawsuit Against OpenAI Over Devices Spares Jony Ive - Bloomberg.com"
    )
    assert _clean_image_query(query) == "Why Apple's Lawsuit Against OpenAI Over Devices Spares Jony Ive"


def test_ai_slot_image_queries_include_visual_fallbacks() -> None:
    previous = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "tech_signal"
    try:
        queries = _image_search_queries(
            "Intelligenza artificiale, notizia del giorno: "
            "Why Apple's Lawsuit Against OpenAI Over Devices Spares Jony Ive - Bloomberg.com"
        )
    finally:
        if previous is None:
            os.environ.pop("CRONISPHERE_SCHEDULED_SLOT", None)
        else:
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = previous

    assert queries[0] == "Why Apple's Lawsuit Against OpenAI Over Devices Spares Jony Ive"
    assert "OpenAI Apple hardware device" in queries
    assert "AI hardware device design" in queries
    assert "artificial intelligence technology" in queries


def test_night_dossier_image_queries_avoid_generic_people_stock() -> None:
    previous = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "night_dossier"
    try:
        queries = _image_search_queries(
            "Intelligenza artificiale, notizia del giorno: "
            "OpenAI rogue agent discussed by senators - Reuters"
        )
    finally:
        if previous is None:
            os.environ.pop("CRONISPHERE_SCHEDULED_SLOT", None)
        else:
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = previous

    assert queries[0] == "cybersecurity operations center screens no people"
    assert "data center server racks dark no people" in queries
    assert not any("rogue agent" in query.lower() for query in queries[:4])


if __name__ == "__main__":
    test_clean_image_query_removes_scheduler_prefix_and_source_suffix()
    test_ai_slot_image_queries_include_visual_fallbacks()
    test_night_dossier_image_queries_avoid_generic_people_stock()
    print("image source tests passed")
