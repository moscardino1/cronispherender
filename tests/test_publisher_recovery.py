"""Regressions for the October 28 collisions and ambiguous gateway failures."""
import base64
import importlib.util
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from tools import run_evening_briefing_job as worker
from tools.evening_script import grounded_narration

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("recovery", ROOT / ".github/scripts/dispatch_due_reels.py")
scheduler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scheduler)


def response(code=200, **body):
    return Mock(status_code=code, json=Mock(return_value=body), text=json.dumps(body))


@pytest.fixture
def upload(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "FILES", {"video": ("video.mp4", 100)})
    (tmp_path / "video.mp4").write_bytes(b"approved export")
    ledger = Mock()
    ledger.read.return_value = (None, None)
    params = {"date": "2026-10-28", "edition": "tech_files", "publish": "true"}
    with patch.object(worker.time, "sleep"):
        yield ledger, lambda: worker.upload_artifact("https://publisher.example", {}, params, ledger, tmp_path)


def test_busy_publisher_waits_without_reuploading_the_video(upload):
    ledger, send = upload
    with patch.object(worker.requests, "get", side_effect=[response(publisher_busy=True)] * 15 + [response(publisher_busy=False)]), \
         patch.object(worker.requests, "post", return_value=response(202, job_id="ours")) as post, \
         patch.object(worker, "wait_for_publication", return_value={"published": True}):
        assert send()["published"]
    assert post.call_count == 1


@pytest.mark.parametrize("failure", [response(502), requests.Timeout("lost response")])
def test_gateway_error_after_publication_does_not_publish_again(upload, failure):
    ledger, send = upload
    ledger.read.side_effect = [(None, None), ({"state": "published", "instagram_reel_media_id": "42"}, "sha")]
    with patch.object(worker.requests, "get", return_value=response(publisher_busy=False)), \
         patch.object(worker.requests, "post", side_effect=[failure]) as post:
        assert send()["instagram_reel_media_id"] == "42"
    assert post.call_count == 1


def test_gateway_error_before_acceptance_retries_the_same_export(upload):
    _, send = upload
    with patch.object(worker.requests, "get", return_value=response(publisher_busy=False)), \
         patch.object(worker.requests, "post", side_effect=[response(502), response(202, job_id="ours")]) as post, \
         patch.object(worker, "wait_for_publication", return_value={"published": True}):
        assert send()["published"]
    assert post.call_count == 2


def test_uncertain_intent_is_reconciled_without_a_second_upload(upload):
    ledger, send = upload
    ledger.read.side_effect = [(None, None), ({"state": "publishing"}, "sha")]
    with patch.object(worker.requests, "get", return_value=response(publisher_busy=False)), \
         patch.object(worker.requests, "post", side_effect=[response(502), response(409)]) as post:
        with pytest.raises(RuntimeError, match="uncertain"):
            send()
    assert post.call_args_list[1].args[0].endswith("-reconcile")
    assert "files" not in post.call_args_list[1].kwargs


def test_repeated_gateway_failures_have_a_bounded_upload_budget(upload):
    _, send = upload
    with patch.object(worker.requests, "get", return_value=response(publisher_busy=False)), \
         patch.object(worker.requests, "post", return_value=response(503)) as post:
        with pytest.raises(RuntimeError, match="checkpoint"):
            send()
    assert post.call_count == 3


def test_invalid_render_is_not_retried_as_a_transport_error(upload):
    _, send = upload
    with patch.object(worker.requests, "get", return_value=response(publisher_busy=False)), \
         patch.object(worker.requests, "post", return_value=response(400, error="invalid footage")) as post:
        with pytest.raises(RuntimeError, match="invalid footage"):
            send()
    assert post.call_count == 1


def test_four_valid_source_passages_are_allowed_but_each_id_is_still_checked():
    sources = [{"id": f"s{i}", "newsroom": f"Newsroom {i}", "text":
                "The display has touch sensors. Its glass reduces glare. The hinge steadies the screen. " * 4}
               for i in range(2)]
    refs = [{"source_id": "s0", "evidence_id": "0"}, {"source_id": "s0", "evidence_id": "1"},
            {"source_id": "s1", "evidence_id": "0"}, {"source_id": "s1", "evidence_id": "1"}]
    candidate = {"sentences": [{"text": text, "evidence": refs.copy()} for text in
                 ["The screen responds to touch.", "Its surface cuts glare.",
                  "A hinge steadies the display.", "The sensors sit inside the glass."]]}
    assert len(grounded_narration(candidate, sources)[1][0]["evidence"]) == 4
    candidate["sentences"][0]["evidence"][-1] = {"source_id": "s1", "evidence_id": "999"}
    with pytest.raises(ValueError):
        grounded_narration(candidate, sources)


