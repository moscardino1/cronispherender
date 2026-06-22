from tools.scheduled_posts import _misrepresented_stale_years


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


if __name__ == "__main__":
    test_historical_years_are_allowed()
    test_old_year_presented_as_current_is_rejected()
    print("scheduled quality tests passed")
