from tools.youtube_daily import DailyStory, build_daily_script


def test_daily_script_has_intro_stories_and_outro() -> None:
    stories = [
        DailyStory(
            slot="market_open",
            topic="Finanza, notizia del giorno: Nvidia cambia il mercato - Reuters",
            caption="La domanda di calcolo modifica margini e potere nella filiera.",
            slides=[],
            published_at="2026-06-23T08:00:00+00:00",
        ),
        DailyStory(
            slot="ai_lunch",
            topic="OpenAI prepara una nuova fase - The Verge",
            caption="Il valore si sposta dal modello alla distribuzione.",
            slides=[],
            published_at="2026-06-23T11:00:00+00:00",
        ),
    ]
    script = build_daily_script(stories, "2026-06-23")

    assert len(script["segments"]) == 4
    assert script["segments"][0]["kind"] == "intro"
    assert script["segments"][1]["headline"] == "Nvidia cambia il mercato"
    assert script["segments"][-1]["kind"] == "outro"
    assert "#Shorts" in script["description"]


if __name__ == "__main__":
    test_daily_script_has_intro_stories_and_outro()
    print("youtube daily tests passed")