def test_late_tech_files_retry_excludes_already_published_afternoon_story():
    published = {"state": "published", "narration": "Apple introduced a touchscreen Mac.", "editorial_sources": ["https://example.org/mac"]}
    with patch("tools.evening_publish.ledger_for") as ledger_for:
        ledger_for.return_value.read.side_effect = [(published, "sha"), (None, None), (None, None)]
        narration, urls = worker.published_peer_context("token", "2026-10-28", "tech_files")
    assert "touchscreen" in narration and urls == published["editorial_sources"]
    assert [(c.args[0], c.kwargs.get("slot", "news")) for c in ledger_for.call_args_list] == [
        ("tech_backup", "news"), ("daily_news", "news"), ("daily_news", "hot")]


def test_queue_retry_keeps_exact_validated_script_bytes_and_rejects_another_story(tmp_path):
    queued = {"id": "2026-10-27-tech_files", "date": "2026-10-27", "script":
              {"date": "2026-10-27", "narration": "Approved story.", "sources": [{"url": "original"}]}}
    saved = {**queued["script"], "replay": True, "delivery_queue_id": queued["id"],
             "scene_timing": [{"start": 0, "end": 10}]}
    script_path = tmp_path / "script.json"
    original_bytes = json.dumps(saved, indent=3).encode()
    script_path.write_bytes(original_bytes)
    worker.restore_queue_script(tmp_path, queued)
    assert script_path.read_bytes() == original_bytes
    script_path.write_text(json.dumps({**saved, "narration": "Another story."}))
    worker.restore_queue_script(tmp_path, queued)
    assert json.loads(script_path.read_text()) == {**queued["script"], "delivery_queue_id": queued["id"]}


def test_validated_catchup_export_is_saved_before_transport_and_cannot_replace_another_story(tmp_path):
    from tools.delivery_queue import retain_validated_export
    key = "2026-10-27-news"
    original = {"date": "2026-10-27", "narration": "Approved story.", "sources": [{"url": "original"}]}
    script = {**original, "replay": True, "delivery_queue_id": key}
    (tmp_path / "script.json").write_text(json.dumps(script))
    (tmp_path / "video_quality.json").write_text('{"render_run_id":"123"}')
    queue = Mock()
    record = {"id": key, "date": "2026-10-27", "state": "queued", "script": original, "source_run_id": "100"}
    queue.read.return_value = (record, "sha")
    with patch("tools.delivery_queue.DeliveryQueue", return_value=queue):
        retain_validated_export(tmp_path, key, "token")
        retained = queue.write.call_args.args[0]
        assert retained["source_run_id"] == "123" and retained["script"] == script
        assert retained["state"] == "queued"
        queue.read.return_value = (retained, "new-sha")
        retain_validated_export(tmp_path, key, "token")
        assert queue.write.call_count == 1
        (tmp_path / "script.json").write_text(json.dumps({**script, "narration": "Another story."}))
        with pytest.raises(ValueError, match="different queued story"):
            retain_validated_export(tmp_path, key, "token")
        queue.read.return_value = ({**retained, "state": "published"}, "new-sha")
        retain_validated_export(tmp_path, key, "token")
        assert queue.write.call_count == 1


