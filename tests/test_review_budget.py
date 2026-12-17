import base64
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from tools import openrouter_client as client, review_budget as budget, review_retry_state as retry
from tools.evening_script import EditorialRejected
from tools.reel_run_result import report


class Store:
    def __init__(self):
        self.records = {}
        self.conflicts = 0
    def read_path(self, path):
        return dict(self.records.get(path, {})), 'sha' if path in self.records else None
    def write_path(self, path, data, sha):
        if self.conflicts:
            self.conflicts -= 1
            raise RuntimeError('History state HTTP 409')
        self.records[path] = data


@pytest.fixture
def state(monkeypatch):
    store = Store()
    monkeypatch.setattr(budget, '_store', lambda *a: store)
    monkeypatch.setattr(retry, '_store', lambda *a: store)
    monkeypatch.setattr(retry, '_resets', {})
    monkeypatch.setenv('GITHUB_SHA', 'code-one')
    tokens = budget.start('news')
    yield store
    budget.stop(tokens)


def test_failed_http_request_is_counted_and_flushed(state, monkeypatch):
    response = Mock(status_code=429, headers={}, __enter__=Mock(), __exit__=Mock(return_value=False))
    response.__enter__.return_value = response
    monkeypatch.setattr(client.requests, 'post', lambda *a, **k: response)
    monkeypatch.setattr(client, '_check_daily_quota', lambda response: None)
    monkeypatch.setattr(client.time, 'sleep', lambda *a: None)
    with client.review_request_budget():
        client._review_request('key', {}, client.time.monotonic() + 1)
    budget.flush()
    assert state.records[f'/contents/review-budget/{budget._day()}.json']['openrouter']['news'] == 1


def test_flush_retries_conflicts_without_failing(state):
    budget.record_call()
    state.conflicts = 2
    budget.flush()
    assert state.records[f'/contents/review-budget/{budget._day()}.json']['openrouter']['news'] == 1
    state.conflicts = 3
    budget.flush()


def test_review_budget_config_is_consistent_with_schedule():
    config = budget.config()
    lane_shares = config['lane_share']
    schedule_path = Path(__file__).resolve().parents[1] / 'editorial' / 'reel_schedule.json'
    schedule = json.loads(schedule_path.read_text())
    scheduled_lanes = {slot['id'] for slot in schedule['slots']}
    budgeted_lanes = {'news', 'origins', 'tech_files', 'tech_drawn'}

    assert sum(lane_shares.values()) + config['reserve'] == config['daily_limit']
    assert scheduled_lanes & budgeted_lanes <= lane_shares.keys()
    assert config['min_to_start_footage'] <= min(lane_shares.values())
    assert config['deterministic_max_attempts'] == {'visual': 2, 'writer': 2}


def test_remaining_and_reset(state):
    path = f'/contents/review-budget/{budget._day()}.json'
    state.records[path] = {'openrouter': {'news': 299}}
    budget.record_call()
    assert budget.remaining('news') == 0
    with pytest.raises(client.ReviewUnavailable) as exc:
        budget.require_lane_budget('news', 1)
    assert exc.value.provider == 'openrouter' and exc.value.modality == 'vision'
    assert datetime.fromtimestamp(exc.value.reset_at, client.timezone.utc).hour == 0


def test_unreadable_store_is_fail_open(monkeypatch, state):
    monkeypatch.setattr(state, 'read_path', Mock(side_effect=RuntimeError('offline')))
    assert budget.remaining('news') is None
    budget.require_lane_budget('news', 6)


def test_missing_video_provenance_is_classified_as_visual():
    from tools.tech_video_review import MissingVideoProvenance
    assert retry.deterministic_class(MissingVideoProvenance('missing')) == 'visual'


