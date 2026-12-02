from datetime import datetime, timedelta, timezone
import json

import pytest

from tools import evening_publish, evening_script, evening_sources, reel_replay
from tools.run_evening_briefing_job import resume_script


class AfterSources(Exception):
    pass


def test_validate_artifact_carries_only_bound_queue_time(tmp_path, monkeypatch):
    monkeypatch.setattr(evening_publish, 'FILES', {})
    recorded = []
    def validate(source, day, *, now=None):
        recorded.append(now or datetime.now(timezone.utc))
        return source
    monkeypatch.setattr(evening_publish, 'validate_source', validate)
    monkeypatch.setattr(evening_publish, 'validate_draft', lambda *a, **k: (_ for _ in ()).throw(AfterSources()))
    real_now = datetime.now(timezone.utc)
    day = real_now.date().isoformat()
    sources = [{'published_at': (real_now - timedelta(hours=4)).isoformat()}]
    gate = real_now - timedelta(hours=3)
    bound = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources}, 'gated_at': gate.isoformat()}
    cases = [(bound, False, True), (None, False, False),
             ({**bound, 'script': {'sources': [{'different': True}]}}, False, False),
             ({**bound, 'date': '2001-01-01'}, False, False), (bound, True, False),
             ({**bound, 'gated_at': (real_now - timedelta(hours=13)).isoformat()}, False, False),
             ({k: v for k, v in bound.items() if k != 'gated_at'}, False, False),
             ({**bound, 'gated_at': 'garbage'}, False, False)]
    for queue, pilot, is_bound in cases:
        script = {'date': day, 'version': evening_publish.VERSION, 'pilot': pilot, 'replay': False, 'sources': sources}
        (tmp_path / 'script.json').write_text(json.dumps(script))
        recorded.clear()
        with pytest.raises(AfterSources):
            evening_publish.validate_artifact(tmp_path, day, pilot=pilot, queued=queue)
        assert len(recorded) == 1
        if is_bound:
            assert recorded[0] == gate
        else:
            assert recorded[0] != gate and abs((datetime.now(timezone.utc) - recorded[0]).total_seconds()) < 60


def test_validate_artifact_rejects_future_source_with_bound_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(evening_publish, 'FILES', {})
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    sources = [{'published_at': (now + timedelta(hours=1)).isoformat()}]
    script = {'date': day, 'version': evening_publish.VERSION, 'pilot': False, 'replay': False, 'sources': sources}
    (tmp_path / 'script.json').write_text(json.dumps(script))
    bound = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources},
             'gated_at': (now - timedelta(hours=3)).isoformat()}
    with pytest.raises(ValueError, match='stale or from the future'):
        evening_publish.validate_artifact(tmp_path, day, queued=bound)


def test_resume_script_uses_carried_source_only_for_bound_queue(tmp_path, monkeypatch):
    calls = []
    def carried(source, day, queue):
        calls.append(('carried', queue))
    def strict(source, day):
        calls.append(('strict', None))
    def replay(source, day):
        calls.append(('replay', None))
    monkeypatch.setattr(evening_publish, 'validate_queued_source', carried)
    monkeypatch.setattr(evening_sources, 'validate_source', strict)
    monkeypatch.setattr(reel_replay, 'validate_replay_source', replay)
    monkeypatch.setattr(evening_script, 'validate_draft', lambda *a, **k: (_ for _ in ()).throw(AfterSources()))
    day = datetime.now(timezone.utc).date().isoformat()
    sources = [{'published_at': datetime.now(timezone.utc).isoformat()}]
    script = {'date': day, 'version': evening_publish.VERSION, 'replay': False, 'edition': 'daily_news',
              'sources': sources, 'fact_review': {'supported': True, 'natural_spoken': True,
              'coherent': True, 'visuals_relevant': True, 'issues': [], 'narration_issues': []}}
    queue = {'state': 'queued', 'slot': 'news', 'date': day, 'script': {'sources': sources}}
    for item, expected in [(queue, 'carried'), (None, 'strict'),
                           ({**queue, 'script': {'sources': [{'other': True}]}}, 'strict'),
                           ({**queue, 'date': '2001-01-01'}, 'strict'), ('not a dict', 'strict')]:
        (tmp_path / 'script.json').write_text(json.dumps(script))
        calls.clear()
        with pytest.raises(AfterSources):
            resume_script(tmp_path, day, 'daily_news', queued=item)
        assert calls == [(expected, item if expected == 'carried' else None)]
    script['replay'] = True
    (tmp_path / 'script.json').write_text(json.dumps(script))
    calls.clear()
    with pytest.raises(AfterSources):
        resume_script(tmp_path, day, 'daily_news', replay=True, queued=queue)
    assert calls == [('replay', None)]