@pytest.mark.parametrize("active", [False, True])
def test_spacing_holds_saved_delivery_but_allows_one_missing_reel_to_prepare(active):
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    record = {"key": "2026-11-17-origins", "state": "published", "not_before": "2026-11-17T17:00:00-05:00"}
    queued = {"id": "2026-11-17-news", "date": "2026-11-17", "slot": "news",
              "state": "queued", "not_before": "2026-11-17T14:00:00-05:00"}
    def encoded(value):
        return {"content": base64.b64encode(json.dumps(value).encode()).decode(), "sha": "sha"}
    def request(path, **kwargs):
        if path == '/contents/reel-pacing/current.json':
            return encoded(record)
        if path.endswith('/runs'):
            return {"workflow_runs": [{"head_branch": "main", "status": "in_progress"}] if active else []}
        if path == '/contents/reel-delivery-queue':
            return [{"name": queued["id"] + '.json'}]
        if path.endswith('/2026-11-17-news.json'):
            return encoded(queued)
        if path in {'/contents/tech-files/2026-11-17.json', '/contents/hot-news/2026-11-17.json'}:
            return encoded({"date": "2026-11-17", "state": "published", "instagram_reel_media_id": "42"})
        return None
    api = Mock(request=Mock(side_effect=request))
    statuses = scheduler.recover_due(api, datetime.fromisoformat("2026-11-17T14:15:00-05:00"), config)
    assert statuses[0]["status"] == "queued_spacing_wait"
    sent = [call for call in api.request.call_args_list if call.kwargs.get('method') == 'POST']
    assert len(sent) == (0 if active else 1)
    if not active:
        assert 'daily-tech-history.yml' in sent[0].args[0]
        assert sent[0].kwargs['body']['inputs'] == {"publish": "true"}
        assert any(s['status'] == 'recovery_dispatched' for s in statuses)
    assert any(call.kwargs.get('method') == 'PUT' for call in api.request.call_args_list)  # Persist the next eligible time.


def test_stale_news_expires_without_blocking_todays_origins():
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    record = {"id": "2026-11-16-news", "date": "2026-11-16", "slot": "news",
              "state": "queued", "not_before": "2026-11-17T09:00:00-05:00"}
    def encoded(value):
        return {"content": base64.b64encode(json.dumps(value).encode()).decode(), "sha": "sha"}
    def request(path, **kwargs):
        if path.endswith('/runs'):
            return {"workflow_runs": []}
        if path == '/contents/reel-delivery-queue':
            return [{"name": record["id"] + '.json'}]
        if path.endswith('/2026-11-16-news.json'):
            return encoded(record)
        if path in {'/contents/tech-files/2026-11-17.json', '/contents/hot-news/2026-11-17.json'}:
            return encoded({"date": "2026-11-17", "state": "published", "instagram_reel_media_id": "42"})
        return None
    api = Mock(request=Mock(side_effect=request))
    statuses = scheduler.recover_due(api, datetime.fromisoformat("2026-11-17T13:50:00-05:00"), config)
    assert statuses[0]["status"] == "expired"
    sent = [call for call in api.request.call_args_list if call.kwargs.get('method') == 'POST']
    assert len(sent) == 1 and 'daily-tech-history.yml' in sent[0].args[0]
    assert sent[0].kwargs['body']['inputs'] == {"publish": "true"}
    assert record['state'] == 'queued'


@pytest.mark.parametrize("active", [False, True])
def test_watchdog_dispatches_one_saved_episode_and_no_competing_daily_slot(active):
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    records = {f"{day}-{slot}": {"id": f"{day}-{slot}", "slot": slot, "date": day,
               "state": "queued", "not_before": "2026-10-28T12:00:00-04:00"}
               for day, slot in (("2026-10-27", "origins"), ("2026-10-28", "tech_files"))}
    sent = []
    def request(path, *, method="GET", body=None, **params):
        if path.endswith("/runs"):
            return {"workflow_runs": [{"head_branch": "main", "status": "in_progress"}] if active else []}
        if path == "/contents/reel-delivery-queue":
            return [{"name": key + ".json"} for key in records]
        if path.startswith("/contents/reel-delivery-queue/"):
            key = Path(path).stem
            if method == "PUT":
                records[key] = json.loads(base64.b64decode(body["content"]))
                return {}
            return {"content": base64.b64encode(json.dumps(records[key]).encode()).decode(), "sha": "sha"}
        if path.endswith("/dispatches"):
            sent.append(body)
        return None
    api = Mock(request=Mock(side_effect=request))
    now = datetime.fromisoformat("2026-10-28T20:30:00-04:00")
    statuses = scheduler.recover_due(api, now, config)
    assert len(sent) == (0 if active else 1)
    assert all(r["state"] == "queued" for r in records.values())
    if not active:
        assert sent[0]["inputs"]["queue_id"] == "2026-10-28-tech_files"
        scheduler.recover_due(api, now, config)
        assert len(sent) == 1  # The new run is not visible yet; lease protects it.
    else:
        assert all(s["status"] == "already_running" for s in statuses)


