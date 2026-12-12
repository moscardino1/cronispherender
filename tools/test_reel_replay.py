from copy import deepcopy
from datetime import datetime
import hashlib
from io import BytesIO
import json
from unittest.mock import MagicMock, Mock, patch
from zipfile import ZipFile

import pytest

from tools.evening_publish import publication_guard
from tools.reel_replay import archived_sources, validate_replay_source
from tools.test_evening_briefing import artifact, draft, reports

NOW = datetime.fromisoformat("2026-10-21T16:00:00-04:00")


def archived_reports():
    return [{"id": f"s{i}", "edition": "tech_files", "newsroom": room, "publisher": room,
             "author": "Reporter", "title": "Google Gemini reaches Android Auto", "url": url,
             "published_at": "2026-10-20T12:00:00-04:00", "retrieved_at": "2026-10-20T15:00:00-04:00",
             "text": "Original independent reporting about Google Gemini and Android Auto. " * 25}
            for i, (room, url) in enumerate([("Engadget", "https://www.engadget.com/gemini/"),
                                             ("ZDNET", "https://www.zdnet.com/gemini/")])]


def test_ordinary_live_guard_stays_strict_and_replay_is_explicit_and_bounded():
    with pytest.raises(ValueError):
        publication_guard("2026-10-20", now=NOW, edition="tech_files")
    publication_guard("2026-10-20", now=NOW, edition="tech_files", replay=True)
    publication_guard("2026-10-19", now=NOW, edition="daily_news", replay=True)
    for day in ("2026-10-18", "2026-10-21", "2026-10-22"):
        with pytest.raises(ValueError):
            publication_guard(day, now=NOW, edition="daily_news", replay=True)
    with pytest.raises(ValueError):
        publication_guard("2026-10-20", True, now=NOW, replay=True)


def test_archived_reports_are_validated_as_of_their_original_retrieval():
    source = archived_reports()[0]
    assert validate_replay_source(source, "2026-10-20") == source
    for change in ({"retrieved_at": "2026-10-21T15:00:00-04:00"},
                   {"published_at": "2026-10-20T16:00:00-04:00"}, {"author": ""}):
        with pytest.raises(ValueError):
            validate_replay_source({**source, **change}, "2026-10-20")


@pytest.mark.parametrize("tamper", [False, True])
@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("kind", ["tech_files", "tech_backup"])
def test_selected_run_sources_need_original_date_and_valid_checksum(tamper, restore, kind, tmp_path):
    name = f"reel-work-{kind}-2026-10-20-" + "a" * 16
    reports = [{**s, "edition": kind} for s in archived_reports()]
    raw = json.dumps(reports).encode()
    manifest = {"key": name, "provenance": "publish", "files": {"sources.json": {"bytes": len(raw),
                                                        "sha256": hashlib.sha256(raw).hexdigest()}}}
    inner_data = BytesIO()
    with ZipFile(inner_data, "w") as inner:
        inner.writestr("checkpoint.json", json.dumps(manifest))
        inner.writestr("sources.json", raw + b" " if tamper else raw)
    outer_data = BytesIO()
    with ZipFile(outer_data, "w") as outer:
        outer.writestr("checkpoint.zip", inner_data.getvalue())
    listing = Mock()
    listing.json.return_value = {"artifacts": [{"id": 42, "name": name, "expired": False}]}
    download = MagicMock()
    download.__enter__.return_value = download
    download.iter_content.return_value = [outer_data.getvalue()]
    producer = Mock(json=lambda: {"id": 123, "event": "schedule", "display_title": "[publish] Reel"})
    with patch("tools.reel_replay.requests.get", side_effect=[listing, producer, download]):
        kwargs = {"restore_folder": tmp_path} if restore else {}
        if tamper:
            with pytest.raises(ValueError, match="checksum"):
                archived_sources("123", kind, "2026-10-20", "token", "owner/repo", **kwargs)
            assert not (tmp_path / "sources.json").exists()
        else:
            assert archived_sources("123", kind, "2026-10-20", "token", "owner/repo", **kwargs) == reports
            if restore:
                assert json.loads((tmp_path / "sources.json").read_text()) == reports


def test_catch_up_cover_has_original_date_and_ordinary_cover_stays_unchanged(tmp_path):
    from tools.tech_history_branding import render_reel_cover
    with patch("tools.reel_visuals.render_photo_cover") as render:
        render_reel_cover(tmp_path / "frame.jpg", "Gemini In Cars", tmp_path / "cover.jpg",
                          series="Tech Files", original_day="2026-10-20")
    assert render.call_args.kwargs["label"] == "TECH FILES / 20 OCT 2026"


