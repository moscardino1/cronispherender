"""The three daily slots share one renderer and one visual identity."""
from datetime import time

EDITIONS = {"after_close": ("After the Close", time(19, 15)),
            "daily_news": ("Daily Brief", time(19, 15)),
            "tech_files": ("Tech Files", time(11, 30)),
            "tech_backup": ("Tech Files", time(15, 30))}


def edition_for(sources):
    editions = {source.get("edition", "after_close") for source in sources}
    if len(editions) != 1 or not editions <= EDITIONS.keys():
        raise ValueError("Sources must belong to one supported reel edition")
    return editions.pop()


def series_for(script):
    edition = script.get("edition", "after_close")
    if edition not in EDITIONS:
        raise ValueError("Unknown reel edition")
    return EDITIONS[edition][0]


def marker_for(day, edition):
    if edition == "tech_backup":
        return f"[Tech Files: {day} / afternoon]"
    return f"[{EDITIONS[edition][0]}: {day}]"