def test_future_queue_entry_does_not_block_todays_due_slots():
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    record = {"id": "2026-10-27-origins", "slot": "origins", "date": "2026-10-27",
              "state": "queued", "not_before": "2026-10-29T12:00:00-04:00"}
    def request(path, **kwargs):
        if path.endswith("/runs"):
            return {"workflow_runs": []}
        if path == "/contents/reel-delivery-queue":
            return [{"name": record["id"] + ".json"}]
        if path.startswith("/contents/reel-delivery-queue/"):
            return {"content": base64.b64encode(json.dumps(record).encode()).decode(), "sha": "sha"}
        return None
    api = Mock(request=Mock(side_effect=request))
    now = datetime.fromisoformat("2026-10-28T19:45:00-04:00")
    with patch.object(scheduler, "recover", return_value=[{"slot": "origins", "status": "recovery_dispatched"}]) as recover:
        statuses = scheduler.recover_due(api, now, config)
    assert statuses[0]["status"] == "queued_not_due"
    assert recover.call_count == 2
    assert recover.call_args.kwargs["skip_slots"] == {"origins"}


def test_old_queue_runs_do_not_exhaust_current_origins_budget():
    config = json.loads((ROOT / "editorial/reel_schedule.json").read_text())
    config["slots"] = [slot for slot in config["slots"] if slot["id"] == "origins"]
    old = {"id": "2026-10-30-origins", "slot": "origins", "date": "2026-10-30", "state": "published",
           "source_run_id": "41360362826", "dispatches": ["2026-11-01T21:10:24+00:00"]}
    runs = [
        {"id": 41350636989, "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "failure", "created_at": "2026-11-01T21:10:32Z", "updated_at": "2026-11-01T21:15:50Z"},
        {"id": 41360362826, "event": "workflow_dispatch", "head_branch": "main", "status": "completed", "conclusion": "success", "created_at": "2026-11-01T23:05:32Z", "updated_at": "2026-11-01T23:13:59Z"},
        {"id": 41363854408, "event": "schedule", "head_branch": "main", "status": "completed", "conclusion": "failure", "created_at": "2026-11-01T23:48:00Z", "updated_at": "2026-11-01T23:49:53Z"},
    ]
    posted = []
    def request(path, *, method="GET", body=None, **kwargs):
        if path.endswith("/runs"):
            return {"workflow_runs": runs}
        if path == "/contents/reel-delivery-queue":
            return [{"name": old["id"] + ".json"}]
        if path == "/contents/reel-delivery-queue/" + old["id"] + ".json":
            return {"content": base64.b64encode(json.dumps(old).encode()).decode()}
        if path.endswith("/dispatches"):
            posted.append(body)
        return None
    api = Mock(request=Mock(side_effect=request))
    now = datetime.fromisoformat("2026-11-01T23:50:15+00:00")
    status = scheduler.recover(api, now, config, trigger_id=41363854408)[0]
    assert status["status"] == "recovery_dispatched"
    assert status["attempt"] == 2
    assert status["source_run_id"] == "41363854408"
    assert posted[0]["inputs"]["source_run_id"] == "41363854408"


def test_ambiguous_queue_dispatch_timestamps_do_not_evade_retry_limit():
    record = {"source_run_id": "", "dispatches": ["2026-11-01T21:10:24+00:00"]}
    payload = {"content": base64.b64encode(json.dumps(record).encode()).decode()}
    api = Mock(request=Mock(side_effect=[[{"name": "2026-10-30-origins.json"}], payload]))
    runs = [{"id": i, "event": "workflow_dispatch", "created_at": "2026-11-01T21:10:32Z"} for i in (1, 2)]
    assert scheduler.older_queue_run_ids(api, "origins", "2026-11-01", runs) == set()


@pytest.mark.parametrize('lane', ['origins', 'tech_files', 'daily_news'])
@pytest.mark.parametrize('qa_passes', [True, False])
@pytest.mark.parametrize('clock_free', [True, False])
def test_preparation_queues_validated_export_without_contacting_render(tmp_path, monkeypatch, lane, qa_passes, clock_free):
    """Every producer queues approved work, even with an immediately free clock."""
    from contextlib import ExitStack
    from tools import run_tech_history_job as history
    runner = history if lane == 'origins' else worker
    now = datetime.fromisoformat('2026-11-18T19:00:00-05:00')
    script = {'date': '2026-11-18', 'edition': lane, 'narration': 'Approved reporting.',
              'sources': [{'url': 'https://example.org/report'}]}
    monkeypatch.chdir(tmp_path)
    for name in ['RESTORE_REEL_RUN', 'REPLAY_SOURCE_RUN', 'REUSE_HISTORY_ARTIFACT', 'REUSE_EVENING_ARTIFACT',
                 'DELIVERY_QUEUE_ID', 'EDITORIAL_DATE', 'EVENING_PILOT', 'REPLAY_EVENING']:
        monkeypatch.delenv(name, raising=False)
    for name, value in {'CRONISPHERE_PUBLIC_URL': 'https://publisher.example', 'SCHEDULED_POST_SECRET': 'test',
                        'GITHUB_TOKEN': 'test', 'PUBLISH_HISTORY': 'true', 'PUBLISH_EVENING': 'true',
                        'RECOVER_HISTORY': 'false', 'REEL_EDITION': lane, 'PEXELS_API_KEY': 'test',
                        'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_RUN_ID': '123'}.items():
        monkeypatch.setenv(name, value)
    queue = Mock(read=Mock(return_value=(None, None)))
    ledger = Mock(read=Mock(return_value=(None, None)))
    def render(*args, **kwargs):
        folder = args[2] if lane == 'origins' else args[1]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'script.json').write_text(json.dumps(script))
        (folder / 'video_quality.json').write_text('{"render_run_id":"123"}')
    with ExitStack() as stack:
        def mocked(target, **kwargs):
            return stack.enter_context(patch(target, **kwargs))
        stack.enter_context(patch.object(runner, 'datetime', Mock(now=Mock(return_value=now))))
        stack.enter_context(patch.object(runner, 'wait_for_deployment', side_effect=AssertionError('Render must not be needed')))
        get = stack.enter_context(patch.object(runner.requests, 'get', side_effect=AssertionError('No Render request')))
        post = stack.enter_context(patch.object(runner.requests, 'post', side_effect=AssertionError('No publication')))
        mocked('tools.delivery_queue.request', return_value=None)
        mocked('tools.delivery_queue.DeliveryQueue', return_value=queue)
        mocked('tools.delivery_queue.datetime', new=Mock(now=Mock(return_value=now)))
        mocked('tools.reel_pacing.ready_at', return_value=None if clock_free else now.replace(hour=20, minute=36))
        mocked('tools.reel_checkpoint.restore')
        if lane == 'origins':
            mocked('tools.origins_substitution.read', return_value=None)
            mocked('tools.tech_history_state.HistoryLedger', return_value=ledger)
            mocked('tools.tech_history.select_episode', return_value=({'id': 'history'}, None))
            mocked('tools.tech_video_queue.restore_ready', return_value=False)
            render_call = mocked('tools.tech_history.render_episode', side_effect=render)
            validate = mocked('tools.tech_history_artifact.validate_artifact')
        else:
            mocked('tools.evening_publish.ledger_for', return_value=ledger)
            mocked('tools.evening_publish.datetime', new=Mock(now=Mock(return_value=now)))
            stack.enter_context(patch.object(worker, 'resume_script', return_value=script))
            stack.enter_context(patch.object(worker, 'recent_story_context', return_value=[]))
            render_call = stack.enter_context(patch.object(worker, 'render_with_visual_recovery', side_effect=render))
            validate = stack.enter_context(patch.object(worker, 'validate_artifact'))
        if not qa_passes:
            validate.side_effect = ValueError('bad footage')
            with pytest.raises(ValueError, match='bad footage'):
                runner.main()
            queue.write.assert_not_called()
        else:
            assert runner.main()['queued']
            saved = queue.write.call_args.args[0]
            assert saved['script'] == script and saved['source_run_id'] == '123'
            assert saved['not_before'] == (now.isoformat() if clock_free else '2026-11-18T20:36:00-05:00')
        render_call.assert_called_once()
        get.assert_not_called()
        post.assert_not_called()


