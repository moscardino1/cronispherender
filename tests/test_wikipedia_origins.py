from copy import deepcopy
from datetime import date, timedelta
import json
from unittest.mock import patch

import pytest

from tools.wikipedia_origins import START, load_pool, seed_for
from tools.tech_history import CatalogExhausted, build_caption, load_catalog, select_episode
from tools.tech_video_editor import (prepare_episode, require_prepared_episode, require_factual_ceiling,
                                     repair_footage_queries, clarify_shared_subject, validate_scenes, reviewed_facts)
from tools.post_evidence import bind_headline


def test_assignments_are_unique_and_older_retries_do_not_change():
    catalog = load_catalog()
    for day in (date(2026, 10, 25), date(2026, 11, 6)):
        with pytest.raises(CatalogExhausted):
            select_episode(day, catalog)
    episodes = [select_episode(START + timedelta(days=i), catalog) for i in range(200)]
    assert episodes[0][0]['title'] == 'Transistor'
    assert episodes[0][1] == 199 and episodes[-1][1] == 0
    assert len({episode['id'] for episode, _ in episodes}) == 200
    with pytest.raises(CatalogExhausted):
        select_episode(START + timedelta(days=200), catalog)


@pytest.mark.parametrize('mutation', ['duplicate', 'host', 'revision', 'excerpt'])
def test_invalid_pool_provenance_rejected(tmp_path, mutation):
    story = deepcopy(load_pool()[0])
    stories = [story]
    if mutation == 'duplicate':
        stories.append(deepcopy(story))
    elif mutation == 'host':
        story['source']['url'] = 'https://example.com/wiki/Transistor'
    elif mutation == 'revision':
        story['source']['revision_id'] = 0
    else:
        story['summary'] = 'Too short.'
    path = tmp_path / 'pool.json'
    path.write_text(json.dumps({'stories': stories}))
    with pytest.raises(ValueError):
        load_pool(path)


def test_expanded_locked_lead_preserves_summary_and_revision(tmp_path):
    story = deepcopy(load_pool()[0])
    original_source = deepcopy(story['source'])
    story['lead_full'] = story['summary'] + ' An additional sourced sentence explains the device.'
    path = tmp_path / 'pool.json'; path.write_text(json.dumps({'stories': [story]}))
    episode, _ = seed_for(START, path=path)
    assert episode['fact_notes'] == story['lead_full'] == episode['source_snapshot']['text']
    assert episode['source_snapshot']['revision_id'] == original_source['revision_id']
    assert episode['source_snapshot']['license_url'] == original_source['license_url']
    story['lead_full'] = 'A changed account that does not contain the locked summary.' * 5
    path.write_text(json.dumps({'stories': [story]}))
    with pytest.raises(ValueError, match='contain the entire locked summary'):
        load_pool(path)


def test_archived_gyroscope_query_repair_preserves_distinct_shapes():
    from pathlib import Path
    original, _ = select_episode(date(2026, 11, 27), load_catalog())
    path = Path(__file__).parent / 'fixtures/origins_46270063113_draft_1.json'
    scenes = json.loads(path.read_text())['scenes']
    assert len(scenes[1]['visual_queries'][1][0].split()) == 13  # Writer output, before repair.
    with pytest.raises(ValueError, match='Scene 2: Three distinct.*queries='):
        validate_scenes(scenes, reviewed_facts(original), generated_plan=True, word_range=(90, 200))
    repair_footage_queries(scenes, original['fact_notes'])
    clarify_shared_subject(scenes)
    validate_scenes(scenes, reviewed_facts(original), generated_plan=True, word_range=(90, 200))
    for scene in scenes:
        queries = [entry[0].casefold() for entry in scene['visual_queries']]
        assert len(set(queries)) == 3 and all(2 <= len(query.split()) <= 12 for query in queries)


@pytest.mark.parametrize('failed_drafts', [0, 2])
def test_one_sentence_nudge_keeps_hook_and_does_not_redraft(tmp_path, failed_drafts):
    original, _ = seed_for(START)
    passages = [
        'A transistor can switch or amplify electrical signals. It is a building block of electronics, used to control signals and power in an electronic circuit.',
        'A transistor is made from semiconductor material. It usually has at least three terminals that connect it to a circuit. These terminals provide the connections through which signals and power flow.',
        'A voltage or current applied to one pair of terminals controls the current through another pair. This control lets the transistor switch or amplify a signal in a circuit, using its semiconductor material.',
    ]
    assert sum(len(text.split()) for text in passages) == 89
    scenes = [{'headline': 'How a transistor works', 'narration': text,
               'visual_queries': [[f'transistor {suffix}', ['transistor']] for suffix in ('close up', 'in use', 'real world')],
               'visual_note': 'A transistor illustrates the component.',
               'visual_contract': {'must_show': 'A visible transistor on a circuit board',
                                   'context': 'illustrative', 'reject': ['unrelated objects']}} for text in passages]
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
               'filmable': True, 'adds_non_obvious_detail': True, 'issues': [], '_review_model': 'critic/free',
               'scene_evidence': [{'scene': i, 'fact_indices': [1]} for i in range(3)]}
    draft = {'scenes': scenes, '_review_model': 'writer/free'}
    bad = deepcopy(draft)
    bad['scenes'][-1]['narration'] += ' It uses semiconductor material.'
    bad['scenes'][0]['visual_queries'] = []
    responses = [deepcopy(bad) for _ in range(failed_drafts)] + [draft,
                 {'sentence': 'It uses semiconductor material.'}, verdict]
    with patch('tools.openrouter_client.review_json', side_effect=responses) as model:
        episode, _ = prepare_episode(original, tmp_path)
    assert model.call_count == 3 + failed_drafts
    nudge = json.loads(model.call_args_list[failed_drafts + 1].kwargs['user'])
    assert nudge['word_count'] == 89 and nudge['minimum_words'] == 90
    assert episode['scenes'][0]['narration'] == passages[0]
    assert episode['scenes'][-1]['narration'] == passages[-1] + ' It uses semiconductor material.'


