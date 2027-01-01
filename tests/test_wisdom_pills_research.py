"""Topic relevance is checked before Wisdom Pills gives research source IDs."""

import pytest

from WISDOMPILLS.pipeline import research


def _feed(monkeypatch, items):
    monkeypatch.setattr(research, "_fetch_wikipedia", lambda *_, **__: (items[:3], {"provider": "wikipedia"}))
    monkeypatch.setattr(research, "_fetch_google_news_rss", lambda *_, **__: (items[3:6], {"provider": "news"}))
    monkeypatch.setattr(research, "_fetch_hacker_news", lambda *_, **__: (items[6:], {"provider": "hn"}))


def _item(title, snippet=""):
    return {"title": title, "snippet": snippet, "provider": "fixture", "url": "https://example.test/" + title.replace(" ", "-")}


def test_microwave_wifi_research_rejects_wrong_seven_sources(monkeypatch, capsys):
    items = [_item("Coaxial cable"), _item("Dishwasher"), _item("iCarly season 1"),
             _item("Yonkers Times business internet advert"), _item("How-To Geek 160MHz Wi-Fi hack"),
             _item("Techlicious Bluetooth pairing"), _item("BBC village Wi-Fi in the rain")]
    _feed(monkeypatch, items)
    with pytest.raises(research.ResearchOffTopic, match="microwave") as exc:
        research.research_topic("Why the Wi-Fi drops when the microwave runs")
    assert exc.value.surviving == 2
    assert len(exc.value.dropped_titles) == 5
    assert "Dishwasher" in capsys.readouterr().out


def test_relevant_research_keeps_sources_and_contiguous_ids(monkeypatch):
    items = [_item("Microwave oven disrupts Wi-Fi", "2.45 GHz overlap"),
             _item("Dishwasher"), _item("Wi-Fi interference from microwave ovens"),
             _item("Why microwave leakage affects Wi-Fi channels")]
    _feed(monkeypatch, items)
    result = research.research_topic("Why the Wi-Fi drops when the microwave runs")
    assert [item["id"] for item in result["sources"]] == ["S1", "S2", "S3"]
    assert result["dropped_titles"] == ["Dishwasher"]
    assert result["topic_anchors"] == ["wifi", "microwave"]


def test_qr_code_main_noun_is_anchored_and_three_code_sources_pass(monkeypatch):
    items = [_item("QR code error correction explained"),
             _item("How a torn QR code still works"),
             _item("Scanning a damaged QR code"),
             _item("A torn corner on a paper sheet"),
             _item("How wireless routers choose channels")]
    _feed(monkeypatch, items)
    result = research.research_topic("Why a QR code still scans when a corner is torn off")
    assert result["topic_anchors"][0] == "code"
    assert result["anchor_counts"]["code"] == 3
    assert [item["id"] for item in result["sources"]] == ["S1", "S2", "S3", "S4"]
    assert result["dropped_titles"] == ["How wireless routers choose channels"]


def test_undersea_cables_match_singular_and_plural_stems(monkeypatch):
    items = [_item("Undersea internet cables connect continents"),
             _item("How one submarine cable is repaired"),
             _item("Fiber cables carry ocean traffic"),
             _item("Internet access in a city")]
    _feed(monkeypatch, items)
    result = research.research_topic("How undersea internet cables carry data")
    assert result["topic_anchors"][0] == "cable"
    assert result["anchor_counts"]["cable"] == 3
    assert [item["id"] for item in result["sources"]] == ["S1", "S2", "S3", "S4"]


def test_total_sources_do_not_substitute_for_three_on_one_anchor(monkeypatch):
    items = [_item("QR code structure"), _item("QR code formats"),
             _item("A torn corner on paper"), _item("Why corners tear")]
    _feed(monkeypatch, items)
    with pytest.raises(research.ResearchOffTopic):
        research.research_topic("Why a QR code still scans when a corner is torn off")