@pytest.mark.parametrize('receipt', [None, {'state': 'publishing'},
    {'state': 'published', 'instagram_reel_media_id': '42'}])
def test_origins_restart_reconciles_receipt_without_republishing(receipt):
    from tools import run_tech_history_job as runner
    ledger = Mock(read=Mock(return_value=(receipt, 'sha')))
    with patch.object(runner.time, 'sleep'), \
         patch.object(runner.requests, 'get', return_value=response(job_id='new-process')), \
         patch.object(runner.requests, 'post') as post:
        if receipt and receipt.get('instagram_reel_media_id'):
            assert runner.wait_for_publication('https://publisher.example', {}, 'old-process', ledger, '2026-11-18') == receipt
        else:
            with pytest.raises(RuntimeError, match='restarted'):
                runner.wait_for_publication('https://publisher.example', {}, 'old-process', ledger, '2026-11-18')
        post.assert_not_called()


@pytest.mark.parametrize('condition,expected', [
    ('missed', 'queued_episode_dispatched'),
    ('early', 'queued_episode_dispatched'),
    ('published_today', 'queued_episode_dispatched'),
    ('uncertain_intent', 'queued_episode_dispatched'),
    ('lane_already_filled', 'queued_episode_dispatched'),
    ('active', 'already_running'),
    ('spacing', 'queued_spacing_wait'),
])
def test_ready_history_dispatch_does_not_depend_on_lane_time(condition, expected):
    config = json.loads((ROOT / 'editorial/reel_schedule.json').read_text())
    queued = {'id': '2026-11-19-origins', 'slot': 'origins', 'date': '2026-11-19',
              'state': 'queued', 'not_before': '2026-11-19T20:24:58-05:00'}
    records = {queued['id']: queued}
    if condition == 'lane_already_filled':
        records['2026-11-18-origins'] = {'id': '2026-11-18-origins', 'slot': 'origins',
            'state': 'published', 'delivered_at': '2026-11-20T10:00:00-05:00'}
    sent = []
    def request(path, *, method='GET', body=None, **kwargs):
        if path.endswith('/runs'):
            return {'workflow_runs': [{'head_branch': 'main', 'status': 'in_progress'}]
                    if condition == 'active' else []}
        if path == '/contents/reel-delivery-queue':
            return [{'name': key + '.json'} for key in records]
        if path.startswith('/contents/reel-delivery-queue/'):
            if method == 'PUT':
                records[Path(path).stem] = json.loads(base64.b64decode(body['content']))
                return {}
            return {'content': base64.b64encode(json.dumps(records[Path(path).stem]).encode()).decode(), 'sha': 'sha'}
        if path == '/contents/tech-history/2026-11-20.json' and condition in {'published_today', 'uncertain_intent'}:
            return {'content': base64.b64encode(json.dumps({'state': 'published' if condition == 'published_today' else 'publishing'}).encode()).decode()}
        if path.endswith('/dispatches'):
            sent.append(body)
        return None
    api = Mock(request=Mock(side_effect=request))
    now = datetime.fromisoformat('2026-11-20T13:49:00-05:00' if condition == 'early' else '2026-11-20T13:50:00-05:00')
    statuses = scheduler.recover_queue(api, now, config,
        publish_not_before=now.replace(hour=17) if condition == 'spacing' else None)
    assert statuses[-1]['status'] == expected
    assert len(sent) == (1 if expected == 'queued_episode_dispatched' else 0)
    if sent:
        assert sent[0]['inputs'] == {'publish': 'true', 'queue_id': queued['id']}
        scheduler.recover_queue(api, now, config)
        assert len(sent) == 1  # A lease prevents duplicate delivery before the run appears.


