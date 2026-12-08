import builtins
from datetime import datetime, timedelta, timezone
import re

import pytest

from tools import daily_news_sources as news

NOW = datetime(2026, 12, 2, 16, tzinfo=timezone.utc)  # Wednesday, Toronto.


def article(title, owner, ident, hours=2, edition='daily_news'):
    return {'title': title, 'text': 'Detailed independent reporting explains the subject.',
            'url': f'https://example.test/{ident}', 'newsroom': owner,
            'published_at': (NOW - timedelta(hours=hours)).isoformat(), 'edition': edition}


def chosen(items, **kwargs):
    return {s['url'] for s in news.select_reports(items, now=NOW, **kwargs)}


def capture_scores(monkeypatch, items, *, now=NOW, **kwargs):
    scores = {}
    def intercept(*args, **kw):
        if getattr(kw.get('key'), '__name__', '') == 'score':
            pairs = list(args[0])
            for pair in pairs:
                scores[frozenset(s['url'] for s in pair)] = kw['key'](pair)
            return builtins.max(pairs, **kw)
        return builtins.max(*args, **kw)
    monkeypatch.setattr(news, 'max', intercept, raising=False)
    news.select_reports(items, now=now, **kwargs)
    return scores


def test_max_age_hours_preserves_weekday_weekend_and_explainer_windows():
    assert news.max_age_hours('daily_news', '2026-12-02') == 24
    assert news.max_age_hours('daily_news', '2026-12-06') == 48
    assert news.max_age_hours('tech_files', '2026-12-02') == 48
    assert news.max_age_hours('tech_backup', '2026-12-02') == 48


@pytest.mark.parametrize('edition,now,old_age', [
    ('daily_news', NOW, 22),
    ('daily_news', datetime(2026, 12, 6, 16, tzinfo=timezone.utc), 44),
    ('tech_files', NOW, 44),
])
def test_more_recent_equally_matched_pair_wins(edition, now, old_age):
    older = [article('Falcon telescope stellar discovery', x, f'old-{x}', edition=edition) for x in ['A', 'B']]
    newer = [article('Harbor battery charging breakthrough', x, f'new-{x}', edition=edition) for x in ['C', 'D']]
    for item in older:
        item['published_at'] = (now - timedelta(hours=old_age)).isoformat()
    for item in newer:
        item['published_at'] = (now - timedelta(hours=2)).isoformat()
    assert {s['url'] for s in news.select_reports([*older, *newer], now=now)} == {s['url'] for s in newer}


def test_independent_wider_coverage_wins_and_caps_at_three(monkeypatch):
    widely = [article('Falcon telescope stellar discovery', owner, f'a{owner}') for owner in ['A', 'B', 'C', 'D', 'E', 'F', 'G']]
    narrow = [article('Harbor battery charging breakthrough', owner, f'b{owner}') for owner in ['H', 'I']]
    assert chosen([*widely[:4], *narrow]) <= {s['url'] for s in widely[:4]}
    pair = frozenset(s['url'] for s in widely[:2])
    scores_three = capture_scores(monkeypatch, [*widely[:5], *narrow])
    scores_five = capture_scores(monkeypatch, [*widely, *narrow])
    assert scores_three[pair] == scores_five[pair]


def test_reprints_same_owner_and_generic_words_do_not_add_coverage(monkeypatch):
    pair = [article('Falcon telescope stellar discovery', 'Engadget', 'eng1'),
            article('Falcon telescope stellar discovery', 'TechCrunch', 'tech1')]
    reprints = [article('Falcon telescope stellar discovery', 'Engadget', 'eng2'),
                article('Falcon telescope stellar discovery', 'TechCrunch', 'tech2')]
    generic = article('Technology industry problem update', 'Other', 'generic')
    base = capture_scores(monkeypatch, pair)
    expanded = capture_scores(monkeypatch, [*pair, *reprints, generic])
    key = frozenset(s['url'] for s in pair)
    assert expanded[key] == base[key]


@pytest.mark.parametrize('invalid', ['bad', None, '2026-12-02T12:00:00', '2026-12-02T17:00:00+00:00'])
def test_bad_or_future_timestamps_add_no_recency(monkeypatch, invalid):
    pair = [article('Falcon telescope stellar discovery', 'A', 'a'), article('Falcon telescope stellar discovery', 'B', 'b')]
    pair[0]['published_at'] = invalid
    first = capture_scores(monkeypatch, pair)
    pair[0]['published_at'] = 'bad'
    second = capture_scores(monkeypatch, pair)
    assert first == second


def test_ineligible_pairs_remain_blocked():
    unrelated = [article('Falcon telescope stellar discovery', 'A', 'a'), article('Harbor battery charging breakthrough', 'B', 'b')]
    with pytest.raises(RuntimeError, match='sharing a concrete headline subject'):
        news.select_reports(unrelated, now=NOW)
    with pytest.raises(RuntimeError, match='two independent'):
        news.select_reports(unrelated[:1], now=NOW)


def test_exclusion_and_recent_story_filter_apply_before_coverage(monkeypatch):
    pair = [article('Falcon telescope stellar discovery', 'A', 'a'), article('Falcon telescope stellar discovery', 'B', 'b')]
    excluded = article('Falcon telescope stellar discovery', 'C', 'c')
    repeated = article('Falcon telescope stellar discovery', 'D', 'd')
    monkeypatch.setattr(news, 'repeated_story', lambda s, previous: s['url'] == repeated['url'])
    base = capture_scores(monkeypatch, pair)
    extra = capture_scores(monkeypatch, [*pair, excluded, repeated], excluded_urls=[excluded['url']])
    assert base == extra
    assert chosen([*pair, excluded, repeated], excluded_urls=[excluded['url']]) == {s['url'] for s in pair}


