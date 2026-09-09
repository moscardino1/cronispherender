import os
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

import tools.image_sources as image_sources
from tools.image_sources import _clean_image_query, _image_identity_key, _image_search_queries, _normalize_image_url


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


def test_normalize_image_url_ignores_size_query_params() -> None:
    assert _normalize_image_url("https://images.pexels.com/photos/123/photo.jpeg?auto=compress&w=1200") == (
        "images.pexels.com/photos/123/photo.jpeg"
    )


def test_image_identity_key_collapses_pexels_url_variants() -> None:
    assert _image_identity_key("https://images.pexels.com/photos/123/photo.jpeg?w=1200", "pexels") == "pexels:123"
    assert _image_identity_key("https://images.pexels.com/photos/123/pexels-photo-123.jpeg?auto=compress", "") == "pexels:123"


def test_fetch_background_images_skips_recent_provider_asset_before_download() -> None:
    previous_history_path = image_sources.IMAGE_HISTORY_PATH
    previous_search = image_sources._search_pexels
    previous_download = image_sources._download_image
    previous_providers = os.environ.get("IMAGE_PROVIDERS")
    previous_output_root = os.environ.get("CRONISPHERE_OUTPUT_ROOT")
    downloaded_urls: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        image_sources.IMAGE_HISTORY_PATH = tmp_path / "image_history.json"
        image_sources.IMAGE_HISTORY_PATH.write_text(
            json.dumps(
                {
                    "images": [
                        {
                            "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                            "provider": "pexels",
                            "url": "https://images.pexels.com/photos/123/photo.jpeg?w=1200",
                            "identity_key": "pexels:123",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        os.environ["IMAGE_PROVIDERS"] = "pexels"
        os.environ["CRONISPHERE_OUTPUT_ROOT"] = str(tmp_path / "output")

        def fake_search(query: str, limit: int) -> list[str]:
            return [
                "https://images.pexels.com/photos/123/pexels-photo-123.jpeg?auto=compress&w=1880",
                "https://images.pexels.com/photos/456/pexels-photo-456.jpeg?auto=compress&w=1880",
            ]

        def fake_download(url: str, destination: Path) -> Path:
            downloaded_urls.append(url)
            Image.new("RGB", (12, 12), color=(20, 30, 40)).save(destination)
            return destination

        image_sources._search_pexels = fake_search
        image_sources._download_image = fake_download
        try:
            paths = image_sources.fetch_background_images("AI data center", count=1, output_dir=tmp_path / "run" / "api")
        finally:
            image_sources._search_pexels = previous_search
            image_sources._download_image = previous_download
            image_sources.IMAGE_HISTORY_PATH = previous_history_path
            if previous_providers is None:
                os.environ.pop("IMAGE_PROVIDERS", None)
            else:
                os.environ["IMAGE_PROVIDERS"] = previous_providers
            if previous_output_root is None:
                os.environ.pop("CRONISPHERE_OUTPUT_ROOT", None)
            else:
                os.environ["CRONISPHERE_OUTPUT_ROOT"] = previous_output_root

    assert len(paths) == 1
    assert downloaded_urls == ["https://images.pexels.com/photos/456/pexels-photo-456.jpeg?auto=compress&w=1880"]


def test_default_image_reuse_window_is_fourteen_days() -> None:
    previous_history_path = image_sources.IMAGE_HISTORY_PATH
    previous_output_root = os.environ.get("CRONISPHERE_OUTPUT_ROOT")
    previous_lookback = os.environ.pop("CRONISPHERE_IMAGE_REUSE_LOOKBACK_DAYS", None)
    previous_token = os.environ.pop("GITHUB_CONTENT_LOG_TOKEN", None)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        now = datetime.now(timezone.utc)
        image_sources.IMAGE_HISTORY_PATH = tmp_path / "image_history.json"
        image_sources.IMAGE_HISTORY_PATH.write_text(
            json.dumps(
                {
                    "images": [
                        {"recorded_at": (now - timedelta(days=10)).isoformat(), "identity_key": "pexels:10"},
                        {"recorded_at": (now - timedelta(days=15)).isoformat(), "identity_key": "pexels:15"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        os.environ["CRONISPHERE_OUTPUT_ROOT"] = str(tmp_path / "output")
        try:
            records = image_sources._recent_image_records()
        finally:
            image_sources.IMAGE_HISTORY_PATH = previous_history_path
            if previous_output_root is None:
                os.environ.pop("CRONISPHERE_OUTPUT_ROOT", None)
            else:
                os.environ["CRONISPHERE_OUTPUT_ROOT"] = previous_output_root
            if previous_lookback is not None:
                os.environ["CRONISPHERE_IMAGE_REUSE_LOOKBACK_DAYS"] = previous_lookback
            if previous_token is not None:
                os.environ["GITHUB_CONTENT_LOG_TOKEN"] = previous_token

    assert {record.get("identity_key") for record in records} == {"pexels:10"}


if __name__ == "__main__":
    test_clean_image_query_removes_scheduler_prefix_and_source_suffix()
    test_ai_slot_image_queries_include_visual_fallbacks()
    test_night_dossier_image_queries_avoid_generic_people_stock()
    test_normalize_image_url_ignores_size_query_params()
    test_image_identity_key_collapses_pexels_url_variants()
    test_fetch_background_images_skips_recent_provider_asset_before_download()
    test_default_image_reuse_window_is_fourteen_days()
    print("image source tests passed")
