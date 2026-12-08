from datetime import datetime, timedelta, timezone

import pytest

from tools import daily_news_sources, entity_cooldown

NOW = datetime(2026, 12, 7, 20, tzinfo=timezone.utc)


def receipt(title="Attorney General says Nvidia broke no laws.", *, age=20,
            narration="The Attorney General described a recent decision.", edition="daily_news"):
    return {"title": title, "narration": narration, "state": "published",
            "editorial_sources": ["https://example.org/old"], "edition": edition,
            "published_at": (NOW - timedelta(hours=age)).isoformat()}


def report(title, owner="Engadget", slug="new", **fields):
    return {"title": title, "newsroom": owner, "url": f"https://example.org/{slug}",
            "text": title, "edition": "daily_news", "published_at": NOW.isoformat(), **fields}


def test_cooldown_uses_most_recent_published_receipt_and_expires(monkeypatch):
    source = report("Nvidia stock drops 5%")
    history = [receipt(age=45), receipt(), {**receipt(age=1), "state": "queued"}]
    assert entity_cooldown.cooled_subjects(source, history, NOW) == {"nvidia": 20}
    assert entity_cooldown.entity_cooled(source, history, NOW) == (True, "['nvidia'] covered 20h ago")
    assert entity_cooldown.entity_cooled(source, [receipt(age=80)], NOW) == (False, "")
    monkeypatch.setattr(entity_cooldown, "COOLDOWN_HOURS", 0)
    assert entity_cooldown.cooled_subjects(source, history, NOW) == {}
    assert entity_cooldown.entity_cooled(source, history, NOW) == (False, "")


@pytest.mark.parametrize("title, subject, recent", [
    ("Jensen Huang's DOE clearance revoked", "nvidia", receipt()),
    ("Another look at post-quantum encryption", "post_quantum_crypto",
     receipt("NSA urges post-quantum encryption.")),
    ("Gemini updates privacy controls", "google", receipt("Privacy controls reviewed.",
     narration="The story concerns Google. Amazon appears later.")),
])
def test_company_aliases_topics_and_first_narration_sentence(title, subject, recent):
    assert entity_cooldown.cooled_subjects(report(title), [recent], NOW) == {subject: 20}


def test_word_boundaries_and_topic_families():
    assert entity_cooldown.subjects("An applewood product description") == set()
    assert entity_cooldown.subjects("Bitcoin prices and Ethereum") == {"bitcoin_crypto_markets"}
    assert entity_cooldown.subjects("Post-quantum cryptography") == {"post_quantum_crypto"}


def test_new_development_compares_stems_across_matching_receipts():
    source = report("Nvidia to acquire chip startup")
    assert entity_cooldown.entity_cooled(source, [receipt()], NOW) == (False, "new development")
    history = [receipt(), receipt("Nvidia considers an acquisition.", age=40)]
    assert entity_cooldown.entity_cooled(source, history, NOW)[0]
    again = report("Nvidia announces acquisition talks again")
    assert entity_cooldown.entity_cooled(again, history, NOW)[0]
    assert entity_cooldown.entity_cooled(source, [receipt("Apple weighs acquisition."), receipt()], NOW) == (
        False, "new development")


def test_missing_naive_malformed_and_future_timestamps_are_ignored():
    source = report("Nvidia stock drops 5%")
    missing = receipt()
    del missing["published_at"]
    records = [missing, {**receipt(), "published_at": "2026-12-06T20:00:00"},
               {**receipt(), "published_at": "bad"}, receipt(age=-1)]
    assert entity_cooldown.entity_cooled(source, records, NOW) == (False, "")


def candidates():
    return [
        report("NVIDIA faces lawsuit over connector shortages", slug="nvidia-one"),
        report("NVIDIA lawsuit alleges connector shortages", "TechCrunch", "nvidia-two"),
        report("Optical sensor improves robotic mower navigation", slug="mower-one"),
        report("Robotic mower navigation improves with optical sensor", "TechCrunch", "mower-two"),
    ]


@pytest.mark.parametrize("edition", ["daily_news", "tech_files"])
def test_select_reports_cools_before_pair_scoring(edition, capsys):
    pool = [{**source, "edition": edition} for source in candidates()]
    selected = daily_news_sources.select_reports(pool, recent_stories=[receipt(age=10)], now=NOW)
    assert {item["url"].split("/")[-1] for item in selected} == {"mower-one", "mower-two"}
    logs = capsys.readouterr().out
    assert logs.count("Entity cooldown: skipping") == 2
    assert logs.count("Entity cooldown: 2 of 4 candidates cooled (72h)") == 1


def test_conflict_pair_wins_only_when_the_cooldown_is_disabled(monkeypatch):
    monkeypatch.setattr(daily_news_sources, "CONFLICT_BOOST_POINTS", 80)
    pool = candidates()
    selection = daily_news_sources.select_reports(pool, recent_stories=[receipt()], now=NOW)
    assert all("mower" in source["title"] for source in selection)
    monkeypatch.setattr(entity_cooldown, "COOLDOWN_HOURS", 0)
    selection = daily_news_sources.select_reports(pool, recent_stories=[receipt()], now=NOW)
    assert all("NVIDIA" in source["title"] for source in selection)


@pytest.mark.parametrize("unrelated", [False, True])
def test_select_reports_relaxes_if_no_independent_related_fresh_pair(unrelated, capsys):
    pool = candidates()[:2]
    if unrelated:
        pool.extend([report("Robotic mower revealed", slug="mower"),
                     report("Satellite receives microwave antenna", "TechCrunch", "antenna")])
    selected = daily_news_sources.select_reports(pool, recent_stories=[receipt()], now=NOW)
    assert all("NVIDIA" in source["title"] for source in selected)
    assert "Entity cooldown relaxed: not enough fresh candidates; keeping all" in capsys.readouterr().out


def test_fallback_cannot_promote_a_pair_without_corroboration(capsys):
    pool = [report("Nvidia faces scrutiny"), report("Satellite receives antenna", "TechCrunch", "satellite")]
    with pytest.raises(RuntimeError, match="concrete headline subject"):
        daily_news_sources.select_reports(pool, recent_stories=[receipt()], now=NOW)
    assert capsys.readouterr().out.count("Entity cooldown: 1 of 2 candidates cooled (72h)") == 1


def test_forced_and_tech_backup_stories_skip_cooldown(capsys):
    source = {**report("Nvidia stock drops 5%"), "forced": True}
    assert entity_cooldown.entity_cooled(source, [receipt()], NOW) == (False, "")
    pool = [{**item, "forced": True} for item in candidates()[:2]]
    assert all(source["forced"] for source in daily_news_sources.select_reports(pool, recent_stories=[receipt()], now=NOW))
    backup = [{**item, "edition": "tech_backup"} for item in candidates()[:2]]
    assert len(daily_news_sources.select_reports(backup, recent_stories=[receipt()], now=NOW)) == 2
    assert "Entity cooldown: skipping" not in capsys.readouterr().out