def test_deterministic_attempts_and_clear(monkeypatch, state):
    monkeypatch.setenv('EDITORIAL_DATE', '2026-11-30')
    monkeypatch.setattr('tools.below_bar_report.write_outcome_report', lambda *a: None)
    def failure():
        raise EditorialRejected('rejected')
    for expected in (1, 2):
        with pytest.raises(EditorialRejected):
            report(failure, 'news')
        assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == expected
    monkeypatch.setenv('GITHUB_SHA', 'code-two')
    with pytest.raises(EditorialRejected):
        report(failure, 'news')
    assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == 1
    report(lambda: {'queued': True, 'queue_id': '2026-11-30-news'}, 'news')
    assert state.records['/contents/det-failure/2026-11-30-news.json']['attempts'] == 0


def test_review_unavailable_preserves_existing_hold(monkeypatch, state):
    monkeypatch.setenv('EDITORIAL_DATE', '2026-11-30')
    monkeypatch.setattr('tools.below_bar_report.write_outcome_report', lambda *a: None)
    def unavailable():
        raise client.ReviewUnavailable('unavailable')
    with pytest.raises(client.ReviewUnavailable):
        report(unavailable, 'news')
    assert '/contents/review-retry/2026-11-30-news.json' in state.records
    assert '/contents/det-failure/2026-11-30-news.json' not in state.records


def test_watchdog_hold_is_bound_to_code_and_attempts(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('drain_budget', root / '.github/scripts/dispatch_due_reels.py')
    drain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drain)
    monkeypatch.setenv('GITHUB_SHA', 'current')
    record = {'code_sha': 'current', 'class': 'writer', 'attempts': 1}
    api = Mock(request=Mock(side_effect=lambda *a, **kw: {'content': base64.b64encode(json.dumps(record).encode()).decode()}))
    assert not drain.deterministic_hold(api, '2026-11-30-news')
    record['attempts'] = 2
    assert drain.deterministic_hold(api, '2026-11-30-news')
    record.update({'class': 'visual', 'attempts': 1})
    assert not drain.deterministic_hold(api, '2026-11-30-news')
    record['attempts'] = 2
    assert drain.deterministic_hold(api, '2026-11-30-news')
    record['code_sha'] = 'older'
    assert not drain.deterministic_hold(api, '2026-11-30-news')


def drain_fixture():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('queue_test_fixture', root / 'tests/test_reel_queue_drain.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('kind,attempts', [('visual', 2), ('writer', 2)])
def test_recover_queue_holds_then_new_commit_dispatches(monkeypatch, kind, attempts):
    module = drain_fixture()
    queued = module.episode('2026-11-30', 'origins')
    state = module.State([queued])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': kind, 'attempts': attempts}
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    now = datetime.fromisoformat('2026-11-30T14:00:00-05:00')
    result = module.drain.recover_queue(state, now, module.CONFIG)
    assert result[0]['status'] == 'deterministic_failure_hold' and not state.sent
    monkeypatch.setenv('GITHUB_SHA', 'new-code')
    result = module.drain.recover_queue(state, now, module.CONFIG)
    assert result[0]['status'] == 'queued_episode_dispatched' and len(state.sent) == 1


def test_recover_queue_dispatches_after_first_visual_failure(monkeypatch):
    module = drain_fixture()
    queued = module.episode('2026-11-30', 'origins')
    state = module.State([queued])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 1}
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    result = module.drain.recover_queue(state, datetime.fromisoformat('2026-11-30T14:00:00-05:00'), module.CONFIG)
    assert result[0]['status'] == 'queued_episode_dispatched' and len(state.sent) == 1


def test_recover_holds_then_new_commit_dispatches(monkeypatch):
    module = drain_fixture()
    state = module.State([])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 2}
    slot = next(s for s in module.CONFIG['slots'] if s['id'] == 'origins')
    config = {**module.CONFIG, 'slots': [slot]}
    now = datetime.fromisoformat('2026-11-30T14:00:00-05:00')
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    assert module.drain.recover(state, now, config)[0]['status'] == 'deterministic_failure_hold'
    assert not state.sent
    monkeypatch.setenv('GITHUB_SHA', 'new-code')
    assert module.drain.recover(state, now, config)[0]['status'] == 'recovery_dispatched'
    assert len(state.sent) == 1


