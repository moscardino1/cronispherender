"""The three daily slots share one renderer and one visual identity."""
from tools.publishing_window import slot_time

EDITIONS = {"after_close": ("After the Close", slot_time("news")),
            "daily_news": ("Daily Brief", slot_time("news")),
            "tech_files": ("Tech Files", slot_time("tech_files")),
            "tech_backup": ("Tech Files", slot_time("origins")),
            "tech_drawn": ("Tech, Drawn", slot_time("tech_drawn"))}


def edition_for(sources):
    editions = {source.get("edition", "after_close") for source in sources}
    if len(editions) != 1 or not editions <= EDITIONS.keys():
        raise ValueError("Sources must belong to one supported reel edition")
    return editions.pop()


def series_for(script):
    edition = script.get("edition", "after_close")
    if edition not in EDITIONS:
        raise ValueError("Unknown reel edition")
    if script.get("manual_reel") and script.get("slot") == "hot":
        return "Hot News"
    return EDITIONS[edition][0]


def marker_for(day, edition, *, slot="news"):
    if slot == "hot":
        return f"[Hot News: {day}]"
    if edition == "tech_backup":
        return f"[Tech Files: {day} / afternoon]"
    return f"[{EDITIONS[edition][0]}: {day}]"
