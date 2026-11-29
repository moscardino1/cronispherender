import importlib
import json
from datetime import date
from pathlib import Path

import pytest

from tools.wikipedia_origins import seed_for
from tools import taste_engine as taste

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / 'editorial/research/wikipedia_technology_stories.json'


@pytest.fixture
def stories():
    data = json.loads(POOL.read_text())['stories']
    wanted = {'Machine learning', 'Gyroscope', 'Transistor', 'Solar panel', 'Electric battery', 'Lithium-ion battery'}
    chosen = [x for x in data if x['topic'] in wanted]
    assert len(chosen) == 6
    return chosen


def test_abstract_machine_learning_is_last_and_gyroscope_has_cues(stories):
    ranked = taste.rank_pool(stories, [])
    assert ranked[-1]['id'] == 'wikipedia-233488'
    assert ranked[-1]['features']['abstract_only']
    gyro = next(x for x in ranked if x['id'] == 'wikipedia-44125')
    assert gyro['features']['depth_categories']['mechanism']


def test_empty_or_malformed_lead():
    for summary in ('', None, {}, []):
        result = taste.score_story({'summary': summary}, [])
        assert result['score'] == 0 and result['reasons'] == ['no text']


def test_label_validation_and_history_cap(stories):
    with pytest.raises(ValueError): taste.validate_labels({'version': 1, 'labels': [{'id': 'x', 'verdict': 'unknown'}]})
    with pytest.raises(ValueError): taste.validate_labels({'version': 1, 'labels': [{'id': 'x', 'verdict': 'accept'}] * 2})
    labels = [{'id': 'wikipedia-44125', 'verdict': 'reject'}] * 100
    item = next(x for x in taste.rank_pool(stories, labels) if x['id'] == 'wikipedia-44125')
    assert abs(item['features']['history_adjustment']) <= item['score'] * .2 + .001


def test_report_deterministic_and_selection_unchanged(tmp_path):
    before = seed_for(date(2026, 11, 30))
    importlib.reload(taste)
    after = seed_for(date(2026, 11, 30))
    assert before == after
    labels = ROOT / 'editorial/taste/labels.json'
    first, second = tmp_path / 'a.json', tmp_path / 'b.json'
    for path in (first, second):
        taste.main(['--pool', str(POOL), '--labels', str(labels), '--as-of', '2026-11-30', '--output', str(path)])
    assert first.read_bytes() == second.read_bytes()
    report = json.loads(first.read_text())
    assert len(report['ranked']) == 200 and len(report['next_14_scheduled_stories']) == 14
    assert report['labels_count'] == 1