@pytest.mark.parametrize('count,target', [(72, 110), (218, 170)])
def test_length_rewrite_receives_numeric_target(tmp_path, count, target):
    original, _ = seed_for(START)
    scenes = deepcopy(original['scenes'])
    for scene in scenes:
        scene['narration'] = ''
    scenes[0]['narration'] = ' '.join(['word'] * count) + '.'
    draft = {'scenes': scenes, '_review_model': 'writer/free'}
    with patch('tools.openrouter_client.review_json', side_effect=[draft, RuntimeError('captured')]) as writer:
        with pytest.raises(RuntimeError, match='captured'):
            prepare_episode(original, tmp_path)
    correction = json.loads(writer.call_args_list[1].kwargs['user'])['corrections'][-1]
    assert f'{count} words' in correction and f'about {target} words' in correction
    assert 'allowed 90-200' in correction


@pytest.mark.parametrize('source_words,expected', [(100, [90, 130]), (400, [135, 150])])
def test_writer_and_reviewer_get_same_source_sensitive_preference(tmp_path, source_words, expected):
    original, _ = seed_for(START)
    draft = {'scenes': deepcopy(original['scenes']), '_review_model': 'writer/free'}
    for scene in draft['scenes']:
        scene['narration'] = ' '.join(['word'] * 32) + '.'
    with patch('tools.tech_video_editor.reviewed_facts', return_value=' '.join(['fact'] * source_words)), \
         patch('tools.tech_video_editor.repair_footage_queries'), \
         patch('tools.tech_video_editor.clarify_shared_subject'), \
         patch('tools.tech_video_editor.validate_scenes'), \
         patch('tools.tech_video_editor.require_caption_sentence_floor'), \
         patch('tools.tech_video_editor.require_factual_ceiling'), \
         patch('tools.tech_video_editor.require_supported_reason'), \
         patch('tools.tech_history.build_caption'), \
         patch('tools.tech_history_branding.cover_contract', return_value={'title': 'A factual title.'}), \
         patch('tools.openrouter_client.review_json', side_effect=[draft, RuntimeError('captured')]) as model:
        with pytest.raises(RuntimeError, match='captured'):
            prepare_episode(original, tmp_path)
    assert json.loads(model.call_args_list[0].kwargs['user'])['policy']['preferred_word_range'] == expected
    assert json.loads(model.call_args_list[1].kwargs['user'])['policy']['preferred_word_range'] == expected