@pytest.mark.parametrize('filename', ['tech-history.mp4', 'evening-briefing.mp4'])
@pytest.mark.parametrize('approved', [True, False])
def test_checkpoint_keeps_approved_export_before_replaceable_clips(tmp_path, monkeypatch, filename, approved):
    from tools import reel_checkpoint as checkpoint
    folder = tmp_path / 'episode'
    (folder / 'stock').mkdir(parents=True)
    metadata = {'script.json': b'{"narration":"Approved speech"}',
                'video_quality.json': json.dumps({'passed': approved}).encode()}
    for name, data in metadata.items():
        (folder / name).write_bytes(data)
    (folder / filename).write_bytes(b'final video' * 5)
    (folder / 'stock/clip_00.mp4').write_bytes(b'raw footage' * 5)
    monkeypatch.setattr(checkpoint, 'LIMIT', sum(map(len, metadata.values())) + 60)
    archive = tmp_path / 'checkpoint.zip'
    checkpoint.pack(folder, archive, 'fixture')
    restored = tmp_path / 'restored'
    checkpoint.unpack(archive.read_bytes(), restored, 'fixture')
    assert (restored / filename).exists() is approved
    assert (restored / 'stock/clip_00.mp4').exists() is not approved
    for name, data in metadata.items():
        assert (restored / name).read_bytes() == data