def test_recover_dispatches_after_first_visual_failure(monkeypatch):
    module = drain_fixture()
    state = module.State([])
    state.records['/contents/det-failure/2026-11-30-origins.json'] = {
        'code_sha': 'bad-code', 'class': 'visual', 'attempts': 1}
    slot = next(s for s in module.CONFIG['slots'] if s['id'] == 'origins')
    monkeypatch.setenv('GITHUB_SHA', 'bad-code')
    result = module.drain.recover(state, datetime.fromisoformat('2026-11-30T14:00:00-05:00'),
                                  {**module.CONFIG, 'slots': [slot]})
    assert result[0]['status'] == 'recovery_dispatched' and len(state.sent) == 1


def test_actions_both_providers_down_creates_only_recovery_hold(monkeypatch, capsys, state):
    from unittest.mock import MagicMock
    from tools import groq_client

    day = "2026-11-30"
    now = datetime.fromisoformat(day + "T18:00:00-05:00")
    monkeypatch.setenv("EDITORIAL_DATE", day)
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    monkeypatch.setenv("JSON_PRIMARY_PROVIDER", "openrouter")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.delenv("GROQ_JSON_MODEL", raising=False)
    monkeypatch.setattr(client, "_API_KEY", "test")
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setattr(client, "get_available_free_models", lambda: ["example/free:free"])
    monkeypatch.setattr(client, "_filter_rate_limited_models", lambda models: models)
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(retry, "datetime", FixedClock)
    monkeypatch.setattr(client.time, "time", lambda: now.timestamp())
    monkeypatch.setattr(client.time, "sleep", sleep := Mock())
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", Mock())
    real_record = retry.record_unavailable
    monkeypatch.setattr(retry, "record_unavailable",
                        lambda *args, **kwargs: real_record(*args, now=now, **kwargs))
    responses = []
    for wait in (1800, 3600):
        reply = MagicMock(status_code=429, headers=requests.structures.CaseInsensitiveDict({"Retry-After": str(wait)}))
        reply.__enter__.return_value = reply
        responses.append(reply)
    monkeypatch.setattr(client.requests, "post", post := Mock(side_effect=responses))

    with pytest.raises(client.ProvidersUnavailable, match="provider_unavailable") as error:
        report(lambda: client.generate_json(system="JSON", user="Facts"), "news")

    assert [call.args[0] for call in post.call_args_list] == [client._BASE_URL, groq_client.URL]
    sleep.assert_not_called()
    assert error.value.statuses == {"openrouter": "HTTP 429", "groq": "HTTP 429"}
    hold_path = f"/contents/review-retry/{day}-news.json"
    hold = state.records[hold_path]
    assert hold["provider_statuses"] == error.value.statuses
    assert hold["reason"] == "provider_unavailable"
    due = now + timedelta(minutes=35)
    assert datetime.fromisoformat(hold["not_before"]) == due
    assert not any(path.startswith("/contents/reel-delivery-queue") for path in state.records)
    assert "HELD " + day + "-news reason=provider_unavailable" in capsys.readouterr().out

    module = drain_fixture()
    queue = module.State([])
    queue.records[hold_path] = hold
    news = next(slot for slot in module.CONFIG["slots"] if slot["id"] == "news")
    config = {**module.CONFIG, "slots": [news]}
    before_due = module.drain.recover_due(queue, due - timedelta(seconds=1), config)
    assert any(item["status"] == "review_retry_wait" for item in before_due) and not queue.sent
    at_due = module.drain.recover_due(queue, due, config)
    assert any(item["status"] == "recovery_dispatched" for item in at_due) and len(queue.sent) == 1

    # The earlier reset wakes the slot. Groq still has 25 minutes of cooldown.
    assert retry.provider_reset("groq_text") == (now + timedelta(hours=1)).timestamp()
    assert retry.provider_reset("openrouter") == 0  # A text 429 does not close vision.
    monkeypatch.setattr(client.time, "time", lambda: due.timestamp())
    post.reset_mock(side_effect=True)
    post.return_value = Mock(status_code=429, headers={}, json=Mock(return_value={"error": {}}))
    with pytest.raises(client.ProvidersUnavailable) as retried:
        client.generate_json(system="JSON", user="Facts")
    assert retried.value.statuses == {"openrouter": "HTTP 429", "groq": "cooldown"}
    post.assert_called_once()


