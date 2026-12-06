"""Offline regressions for the preview-only-selected encryption concept."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from tools import run_tech_drawn_job as worker
from tools import tech_drawn_artifact as artifact
from tools import tech_drawn_authoring as authoring
from tools import tech_drawn_concept as concept
from tools import tech_drawn_render as render
from tools.prepublish_qa import check_drawn_reel


def source(url, text):
    return {'url': url, 'text': text, 'sha256': hashlib.sha256(text.encode()).hexdigest()}


@pytest.fixture
def inputs():
    topic = authoring.select_topic(authoring.load_catalog(), preferred='encryption_quantum')
    narration = [
        'What would a message look like after encryption? Start with readable words before the key changes what someone sees.',
        'Picture a key entering the algorithm box with the message. The box transforms those readable words into a coded result.',
        'Swap one digit in the toy key and the coded result changes. This picture explains the idea of a key.',
        'Factoring large numbers underlies the RSA example. A sufficiently powerful quantum computer could use Shor’s algorithm to factor them.',
        'Google’s report models a future machine. Its requirements have fallen, and the study distinguishes that machine from the devices measured then.',
        'The message becomes ciphertext. Quantum computing threatens arrangements based on factoring, so NIST urges a transition to post quantum standards.',
    ]
    labels = ['MESSAGE', 'KEY', 'CIPHER', 'FACTORING', 'ESTIMATES', 'NEW LOCK']
    anchors = ['readable words', 'algorithm box', 'coded result changes', 'Factoring large', 'future machine', 'post quantum standards']
    plan = {'title': 'How encryption scrambles a message and where quantum computing matters.',
            'question': topic['question'], 'labels': labels,
            'scenes': [{'id': i, 'beat': beat, 'narration': line, 'label': label, 'phrase_anchor': anchor}
                       for i, (beat, line, label, anchor)
                       in enumerate(zip(concept.BEATS, narration, labels, anchors), 1)]}
    passages = [
        'Synthetic passage for testing the first diagram.',
        'Synthetic passage for testing the second diagram.',
        'Synthetic passage for testing the third diagram.',
        'Synthetic passage for testing the RSA diagram.',
        'Synthetic passage for testing the estimate diagram.',
        'Synthetic passage for testing the migration diagram.',
    ]
    sources = [source(topic['sources'][0], ' '.join(passages[:5] + list(concept.CHIP_POOL))),
               source(topic['sources'][1], passages[5])]
    verdict = {key: True for key in ('supported', 'answers_question', 'illustration_relevant', 'title_supported')}
    verdict.update(issues=[], _review_model='reviewer:free',
                   scene_support=[{'scene': i, 'source_url': sources[i == 6]['url'], 'quote': quote}
                                  for i, quote in enumerate(passages, 1)])
    return topic, sources, plan, verdict


@pytest.fixture
def episode(inputs):
    topic, sources, plan, verdict = inputs
    return concept.build_concept_episode(
        topic, sources, authored_at='2026-12-06T12:00:00-05:00',
        writer=lambda **_: {**deepcopy(plan), '_review_model': 'writer:free'},
        reviewer=lambda **_: deepcopy(verdict),
    )


def test_cipher_and_scramble():
    first = concept.encrypt(concept.PLAINTEXT, concept.KEY_A)
    second = concept.encrypt(concept.PLAINTEXT, concept.KEY_B)
    a, b = map(concept.display_hex, (first, second))
    assert a == '9415 0C01 0117 76E8 62F3 031E'
    assert b == 'A1F8 078E 7691 3660 F0DB 61B1'
    assert concept.encrypt(first, concept.KEY_A).decode() == concept.PLAINTEXT
    assert concept.encrypt(first, concept.KEY_B) != concept.PLAINTEXT.encode()
    assert sum(x != y for x, y in zip(a, b)) >= 12
    assert concept.scramble(a, 0, .12) == concept.scramble(a, 0, .12)
    assert concept.scramble(a, 0, .12) != concept.scramble(a, 0, .29)
    assert concept.scramble(a, 1, .29) == a
    assert [i for i, c in enumerate(concept.scramble(a, .2, .14)) if c == ' '] == [4, 9, 14, 19, 24]


@pytest.mark.parametrize('change, reason', [
    (lambda p: p['scenes'][0].update(beat='migrate'), 'beat order'),
    (lambda p: p['scenes'].pop(), 'six concept scenes'),
    (lambda p: p['scenes'].append({}), 'six concept scenes'),
    (lambda p: p['scenes'][0].update(unreviewed=True), 'beat order'),
    (lambda p: p.update(extra=True), 'plan fields'),
    (lambda p: p['scenes'][0].update(narration=p['scenes'][0]['narration'].replace('?', '.')), 'hook question'),
    (lambda p: p['scenes'][-1].update(narration='It becomes ciphertext.', phrase_anchor='ciphertext'), 'answer clause'),
    (lambda p: [s.update(narration='Why then?', label='none', phrase_anchor='') for s in p['scenes']], '90–200'),
    (lambda p: p['scenes'][0].update(narration=p['scenes'][0]['narration'] + ' words' * 200), '90–200'),
    (lambda p: p['scenes'][0].update(label='OTHER'), 'Undeclared'),
    (lambda p: p['scenes'][0].update(phrase_anchor='no match'), 'exactly once'),
    (lambda p: p['scenes'][0].update(narration=p['scenes'][0]['narration'] + ' Readable words.'), 'exactly once'),
    (lambda p: p['scenes'][0].update(label='none'), 'cannot carry'),
])
def test_plan_failures(inputs, change, reason):
    topic, _, plan, _ = inputs
    assert concept.validate_concept_plan(plan, topic) == plan
    change(plan)
    with pytest.raises(ValueError, match=reason):
        concept.validate_concept_plan(plan, topic)


def test_chip_pool_and_stored_provenance(inputs, episode):
    topic, sources, _, _ = inputs
    text = sources[0]['text'].lower().replace(' ', ' \n ')
    concept.validate_chip_pool(topic, {'a': text})
    with pytest.raises(ValueError, match='Chip not found in source'):
        concept.validate_chip_pool(topic, {'a': text.replace('one \n week', 'different')})
    assert render.validate(episode) == episode
    url = sources[0]['url']
    episode['authoring']['source_texts'][url] = sources[0]['text'].replace('ONE WEEK', 'MISSING')
    with pytest.raises(ValueError, match='reviewed hash'):
        render.validate(episode)
    episode['authoring']['source_hashes'][url] = hashlib.sha256(episode['authoring']['source_texts'][url].encode()).hexdigest()
    with pytest.raises(ValueError, match='Chip not found in source'):
        render.validate(episode)


def test_bounded_hook_retry_and_independent_review(inputs):
    topic, sources, plan, verdict = inputs
    no_question = deepcopy(plan)
    no_question['scenes'][0]['narration'] = plan['scenes'][0]['narration'].replace('?', '.')
    writer = Mock(side_effect=[{**no_question, '_review_model': 'writer:free'},
                               {**plan, '_review_model': 'writer:free'}])
    reviewer = Mock(return_value={**verdict, '_review_model': 'writer:free'})
    with pytest.raises(ValueError, match='Independent reviewer'):
        concept.author_concept(topic, sources, writer=writer, reviewer=reviewer)
    assert writer.call_count == 2
    assert reviewer.call_count == 1
    assert reviewer.call_args.kwargs['exclude_models'] == ['writer:free', 'writer']


def test_scene_numbers_still_require_support(inputs):
    topic, sources, plan, verdict = inputs
    plan['scenes'][0]['narration'] += ' Claims mention 1000.'
    with pytest.raises(ValueError, match='numbers absent'):
        concept.author_concept(topic, sources,
                               writer=Mock(return_value={**plan, '_review_model': 'writer:free'}),
                               reviewer=Mock(return_value=verdict))


def test_every_beat_moves_and_label_is_bounded(episode):
    opening = []
    for i, original in enumerate(episode['scenes']):
        scene = {**original, 'label': 'none', 'phrase_anchor': ''}
        bound = {'start': i * 10, 'end': i * 10 + 10}
        frames = [concept.draw_concept_frame(scene, bound, [], bound['start'] + t)
                  for t in (0, .08, .25, .5)]
        assert all(frame.size == (1080, 1920) and frame.mode == 'RGB' for frame in frames)
        assert len({frame.tobytes() for frame in frames}) == 4
        opening.append(hashlib.sha256(frames[0].tobytes()).hexdigest())
    assert len(set(opening)) == len(concept.BEATS)
    scene = episode['scenes'][0]
    bound = {'start': 0, 'end': 10}
    words = [{'text': 'readable', 'start': 1}, {'text': 'words', 'start': 1.2}]
    assert concept.draw_concept_frame(scene, bound, words, 1.5).getbbox()
    with pytest.raises(ValueError, match='Label exceeds diagram width'):
        concept.draw_concept_frame({**scene, 'label': 'W' * 100}, bound, words, 1.5)


@pytest.mark.parametrize('key,value', [('wrong', True), ('kind', 'bogus'), ('preview_required', 'false'),
                                     ('chip_pool', []), ('chip_pool', ['X' * 41])])
def test_bad_catalog_fields(tmp_path, key, value):
    catalog = authoring.load_catalog()
    catalog['topics'][1][key] = value
    path = tmp_path/'catalog.json'
    path.write_text(json.dumps(catalog))
    with pytest.raises(ValueError):
        authoring.load_catalog(path)


def test_catalog_selection_and_phone_rules(tmp_path):
    catalog = authoring.load_catalog()
    assert authoring.select_topic(catalog)['id'] == 'phone_heat'
    assert authoring.select_topic(catalog, preferred='encryption_quantum')['preview_required']
    with pytest.raises(authoring.TopicPoolExhausted):
        authoring.select_topic(catalog, ['phone_heat'])
    for topic_id, used in [('encryption_quantum', ['encryption_quantum']), ('missing', [])]:
        with pytest.raises(ValueError, match='unavailable'):
            authoring.select_topic(catalog, used, preferred=topic_id)
    path = tmp_path/'catalog.json'
    for modify in (lambda c: c[1].pop('chip_pool'), lambda c: c[0].update(chip_pool=['INVALID'])):
        changed = deepcopy(catalog)
        modify(changed['topics'])
        path.write_text(json.dumps(changed))
        with pytest.raises(ValueError):
            authoring.load_catalog(path)


def test_source_hosts_and_publishers(inputs):
    topic, *_ = inputs
    assert render.source_publishers(topic['sources']) == ['Google', 'NIST']
    for host in authoring.HOSTS:
        assert authoring.validate_source_url(f'https://{host}/article')
    for url in ('http://blog.google/a', 'https://google.com/a', 'https://a@blog.google/a',
                'https://blog.google:8443/a', 'https://blog.google/a#fragment'):
        with pytest.raises(ValueError, match='Unapproved'):
            authoring.validate_source_url(url)


def test_capabilities_digest_includes_concept(tmp_path, monkeypatch):
    root = Path(artifact.__file__).resolve().parents[1]
    for name in ('tools/tech_drawn_authoring.py', 'tools/tech_drawn_render.py',
                 'tools/tech_drawn_concept.py', 'tools/tech_drawn_artifact.py',
                 'tools/prepublish_qa.py', 'tools/brand.py', 'editorial/tech_drawn_topics.json'):
        target = tmp_path/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root/name, target)
    monkeypatch.setattr(artifact, '__file__', str(tmp_path/'tools/tech_drawn_artifact.py'))
    previous = artifact.capabilities_digest()
    (tmp_path/'tools/tech_drawn_concept.py').write_text('# changed')
    assert artifact.capabilities_digest() != previous


def test_chosen_preview_is_not_a_weekly_checkpoint(inputs, episode, tmp_path, monkeypatch):
    topic, sources, plan, verdict = inputs
    from tools import openrouter_client
    monkeypatch.setattr(openrouter_client, 'generate_json', lambda **_: {**deepcopy(plan), '_review_model': 'writer:free'})
    monkeypatch.setattr(openrouter_client, 'review_json', lambda **_: deepcopy(verdict))
    monkeypatch.setattr(authoring, 'fetch_source', lambda url: next(s for s in sources if s['url'] == url))
    monkeypatch.setenv('TECH_DRAWN_TOPIC_ID', topic['id'])
    monkeypatch.setenv('PUBLISH_DRAWN', 'false')
    monkeypatch.setenv('REUSE_DRAWN_ARTIFACT', 'false')
    state = Mock()
    state.read_path.return_value = (None, None)
    actual = worker.prepare_episode('2026-12-06', tmp_path, state)
    assert actual['schema_version'] == 3 and render.validate(actual) == actual
    state.retain_episode.assert_not_called()
    monkeypatch.setenv('PUBLISH_DRAWN', 'true')
    with pytest.raises(ValueError, match='must publish from a reviewed preview'):
        worker.prepare_episode('2026-12-06', tmp_path, state)
    monkeypatch.setenv('REUSE_DRAWN_ARTIFACT', 'true')
    (tmp_path/'episode.json').write_text(json.dumps(episode))
    assert worker.prepare_episode('2026-12-06', tmp_path, state) == episode
    monkeypatch.setenv('TECH_DRAWN_TOPIC_ID', 'phone_heat')
    with pytest.raises(ValueError, match='does not match'):
        worker.prepare_episode('2026-12-06', tmp_path, state)


def test_unqualified_restore_ignores_manually_rendered_concept(tmp_path, episode, monkeypatch):
    from tools import reel_checkpoint

    def restore(kind, day, stage):
        (stage/'episode.json').write_text(json.dumps(episode))
        (stage/'narration.mp3').write_bytes(b'stale audio')

    monkeypatch.setattr(reel_checkpoint, 'restore', restore)
    folder = tmp_path/'2026-12-06'
    folder.mkdir()
    worker.restore_weekly(folder.name, folder, None)
    assert not list(folder.iterdir())


def test_encoded_concept_passes_full_publish_qa(episode, tmp_path, monkeypatch):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg unavailable')
    out = tmp_path/'2026-12-06'
    out.mkdir()
    fixture = tmp_path/'encryption.json'
    fixture.write_text(json.dumps(episode))
    tokens = ' '.join(s['narration'] for s in episode['scenes']).split()
    step = 41 / len(tokens)

    def fake_audio(folder, data, reuse):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=42',
                        '-y', str(folder/'narration.mp3')], check=True)
        return ([{'text': token, 'start': i*step, 'end': i*step + .8*step}
                 for i, token in enumerate(tokens)], {'rate': '+0%', 'attempts': []}, [])

    monkeypatch.setattr(render, 'get_audio', fake_audio)
    render.render(fixture, out)
    assert all((out/name).stat().st_size for name in
               ('tech-drawn.mp4', 'script.json', 'caption.txt', 'video_quality.json'))
    assert 'toy demonstration' in (out/'sources.md').read_text()
    assert check_drawn_reel(out)['passed']
    preview = tmp_path/'preview'/'2026-12-06'
    report = render.render(fixture, preview, preview=True)
    assert (report['width'], report['height']) == (540, 960)


@pytest.mark.parametrize('queued', [False, True])
@pytest.mark.parametrize('matching_receipt', [False, True])
def test_delivery_uses_receipted_preview_bytes(episode, tmp_path, monkeypatch, queued, matching_receipt):
    from tools import delivery_queue, reel_checkpoint, tech_history

    today = worker.datetime.now(worker.TZ).date().isoformat()
    folder = tmp_path/'output/tech_drawn'/today
    folder.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    for key, value in {
        'CRONISPHERE_PUBLIC_URL': 'https://example.org',
        'SCHEDULED_POST_SECRET': 'test',
        'GITHUB_TOKEN': 'test',
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'EDITORIAL_DATE': today,
        'TECH_DRAWN_TOPIC_ID': '' if queued else episode['episode_id'],
        'PUBLISH_DRAWN': 'true',
        'REUSE_DRAWN_ARTIFACT': 'false' if queued else 'true',
        'REUSE_DRAWN_RUN_ID': '' if queued else '321',
        'RESTORE_REEL_RUN': '999' if queued else '',
    }.items():
        monkeypatch.setenv(key, value)
    quality = {'sha256': 'video', 'run_report': {'fixture_sha256': 'fixture'}}
    (folder/'episode.json').write_text(json.dumps(episode))
    (folder/'video_quality.json').write_text(json.dumps(quality))
    (folder/'script.json').write_text(json.dumps({'episode': episode}))
    state = Mock()
    state.preview_path.side_effect = lambda run: f'preview/{run}'
    state.read_path.side_effect = lambda path: (
        ({'date': today, 'video_sha256': 'video' if matching_receipt else 'wrong',
          'fixture_sha256': 'fixture'} if path == 'preview/321' else {'approved': True}), None)
    ledger = Mock()
    ledger.read.return_value = (None, None)
    monkeypatch.setattr(worker, 'TechDrawnState', lambda _: state)
    monkeypatch.setattr(worker, 'TechDrawnLedger', lambda _: ledger)
    monkeypatch.setattr(tech_history, 'publication_day_guard', Mock())
    record = {'id': today + '-tech_drawn', 'date': today, 'script': {'episode': episode}, 'source_run_id': '321'}
    monkeypatch.setattr(delivery_queue, 'request', Mock(return_value=record if queued else None))
    monkeypatch.setattr(artifact, 'validate_artifact', Mock(return_value={'script': {'episode': episode}}))
    restore = Mock(return_value=True)
    monkeypatch.setattr(reel_checkpoint, 'restore_run', restore)
    renderer = Mock()
    monkeypatch.setattr(render, 'render', renderer)
    defer = Mock(return_value={'queued': True})
    monkeypatch.setattr(delivery_queue, 'defer', defer)

    if matching_receipt:
        assert worker.main() == {'queued': True}
        defer.assert_called_once()
    else:
        with pytest.raises(ValueError, match='Approved preview does not match'):
            worker.main()
        defer.assert_not_called()
    if queued:
        restore.assert_called_once_with('tech_drawn', today, Path('output/tech_drawn')/today, '321')
    else:
        restore.assert_not_called()
    renderer.assert_not_called()