@pytest.mark.parametrize("story_first", [False, True])
def test_receiver_requires_explicit_replay_and_original_date_on_cover(artifact, story_first):
    from tools.evening_render import build_caption, digest
    from tools.evening_publish import validate_artifact
    script = json.loads((artifact / "script.json").read_text())
    script.update(pilot=False, replay=True)
    if story_first:
        script["caption_style"] = "story_first_v1"
    (artifact / "script.json").write_text(json.dumps(script))
    (artifact / "caption.txt").write_text(build_caption(script))
    text = (artifact / "caption.txt").read_text()
    assert text.startswith("CATCH-UP — 2026-09-29") is (not story_first)
    if story_first:
        from tools.brand import first_sentence
        assert text.startswith(first_sentence(script["scenes"][0]["narration"]))
    quality = json.loads((artifact / "video_quality.json").read_text())
    quality.update(script_sha256=digest(artifact / "script.json"), caption_sha256=digest(artifact / "caption.txt"))
    (artifact / "video_quality.json").write_text(json.dumps(quality))
    with pytest.raises(ValueError, match="explicitly requested"):
        validate_artifact(artifact, "2026-09-29")
    with pytest.raises(ValueError, match="original editorial date"):
        validate_artifact(artifact, "2026-09-29", replay=True)
    quality["cover_date"] = "2026-09-29"
    (artifact / "video_quality.json").write_text(json.dumps(quality))
    with patch("tools.video_briefing.verify_media", return_value={"duration": 30}):
        assert validate_artifact(artifact, "2026-09-29", replay=True)["script"]["replay"] is True


def test_only_verified_date_neutral_approved_archive_can_become_a_dated_replay(artifact):
    from tools.run_evening_briefing_job import resume_script
    path = artifact / "script.json"
    script = json.loads(path.read_text())
    sources = deepcopy(script["sources"])
    assert resume_script(artifact, script["date"], "after_close", replay=True) is None
    converted = resume_script(artifact, script["date"], "after_close", replay=True, original_sources=sources)
    assert converted["replay"] is True
    assert converted["narration"] == script["narration"]
    assert converted["fact_review"] == script["fact_review"]
    assert json.loads(path.read_text()) == script  # The reader cannot silently mutate a saved export.
    assert resume_script(artifact, "2026-09-28", "after_close", replay=True, original_sources=sources) is None
    mismatched = deepcopy(sources)
    mismatched[0]["text"] += " Different original report."
    assert resume_script(artifact, script["date"], "after_close", replay=True, original_sources=mismatched) is None
    for field in ["title", "narration", "caption", "question"]:
        changed = {**script, field: script[field] + " Today."}
        path.write_text(json.dumps(changed))
        assert resume_script(artifact, script["date"], "after_close", replay=True, original_sources=sources) is None
    script["fact_review"]["supported"] = False
    path.write_text(json.dumps(script))
    assert resume_script(artifact, script["date"], "after_close", replay=True, original_sources=sources) is None


def test_artifact_storage_retry_discards_partial_bytes_and_renews_download_url():
    import requests
    from tools.reel_checkpoint import download_artifact
    failed = MagicMock()
    failed.__enter__.return_value = failed
    response = requests.Response(); response.status_code = 503
    failed.raise_for_status.side_effect = requests.HTTPError('signed URL must not be logged', response=response)
    partial = MagicMock(); partial.__enter__.return_value = partial
    def chunks(_):
        yield b'partial'
        raise requests.exceptions.ChunkedEncodingError('interrupted')
    partial.iter_content.side_effect = chunks
    complete = MagicMock(); complete.__enter__.return_value = complete
    complete.iter_content.return_value = [b'complete']
    with patch('tools.reel_checkpoint.requests.get', side_effect=[failed, partial, complete]) as get, \
         patch('tools.reel_checkpoint.time.sleep') as sleep:
        assert download_artifact('https://api.github.com/repos/owner/repo/actions/artifacts/42/zip', {}) == b'complete'
    assert get.call_count == 3
    assert [c.args[0] for c in sleep.call_args_list] == [5, 15]


@pytest.mark.parametrize('status,calls', [(403, 1), (404, 1), (503, 3)])
def test_artifact_download_failure_is_bounded_and_does_not_expose_signed_url(status, calls):
    import requests
    from tools.reel_checkpoint import download_artifact
    response = requests.Response(); response.status_code = status
    error = requests.HTTPError('https://storage.invalid/?sig=private', response=response)
    with patch('tools.reel_checkpoint.requests.get', side_effect=error) as get, \
         patch('tools.reel_checkpoint.time.sleep'):
        with pytest.raises(RuntimeError, match='original episode retained') as raised:
            download_artifact('https://api.github.com/repos/owner/repo/actions/artifacts/42/zip', {})
    assert get.call_count == calls
    assert 'private' not in str(raised.value)