def test_weekly_provider_hold_retries_only_the_failed_automatic_slot(monkeypatch, state):
    day = "2026-12-12"  # Saturday.
    now = datetime.fromisoformat(day + "T20:50:00-05:00")
    monkeypatch.setenv("GITHUB_RUN_ID", "755")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    unavailable = client.ProvidersUnavailable([("openrouter", "HTTP 429", None), ("groq", "Timeout", None)])
    hold = retry.record_unavailable(day, "tech_drawn", now=now, error=unavailable)
    assert hold["weekly_source_run"] == "755"

    module = drain_fixture()
    slot = next(s for s in module.CONFIG["slots"] if s["id"] == "tech_drawn")
    config = {**module.CONFIG, "slots": [slot]}
    queue = module.State([])
    queue.records.update(state.records)
    original = queue.request
    run = {"id": 755, "head_branch": "main", "status": "completed",
           "conclusion": "failure", "event": "schedule",
           "created_at": day + "T20:40:00-05:00", "updated_at": now.isoformat()}
    monkeypatch.setattr(queue, "request", lambda path, **opts: {"workflow_runs": [run]}
                        if path.endswith("/runs") else original(path, **opts))
    assert module.drain.recover(queue, now, config)[0]["status"] == "review_retry_wait"
    assert not queue.sent
    sunday_sweep = datetime.fromisoformat("2026-12-13T09:50:00-05:00")
    assert module.drain.recover(queue, sunday_sweep, config, editorial_day=day,
                                only_review_holds=True)[0]["status"] == "recovery_dispatched"
    assert queue.sent == [{"publish": "true", "date": day, "recovery": "true", "source_run_id": "755"}]


def test_backup_preview_provider_failure_does_not_hold_origins(monkeypatch, state):
    day = "2026-11-30"
    monkeypatch.setenv("EDITORIAL_DATE", day)
    monkeypatch.delenv("PUBLISH_HISTORY", raising=False)
    monkeypatch.setenv("PUBLISH_EVENING", "false")
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", Mock())

    def unavailable():
        raise client.ProvidersUnavailable([("openrouter", "HTTP 429", None), ("groq", "Timeout", None)])

    with pytest.raises(client.ProvidersUnavailable):
        report(unavailable, "origins")
    assert f"/contents/review-retry/{day}-origins.json" not in state.records