@pytest.mark.parametrize('first_rejected', [None, 'narration', 'proposed_why_it_matters', 'proposed_cover_title'])
def test_wikipedia_seed_must_be_written_and_independently_reviewed(tmp_path, first_rejected):
    original, _ = seed_for(START)
    passages = [
        'A transistor can switch or amplify electrical signals. It is a fundamental building block of modern electronics, used to control signals and power in an electronic circuit.',
        'A transistor is made from semiconductor material. It usually has at least three terminals that connect it to a circuit. These terminals provide the connections through which the electrical signals and power flow.',
        'A voltage or current applied to one pair of terminals controls the current through another pair. This control lets the transistor switch or amplify a signal in an electronic circuit, using its semiconductor material.',
    ]
    scenes = []
    for passage in passages:
        scenes.append({'headline': 'How a transistor works', 'narration': passage,
            'visual_queries': [[f'transistor {suffix}', ['transistor']] for suffix in ('close up', 'circuit board', 'electronic component')],
            'visual_note': 'A transistor on a circuit board illustrates the component.',
            'visual_contract': {'must_show': 'A visible transistor on a circuit board', 'context': 'illustrative', 'reject': ['unrelated objects']}})
    scenes[0]['visual_contract']['must_show'] = 'A visible component on a circuit board'
    scenes[0]['visual_queries'][0][0] = 'transistor animation'
    verdict = {'supported': True, 'clear': True, 'specific_hook': True, 'concrete_payoff': True,
        'filmable': True, 'adds_non_obvious_detail': True, 'issues': [], '_review_model': 'critic/free',
        'scene_evidence': [{'scene': i, 'fact_indices': [1]} for i in range(3)]}
    draft = {'scenes': scenes, '_review_model': 'writer/free'}
    from tools.tech_history_branding import cover_contract
    quotes = {'narration': passages[0], 'proposed_why_it_matters': original['share_reason'],
              'proposed_cover_title': cover_contract({**original, 'scenes': scenes})['title']}
    rejected = {**verdict, 'adds_non_obvious_detail': False, 'issues': [{'scene': 0, 'field': first_rejected or 'narration',
        'quote': quotes[first_rejected or 'narration'], 'defect': 'Use a specific source-supported mechanism rather than a generic definition.'}]}
    responses = [draft, rejected, deepcopy(draft), verdict] if first_rejected else [draft, verdict]
    with patch('tools.openrouter_client.review_json', side_effect=responses) as model:
        episode, review = prepare_episode(original, tmp_path)
    assert model.call_count == (4 if first_rejected else 2)
    writing = json.loads(model.call_args_list[0].kwargs['user'])
    assert 'original_scenes' not in writing  # Research paragraphs are not fixed story beats.
    assert writing['topic'] == original['title'] and original['fact_notes'] in writing['reviewed_facts']
    assert 'Keep the same three factual beats' not in model.call_args_list[0].kwargs['system']
    assert model.call_args_list[1].kwargs['exclude_models'] == ['writer/free']
    if first_rejected is None:
        assert review['attempt'] == 1
        assert (tmp_path / 'editorial_verdict_1.json').is_file()
    from tools.tech_video_editor import numbered_fact_sentences
    review_request = json.loads(model.call_args_list[1].kwargs['user'])
    assert review_request['numbered_facts'] == numbered_fact_sentences(original)
    assert review_request['reviewed_facts'] == original['fact_notes'] + '\n' + '\n'.join(s['narration'] for s in original['scenes'])
    if first_rejected:
        assert review['attempt'] == 2
        assert 'specific source-supported mechanism' in json.loads(model.call_args_list[2].kwargs['user'])['corrections'][-1]
        assert (tmp_path / 'editorial_verdict_2.json').is_file()
    assert review['facts_basis'] == 'wikipedia_snapshot'
    assert 'transistor' in episode['scenes'][0]['visual_contract']['must_show']
    assert 'visible component on a circuit board' in episode['scenes'][0]['visual_contract']['must_show']
    assert all('animation' not in query for query, _ in episode['scenes'][0]['visual_queries'])
    require_prepared_episode(original, episode, review)
    if first_rejected is None:
        from tools.tech_video_editor import InvalidEditorialReview
        rejected_cache = deepcopy(review)
        rejected_cache['verdict'].update(supported=False, issues=[{'scene': 0,
            'field': 'proposed_why_it_matters', 'quote': episode['share_reason'],
            'defect': 'This specific why-it-matters claim is not supported.'}])
        with pytest.raises(ValueError, match='Editorial review rejected') as exc:
            require_prepared_episode(original, episode, rejected_cache)
        assert not isinstance(exc.value, InvalidEditorialReview)
    if first_rejected is None:
        cache = tmp_path / 'editorial_plan.json'
        saved = json.loads(cache.read_text())
        saved['review']['verdict']['scene_evidence'][0] = {'scene': 0, 'quotes': [original['fact_notes'][:60]]}
        cache.write_text(json.dumps(saved))
        with patch('tools.openrouter_client.review_json', side_effect=[deepcopy(draft), deepcopy(verdict)]) as retry:
            prepare_episode(original, tmp_path)
        assert retry.call_count == 2  # Old quote-based verdict is re-prepared, not silently reused.
    caption = build_caption(episode, START.isoformat())
    assert 'Wikipedia contributors' in caption and 'adapted' in caption
    assert original['source_snapshot']['page_url'] in caption and original['source_snapshot']['license_url'] in caption
    review['facts_basis'] = 'source_reviewed_catalog'
    with pytest.raises(ValueError, match='snapshot'):
        require_prepared_episode(original, episode, review)
    episode['scenes'][0]['narration'] += ' It appeared in 9999.'
    with pytest.raises(ValueError, match='number'):
        require_factual_ceiling(episode, original)


def test_headline_cache_is_bound_to_current_source(tmp_path):
    title = 'A transistor amplifies electrical signals.'
    old = {'publisher': 'Wikipedia contributors', 'url': 'https://en.wikipedia.org/w/index.php?oldid=1',
           'text': 'A transistor is a semiconductor that amplifies electrical signals.'}
    current = {**old, 'url': 'https://en.wikipedia.org/w/index.php?oldid=2',
               'text': 'A transistor is a component used to amplify electrical signals.'}
    def verdict(source):
        return {'supported': True, 'source_index': 0, 'passage': source['text'], '_review_model': 'review/free'}
    with patch('tools.openrouter_client.review_json', side_effect=[verdict(old), verdict(current)]) as model:
        bind_headline(title, [old], tmp_path)
        claim = bind_headline(title, [current], tmp_path)
    assert model.call_count == 2
    assert claim['evidence'][0]['url'] == current['url']
    assert claim['evidence'][0]['source_text'] == current['text']