def test_previous_reel_penalty_still_applies(monkeypatch):
    pair = [article('Falcon telescope stellar discovery', 'A', 'a'), article('Falcon telescope stellar discovery', 'B', 'b')]
    baseline = capture_scores(monkeypatch, pair)
    penalized = capture_scores(monkeypatch, pair, previous_reel='Falcon telescope')
    key = frozenset(s['url'] for s in pair)
    assert penalized[key] == baseline[key] - 6


def test_equal_scores_preserve_old_pair_order():
    items = [article('Falcon telescope stellar discovery', owner, owner, hours=2) for owner in ['A', 'B', 'C']]
    ignored = news.ignored_words()
    def old_score(pair):
        def words(source):
            return set(re.findall(r'[a-z]{4,}', (source['title'] + ' ' + source['text'][:1200]).lower())) - ignored
        return len(words(pair[0]) & words(pair[1])) + 50 * len(news.shared_development_words(*pair))
    from itertools import combinations
    old = max(combinations(items, 2), key=old_score)
    assert [s['url'] for s in news.select_reports(items, now=NOW)] == [s['url'] for s in old]


@pytest.mark.parametrize('title,expected', [
    ("NVIDIA's top lawyer says he contradicted CEO Jensen Huang's testimony", True),
    ('OpenAI denies the allegations', True),
    ('The subpoena names Jensen Huang', True),
    ('Apple releases new iPhone case colors', False),
    ('Lawsuit filed over a supplier contract', False),
    ('Why AI Will be banned', False),
    ('OpenAI blocks access', True),
    ('OpenAI releases built-in blocksmith tools', False),
])
def test_conflict_story_requires_a_term_and_named_actor(title, expected):
    assert news.conflict_story(article(title, 'A', 'story')) is expected


def test_conflict_story_looks_at_only_first_600_characters_of_body():
    report = article('NVIDIA updates its policies', 'A', 'test')
    assert news.conflict_story({**report, 'text': 'Regulators opened an investigation.'})
    assert not news.conflict_story({**report, 'text': ' ' * 600 + 'Regulators opened an investigation.'})
    assert not news.conflict_story({**report, 'title': 'New policy details',
                                    'text': 'NVIDIA faces an investigation.'})


def conflict_experiment_pairs(edition='daily_news'):
    ordinary = [article('Harbor battery charging breakthrough', owner, f'ordinary-{owner}', edition=edition)
                for owner in ('A', 'B')]
    conflict = [article('NVIDIA sues Cordova laboratories', owner, f'conflict-{owner}', edition=edition)
                for owner in ('C', 'D')]
    return ordinary, conflict


def test_conflict_boost_breaks_a_tie_and_zero_restores_the_original_pick(monkeypatch, capsys):
    ordinary, conflict = conflict_experiment_pairs()
    candidates = ordinary + conflict
    ordinary_urls = frozenset(item['url'] for item in ordinary)
    conflict_urls = frozenset(item['url'] for item in conflict)

    boosted = capture_scores(monkeypatch, candidates)
    assert chosen(candidates) == conflict_urls
    assert boosted[conflict_urls] - boosted[ordinary_urls] == 160
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith('Conflict boost:')] == [
        'Conflict boost: 2 of 2 selected sources matched (80 pts each)',
    ] * 2

    monkeypatch.setattr(news, 'CONFLICT_BOOST_POINTS', 0)
    unboosted = capture_scores(monkeypatch, candidates)
    assert unboosted[conflict_urls] == unboosted[ordinary_urls]
    assert chosen(candidates) == ordinary_urls
    assert 'Conflict boost:' not in capsys.readouterr().out


@pytest.mark.parametrize('edition,forced', [('daily_news', True), ('tech_files', False), ('tech_backup', False)])
def test_conflict_boost_does_not_apply_to_forced_or_explainer_pairs(edition, forced, capsys):
    ordinary, conflict = conflict_experiment_pairs(edition)
    candidates = [{**item, 'forced': forced} for item in ordinary + conflict]
    assert chosen(candidates) == {item['url'] for item in ordinary}
    assert 'Conflict boost:' not in capsys.readouterr().out


def test_conflict_boost_cannot_make_an_unrelated_or_single_owner_pair_eligible():
    one = article('NVIDIA sues Cordova laboratories', 'A', 'a')
    two = article('OpenAI denies Teller allegations', 'B', 'b')
    assert news.conflict_story(one) and news.conflict_story(two)
    with pytest.raises(RuntimeError, match='sharing a concrete headline subject'):
        chosen([one, two])
    with pytest.raises(RuntimeError, match='two independent'):
        chosen([one, {**one, 'url': two['url']}])


def test_stale_conflict_pair_is_excluded_by_existing_collection_rules(monkeypatch):
    from tests.test_news_source_pool import DAY, entry, fake_sources

    fresh_hosts = ('arstechnica.com', 'www.theverge.com')
    stale_hosts = ('www.wired.com', 'www.theguardian.com')
    records = {host: [entry(host, title='Harbor battery charging breakthrough')] for host in fresh_hosts}
    # Beyond the weekday window and without a third owner for the breaking-news exception.
    records.update({host: [entry(host, age=30, title='NVIDIA sues Cordova laboratories')] for host in stale_hosts})
    calls = fake_sources(monkeypatch, records)
    chosen_reports = news.collect_fresh_reports(DAY, 'daily_news', now=NOW, heat=())
    assert {item['url'] for item in chosen_reports} == {records[host][0]['url'] for host in fresh_hosts}
    assert not any(records[host][0]['url'] in calls for host in stale_hosts)