def test_vision_rate_limit_records_recovery_hold_without_groq(monkeypatch, state):
    from unittest.mock import MagicMock
    from tools import groq_client

    day = "2026-11-30"
    monkeypatch.setenv("EDITORIAL_DATE", day)
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setenv("ACTIONS_PROVIDER_FAST_FAIL", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setenv("REVIEW_PRIMARY_PROVIDER", "openrouter")
    monkeypatch.setattr(client, "_DAILY_QUOTA_RESET", 0)
    monkeypatch.setattr(client, "_CACHED_REVIEW_MODELS", {True: ["review/vision:free"]})
    monkeypatch.setattr(groq_client, "generate_json", groq := Mock())
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", Mock())
    reply = MagicMock(status_code=429, headers={"Retry-After": "180"})
    reply.__enter__.return_value = reply
    monkeypatch.setattr(client.requests, "post", post := Mock(return_value=reply))
    with client.review_request_budget(), pytest.raises(client.ReviewUnavailable, match="HTTP 429"):
        report(lambda: client.review_json(system="Review", user="Frame", images=[b"fixture frame"]), "tech_files")
    hold = state.records[f"/contents/review-retry/{day}-tech_files.json"]
    assert (hold["reason"], hold["provider"], hold["modality"]) == ("review_quota", "openrouter", "vision")
    assert not any(path.startswith("/contents/reel-delivery-queue") for path in state.records)
    post.assert_called_once()
    groq.assert_not_called()


def test_metadata_miss_holds_both_slots_and_one_sweep_retries_both(monkeypatch, state, tmp_path, capsys):
    from tools import tech_video_review, youtube_daily
    from tools.white_footage import FootageMetadataNoMatch

    day = "2026-12-16"
    now = datetime.fromisoformat(day + "T15:00:00-05:00")
    monkeypatch.setenv("EDITORIAL_DATE", day)
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", Mock())
    monkeypatch.setattr(youtube_daily, "_recent_stock_video_keys", lambda *args: set())
    monkeypatch.setattr(youtube_daily, "_search_stock_video_candidates", lambda *args, **kwargs: [])
    image_review = Mock(side_effect=AssertionError("image provider forbidden"))
    monkeypatch.setattr(tech_video_review, "review_frames", image_review)
    monkeypatch.setattr(youtube_daily, "_download_stock_video", download := Mock())
    real_record = retry.record_unavailable
    monkeypatch.setattr(retry, "record_unavailable",
                        lambda *args, **kwargs: real_record(*args, now=now, **kwargs))
    story = youtube_daily.DailyStory("evening_briefing", "macOS software", "A Mac follows desktop commands.",
                                     [], day, visual_queries=[("laptop keyboard", ("laptop",))])
    scene = {"visual_queries": story.visual_queries, "metadata_subject": "desktop_workflow"}
    for slot in ("tech_files", "hot"):
        folder = tmp_path / slot
        with pytest.raises(FootageMetadataNoMatch):
            report(lambda: tech_video_review.select_reviewed_clip(
                story, scene, folder, folder / "stock", 0, 6, set()), slot)
        hold = state.records[f"/contents/review-retry/{day}-{slot}.json"]
        assert hold["reason"] == "footage_metadata_no_match"
        assert datetime.fromisoformat(hold["not_before"]) == now + timedelta(minutes=20)

    image_review.assert_not_called()
    download.assert_not_called()
    assert not any("reel-delivery-queue" in path for path in state.records)
    logs = capsys.readouterr().out
    assert f"HELD {day}-tech_files reason=footage_metadata_no_match" in logs
    assert f"HELD {day}-hot reason=footage_metadata_no_match" in logs

    module = drain_fixture()
    queue = module.State([])
    queue.records.update(state.records)
    config = {**module.CONFIG, "slots": [slot for slot in module.CONFIG["slots"]
                                        if slot["id"] in {"tech_files", "hot"}]}
    module.drain.recover_due(queue, now + timedelta(minutes=19), config)
    assert not queue.sent
    results = module.drain.recover_due(queue, now + timedelta(minutes=20), config)
    assert [entry["slot"] for entry in results if entry["status"] == "recovery_dispatched"] == ["tech_files", "hot"]
    assert queue.sent == [{"publish": "true"}, {"publish": "true"}]


def test_opening_preflight_hold_is_deterministic_and_not_a_provider_outage(monkeypatch, state, capsys):
    from tools.white_opening_preflight import OpeningVisualUnfilmable

    day = "2026-12-17"
    monkeypatch.setenv("EDITORIAL_DATE", day)
    monkeypatch.setenv("PUBLISH_EVENING", "true")
    monkeypatch.setattr("tools.below_bar_report.write_outcome_report", Mock())

    def stop():
        raise OpeningVisualUnfilmable()

    with pytest.raises(OpeningVisualUnfilmable):
        report(stop, "tech_files")
    hold = state.records[f"/contents/review-retry/{day}-tech_files.json"]
    assert hold["reason"] == "footage_metadata_no_match"
    assert hold["footage_detail"] == "opening_visual_unfilmable"
    assert hold["retry_exhausted"] is True
    assert f"HELD {day}-tech_files reason=opening_visual_unfilmable next_retry=none_before_expiry" in capsys.readouterr().out
    assert not any("reel-delivery-queue" in path for path in state.records)
