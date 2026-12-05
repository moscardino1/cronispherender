from unittest.mock import patch
import pytest

from tools.daily_news_sources import repeated_story, select_reports
from tools.run_evening_briefing_job import recent_story_context


def report(title, url, publisher):
    return {'title': title, 'url': url, 'newsroom': publisher,
            'text': (title + ' A detailed account of the development. ') * 25}


def test_same_event_paraphrase_is_blocked_but_different_nvidia_event_allowed():
    previous = [{'title': 'Nvidia CEO discusses Chinese spying allegations',
                 'editorial_sources': ['https://a.example/old']}]
    assert repeated_story(report('Jensen Huang responds to China espionage allegations',
                                 'https://b.example/new', 'B'), previous)
    assert not repeated_story(report('Nvidia launches new gaming graphics cards',
                                     'https://c.example/gaming', 'C'), previous)
    assert not repeated_story(report('Nvidia China chip export restrictions tighten',
                                     'https://d.example/chips', 'D'), previous)
    assert not repeated_story(report('Nvidia CEO discusses China chip export restrictions',
                                     'https://e.example/chips', 'E'), previous)
    assert repeated_story(report('Entirely different wording', 'https://a.example/old', 'A'), previous)


def test_story_selector_chooses_different_event_after_recent_coverage():
    recent = [{'title': 'Nvidia CEO discusses Chinese spying allegations', 'editorial_sources': []}]
    candidates = [report('Nvidia CEO responds to Chinese spying allegations', 'https://a.example/1', 'A'),
                  report('Jensen Huang addresses China espionage allegations', 'https://b.example/2', 'B'),
                  report('Camera sensor captures sharper night photographs', 'https://c.example/3', 'C'),
                  report('Camera sensor improves night photographs', 'https://d.example/4', 'D')]
    chosen = select_reports(candidates, recent_stories=recent)
    assert {x['newsroom'] for x in chosen} == {'C', 'D'}


def test_named_speaker_does_not_join_floating_city_and_cyberattack_stories():
    floating = report("Palmer Luckey says his SLAB seastead is 'way cooler' than a floating data center", 'https://a.example/city', 'Engadget')
    cyber = report("Palmer Luckey warns AI-powered cyberattacks are outpacing defenses: It's time to start running", 'https://b.example/cyber', 'TechCrunch')
    with pytest.raises(RuntimeError, match='sharing a concrete headline subject'):
        select_reports([floating, cyber])
    matching = report('Palmer Luckey proposes a floating seastead city', 'https://c.example/city', 'The Verge')
    assert {s['url'] for s in select_reports([floating, cyber, matching])} == {floating['url'], matching['url']}


def test_ceo_return_paraphrases_do_not_evade_cooldown_after_name_alias_collapse():
    previous = [{'title': 'Jensen Huang Offers to Return as NVIDIA CEO.'}]
    for title in ('Critics balk at Huang’s wish to return to Nvidia',
                  'Palmer Luckey wants the ousted Nvidia CEO reinstated',
                  'Jensen Huang hopes for a comeback'):
        assert repeated_story(report(title, 'https://a.example/next', 'A'), previous)
    assert not repeated_story(report('Nvidia graphics cards return to stores', 'https://a.example/gpu', 'A'), previous)
    assert not repeated_story(report('Jensen Huang announces a new chip design', 'https://a.example/chip', 'A'), previous)


def test_recent_context_checks_all_lanes_and_previous_week_without_blocking_on_missing_history():
    class FakeLedger:
        def __init__(self, lane):
            self.lane = lane
        def read(self, day):
            if self.lane == 'tech_backup' and day == '2026-11-06':
                return {'state': 'published', 'title': 'A prior story'}, 'sha'
            if self.lane == 'daily_news' and day == '2026-11-05':
                raise RuntimeError('temporary failure')
            return None, None
    with patch('tools.evening_publish.ledger_for', side_effect=lambda lane, token, slot='news': FakeLedger(lane)):
        records = recent_story_context('token', '2026-11-08', 'tech_files')
    assert [r['title'] for r in records] == ['A prior story']
