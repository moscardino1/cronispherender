import importlib.util
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

spec = importlib.util.spec_from_file_location('runner_recovery', Path(__file__).resolve().parents[1] / '.github/scripts/retry_runner_failures.py')
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)
NOW = datetime.fromisoformat('2026-10-05T20:00:00+00:00')
REPO = 'owner/repo'
RUN = {'id': 42, 'status': 'completed', 'conclusion': 'failure', 'run_attempt': 1,
       'head_branch': 'main', 'event': 'schedule', 'head_repository': {'full_name': REPO},
       'path': '.github/workflows/daily-tech-history.yml', 'created_at': '2026-10-05T19:34:47Z'}
JOBS = [{'id': 7, 'runner_id': 0, 'steps': [], 'conclusion': 'cancelled'}]
ANNOTATIONS = {7: [{'message': 'The job was not acquired by Runner of type hosted even after multiple attempts'}]}


def test_recognizes_actual_allocation_failure():
    assert recovery.eligible(RUN, JOBS, ANNOTATIONS, REPO, NOW)


@pytest.mark.parametrize('change', [
    {'run_attempt': 3}, {'status': 'in_progress'}, {'conclusion': 'success'},
    {'head_branch': 'feature'}, {'event': 'pull_request'},
    {'head_repository': {'full_name': 'stranger/fork'}},
    {'path': '.github/workflows/instagram-insights.yml'},
    {'created_at': '2026-10-04T19:00:00Z'},
])
def test_rejects_unsafe_or_expired_runs(change):
    assert not recovery.eligible({**RUN, **change}, JOBS, ANNOTATIONS, REPO, NOW)


@pytest.mark.parametrize('jobs,annotations', [
    ([], ANNOTATIONS),
    ([{**JOBS[0], 'runner_id': 123}], ANNOTATIONS),
    ([{**JOBS[0], 'steps': [{'name': 'Publish', 'status': 'completed'}]}], ANNOTATIONS),
    (JOBS, {7: [{'message': 'Quota exhausted'}]}),
    (JOBS + [{'id': 8, 'steps': [], 'runner_id': 0, 'conclusion': 'cancelled'}], ANNOTATIONS),
])
def test_requires_positive_evidence_no_work_started(jobs, annotations):
    assert not recovery.eligible(RUN, jobs, annotations, REPO, NOW)


def test_toronto_midnight_expires_retry_not_utc_midnight():
    assert recovery.eligible(RUN, JOBS, ANNOTATIONS, REPO, datetime.fromisoformat('2026-10-06T03:59:00+00:00'))
    assert not recovery.eligible(RUN, JOBS, ANNOTATIONS, REPO, datetime.fromisoformat('2026-10-06T04:00:00+00:00'))


def api_for(runs):
    api = Mock()
    def pages(path, key=None, **query):
        if 'daily-tech-history.yml/runs' in path:
            return deepcopy(runs)
        if '/workflows/' in path:
            return []
        if path.endswith('/jobs'):
            return JOBS
        if path.endswith('/annotations'):
            return ANNOTATIONS[7]
        raise AssertionError(path)
    api.pages.side_effect = pages
    api.request.return_value = deepcopy(RUN)
    return api


def test_retries_original_run_once():
    api = api_for([RUN])
    assert recovery.recover(api, REPO, NOW) == [42]
    api.request.assert_any_call('/actions/runs/42/rerun', method='POST')
    assert sum(c.kwargs.get('method') == 'POST' for c in api.request.call_args_list) == 1


@pytest.mark.parametrize('other', [
    {'id': 43, 'status': 'queued', 'event': 'schedule', 'created_at': '2026-10-05T19:40:00Z'},
    {'id': 43, 'status': 'completed', 'event': 'schedule', 'conclusion': 'success', 'created_at': '2026-10-05T19:40:00Z'},
])
def test_skips_when_another_run_is_recovering_or_has_recovered(other):
    api = api_for([RUN, other])
    assert recovery.recover(api, REPO, NOW) == []
    assert all(c.kwargs.get('method') != 'POST' for c in api.request.call_args_list)


def test_concurrent_manual_rerun_wins():
    api = api_for([RUN])
    api.request.side_effect = [RUN, {**RUN, 'status': 'queued', 'run_attempt': 2}]
    assert recovery.recover(api, REPO, NOW) == []
    assert all(c.kwargs.get('method') != 'POST' for c in api.request.call_args_list)


def test_completion_event_cannot_retry_an_unrelated_run():
    api = api_for([RUN])
    assert recovery.recover(api, REPO, NOW, trigger_id=999) == []
    assert not api.request.called


def test_paused_carousel_workflow_never_retried():
    assert not recovery.eligible({**RUN, 'path': '.github/workflows/daily-instagram-posts.yml'}, JOBS, ANNOTATIONS, REPO, NOW)
