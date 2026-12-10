"""Source-backed authoring checks for the Tech, Drawn experiment.

This module never calls a paid model. Production publication must only use a
fixture that has passed both this structural check and independent fact review.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'editorial/tech_drawn_topics.json'
MAX_REVIEW_WRITER_RETRIES = 1
REVIEW_FLAGS = ('supported', 'answers_question', 'illustration_relevant', 'title_supported')
HOOK_REPAIR_SYSTEM = 'You rewrite one narration line for a Tech, Drawn reel. Return only JSON with the key narration.'
HOSTS = {'developer.android.com', 'support.apple.com', 'support.google.com',
         'www.nist.gov', 'csrc.nist.gov', 'blog.google', 'research.google', 'arxiv.org'}
ASSETS = {'phone','chip','battery','router','packet','server','cable','game_dot','gauge','heat_wave','arrow','protection'}
ACTIONS = {'reveal','slide','pulse','draw_path','cross_section','before_after'}
PARAMS = {'reveal': {'opacity'}, 'pulse': {'scale'}, 'slide': {'from','to'},
          'draw_path': {'points'}, 'cross_section': set(), 'before_after': {'state_from','state_to'}}
TARGET_ACTIONS = {'reveal': {'label','protection'}, 'pulse': {'chip'}, 'slide': {'phone'},
                  'draw_path': {'arrow'}, 'cross_section': {'phone'}, 'before_after': {'chip','gauge','game_dot'}}
STATES = {'chip': {'high','low'}, 'gauge': {'low','medium','high'}, 'game_dot': {'smooth','stepped'}}


def finite_number(value, minimum, maximum):
    return type(value) in (int,float) and math.isfinite(value) and minimum <= value <= maximum


def point(value):
    return isinstance(value,list) and len(value)==2 and all(finite_number(x,0,1) for x in value)


class TopicPoolExhausted(RuntimeError):
    pass


class NeedsAsset(ValueError):
    """Asset additions require reviewed renderer code and tests."""


def load_catalog(path=CATALOG):
    data=json.loads(Path(path).read_text())
    if data.get('version') != 1 or not isinstance(data.get('topics'),list):
        raise ValueError('Invalid Tech, Drawn topic catalog')
    seen=set()
    required={'id','question','angle','sources','status','used_date'}
    optional={'kind','chip_pool','preview_required'}
    for item in data['topics']:
        if (not isinstance(item,dict) or not required <= item.keys() <= required | optional
                or not re.fullmatch(r'[a-z0-9_]{1,64}',str(item['id'])) or item['id'] in seen
                or item['status'] not in {'available','used'} or not item['sources']):
            raise ValueError('Invalid Tech, Drawn topic entry')
        kind=item.get('kind','phone')
        if kind not in ('phone','concept') or type(item.get('preview_required',False)) is not bool:
            raise ValueError('Invalid Tech, Drawn topic entry')
        chips=item.get('chip_pool')
        if kind=='concept':
            if (not isinstance(chips,list) or not 1<=len(chips)<=8
                    or any(not isinstance(chip,str) or not 3<=len(chip.strip())<=40 for chip in chips)):
                raise ValueError('Invalid concept chip pool')
        elif 'chip_pool' in item:
            raise ValueError('Phone topics cannot specify a chip pool')
        seen.add(item['id'])
        for url in item['sources']:
            validate_source_url(url)
    return data


def select_topic(catalog, used_ids=(), preferred=None):
    used=set(used_ids)
    for topic in catalog['topics']:
        if topic['status']!='available' or topic['id'] in used:
            continue
        if topic['id']==preferred or (preferred is None and not topic.get('preview_required',False)):
            return deepcopy(topic)
    if preferred is not None:
        raise ValueError(f'Chosen Tech, Drawn topic is unavailable: {preferred}')
    raise TopicPoolExhausted('::error::Tech, Drawn topic pool exhausted; add reviewed sourced topics')


def validate_source_url(url):
    parsed=urlsplit(str(url))
    if (parsed.scheme!='https' or parsed.hostname not in HOSTS or parsed.username or parsed.password
            or parsed.port not in (None,443) or parsed.fragment):
        raise ValueError('Unapproved Tech, Drawn source URL')
    return url


def fetch_source(url):
    """Fetch only explicitly approved documentation hosts with bounded redirects."""
    original=validate_source_url(url)
    for _ in range(4):
        validate_source_url(url)
        with requests.get(url, headers={'User-Agent':'CronisphereNews/1.0 (source checking)'},
                          timeout=(5,25),stream=True,allow_redirects=False) as response:
            if response.is_redirect:
                url=urljoin(url,response.headers['Location']); continue
            response.raise_for_status()
            chunks=[]; total=0
            for chunk in response.iter_content(65536):
                total += len(chunk)
                if total > 6_000_000: raise ValueError('Source exceeds download limit')
                chunks.append(chunk)
            soup=BeautifulSoup(b''.join(chunks),'html.parser')
            for node in soup(['script','style','nav','footer','header']): node.decompose()
            body=soup.select_one('main') or soup.select_one('article') or soup
            text=' '.join(body.get_text(' ',strip=True).split())[:16000]
            if len(text)<500: raise ValueError('Source document is too short for fact review')
            return {'url':original,'resolved_url':url,'text':text,'sha256':hashlib.sha256(text.encode()).hexdigest()}
    raise ValueError('Too many source redirects')


def normalized_words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?",str(text).lower())


def canonical_model(model):
    return str(model).removeprefix('groq/').removesuffix(':free')


def anchor_index(narration, phrase):
    words=normalized_words(narration); needle=normalized_words(phrase)
    matches=[i for i in range(len(words)-len(needle)+1) if needle and words[i:i+len(needle)]==needle]
    if len(matches)!=1: raise ValueError('Phrase anchor must match exactly once within its scene')
    return matches[0]


def validate_plan(plan, topic):
    if not isinstance(plan,dict) or set(plan)!={'title','question','labels','scenes'}:
        raise ValueError('Invalid authored plan fields')
    if plan['question'] != topic['question'] or not isinstance(plan['title'],str) or not plan['title'].strip():
        raise ValueError('Authored plan title or question is invalid')
    title = plan['title'].strip()
    if not 3 <= len(title.split()) <= 24 or not title.endswith(('.', '!', '?')):
        raise ValueError('Drawn cover requires a complete factual title of 3–24 words with final punctuation')
    labels=plan['labels']
    if (not isinstance(labels,list) or not labels or len(labels)>8
            or any(not isinstance(x,str) or not re.fullmatch(r'[A-Z]+(?: [A-Z]+){0,2}',x) for x in labels)
            or len(labels)!=len(set(labels))):
        raise ValueError('Scene labels must be an explicit enum of one to three uppercase words')
    scenes=plan['scenes']
    if not isinstance(scenes,list) or not 4 <= len(scenes) <= 8: raise ValueError('Expected four to eight scenes')
    count=0; persistent=None
    for index,scene in enumerate(scenes,1):
        if (not isinstance(scene,dict) or set(scene)!={'id','narration','base_state','events','phrase_anchor'}
                or type(scene['id']) is not int or scene['id']!=index):
            raise ValueError('Invalid scene fields or order')
        narration=scene['narration']
        if not isinstance(narration,str) or not narration.strip(): raise ValueError('Missing scene narration')
        count += len(narration.split())
        state=scene['base_state']
        if not isinstance(state,dict) or set(state)!={'persistent_id','label','heat','game','cross_section','protection','chip_activity'}:
            raise ValueError('Invalid base state')
        target=state['persistent_id']
        if not isinstance(target,str) or target not in ASSETS: raise NeedsAsset(f'{target!r} needs_asset: add a reviewed renderer drawing function and tests')
        if persistent is None: persistent=target
        if target != persistent: raise ValueError('Persistent object must be identical across scenes')
        if state['label'] not in labels and state['label']!='none': raise ValueError('Undeclared scene label')
        if not isinstance(state['heat'],str) or not isinstance(state['game'],str) or state['heat'] not in {'low','medium','high'} or state['game'] not in {'smooth','stepped'}:
            raise ValueError('Invalid diagram state')
        if type(state['cross_section']) is not bool or type(state['protection']) is not bool or not isinstance(state['chip_activity'],str) or state['chip_activity'] not in {'high','low'}:
            raise ValueError('Invalid persistent diagram state')
        anchor=scene['phrase_anchor']
        if state['label']!='none': anchor_index(narration,anchor)
        elif anchor not in ('',None): raise ValueError('Unlabelled scene cannot carry an anchor')
        if not isinstance(scene['events'],list) or len(scene['events'])>8: raise ValueError('Invalid scene events')
        if state['label']!='none' and not any(isinstance(e,dict) and e.get('action')=='reveal' and e.get('target')=='label' for e in scene['events']):
            raise ValueError('Labelled scenes require a label reveal')
        for event in scene['events']:
            if not isinstance(event,dict) or set(event)!={'action','target','start_fraction','end_fraction','params'}:
                raise ValueError('Invalid event fields')
            if not isinstance(event['target'],str) or event['target'] not in ASSETS | {'label'}: raise NeedsAsset(f"{event['target']!r} needs_asset: add a reviewed renderer drawing function and tests")
            action=event['action']; target=event['target']; params=event['params']
            if not isinstance(action,str) or action not in ACTIONS: raise ValueError('Unknown diagram action')
            if target not in TARGET_ACTIONS[action]: raise NeedsAsset(f'{target!r} needs_asset: unsupported action target')
            a,b=event['start_fraction'],event['end_fraction']
            if any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)) or not 0<=a<b<=1:
                raise ValueError('Invalid event times')
            if not isinstance(params,dict) or set(params)!=PARAMS[action]: raise ValueError('Invalid event parameters')
            if action=='reveal' and not finite_number(params['opacity'],0,1): raise ValueError('Invalid opacity')
            if action=='pulse' and not finite_number(params['scale'],1,1.05): raise ValueError('Invalid pulse')
            if action=='slide' and not all(point(params[x]) for x in ('from','to')): raise ValueError('Invalid slide')
            if action=='draw_path' and (not isinstance(params['points'],list) or not 2<=len(params['points'])<=8
                                        or not all(point(p) for p in params['points'])): raise ValueError('Invalid path')
            if action=='before_after' and any(not isinstance(params[x],str) or params[x] not in STATES[target] for x in ('state_from','state_to')):
                raise ValueError('Invalid before/after state')
    if not 90<=count<=200: raise ValueError('Narration must contain 90–200 words')
    if '?' not in scenes[0]['narration']: raise ValueError('Opening scene must contain a hook question')
    if len(normalized_words(scenes[-1]['narration']))<5: raise ValueError('Final scene needs an answer clause')
    return plan


def _check_sources(topic, sources):
    if [s['url'] for s in sources] != topic['sources']:
        raise ValueError('Fetched sources do not match curated topic')
    for source in sources:
        if hashlib.sha256(source['text'].encode()).hexdigest()!=source['sha256']:
            raise ValueError('Source hash mismatch')


def author(topic, sources, *, writer=None, reviewer=None):
    """Run one bounded source-grounded writing and independent review pass."""
    _check_sources(topic,sources)
    system=('Create a concise source-backed Tech, Drawn illustrated explainer. Scene 1 narration MUST contain '
            'a question ending in a question mark; the final scene must answer it. Return JSON with title, question, '
            'labels and scenes. The title must be a complete factual sentence of 3–24 words ending in a period. '
            'Provide exactly 6 scenes (4 to 8 are accepted). '
            'Narration totals 90–200 words. Adapt to the sourced concept: simple 90–110, '
            'average 135–150, and complex up to 200 words. Add supported mechanisms, never filler. '
            'The first scene has a question and the final scene answers it. '
            'Keep one persistent object in every scene. Never invent facts, quantities or guarantees. '
            'Use only supplied source passages and only approved asset IDs and action names. '
            'Each scene has id, narration, base_state {persistent_id,label,heat,game,cross_section,protection,chip_activity}, events and phrase_anchor. '
            'Scene id must be the sequential JSON integer 1, 2, 3 and so on; never use strings such as s1. '
            'The persistent_id is phone. heat is low, medium or high; game is smooth or stepped. '
            'cross_section and protection are booleans; chip_activity is high or low. '
            'The top-level labels field is a JSON array of unique labels; every label must contain one to three '
            'UPPERCASE ENGLISH WORDS using A through Z only, e.g. ["HEAT BUILDS", "LOWER POWER"]. '
            'Do not include the special value none in that array. '
            'Each label is none or an uppercase label from the declared labels list; labelled scenes must have '
            'a reveal event for target label and phrase_anchor must occur exactly once in that scene narration. '
            'If base_state.label is none, phrase_anchor must be the empty string, even if the narration has a useful phrase. '
            'Each event has exactly action, target, start_fraction, end_fraction and params. Fractions must be '
            'between zero and one and start before end. Use only listed action-target combinations and parameter keys. '
            'For pulse, params.scale must be between 1.0 and 1.05 inclusive; for reveal, params.opacity must be between 0 and 1. '
            'To avoid unsupported movement, prefer empty events for unlabelled scenes and only the example reveal for labelled scenes. '
            'Use empty events when no change is needed. Example narration illustrates the schema only: never repeat it. '
            'No unlisted assets or extra fields.')
    request={'topic':topic,'sources':sources,'assets':sorted(ASSETS),
             'action_targets':{k:sorted(v) for k,v in TARGET_ACTIONS.items()},
             'action_parameter_keys':{k:sorted(v) for k,v in PARAMS.items()},
             'state_values':{k:sorted(v) for k,v in STATES.items()},
             'scene_schema_example':{'id':1,'narration':'Why does this sourced example happen?',
                'base_state':{'persistent_id':'phone','label':'none','heat':'medium','game':'stepped',
                              'cross_section':False,'protection':False,'chip_activity':'high'},
                'events':[], 'phrase_anchor':''},
             'label_event_example':{'action':'reveal','target':'label','start_fraction':0.1,
                                    'end_fraction':0.4,'params':{'opacity':1.0}}}
    return _author_plan(topic,sources,system,request,validate_plan,'phone illustration',writer,reviewer)


def _repair_scene_one(answer, request, writer):
    retry_request = {**request, 'previous_scene_1_narration': answer['scenes'][0]['narration'],
        'correction': 'Return JSON {"narration": "<scene 1 narration>"} only. It must be 8 to 40 words, '
                      'contain a question ending with a question mark, keep the same meaning and facts, '
                      'and keep any phrase anchor words that the original used.'}
    reply = writer(system=HOOK_REPAIR_SYSTEM, user=json.dumps(retry_request), max_tokens=3000, include_model=True)
    error = 'Hook correction must return only the scene 1 narration'
    if not isinstance(reply, dict):
        raise ValueError(error)
    model = reply.pop('_review_model', None)
    alternate_model = reply.pop('_model', None)
    model = model or alternate_model
    if set(reply) != {'narration'} or not isinstance(reply['narration'], str) or not reply['narration'].strip():
        raise ValueError(error)
    if not model:
        raise ValueError('Writer model identity unavailable; cannot require independent review')
    revised = deepcopy(answer)
    revised['scenes'][0]['narration'] = reply['narration']
    return revised, model


_TEXT_FOLD = str.maketrans({
    '‘': "'", '’': "'", '“': '"', '”': '"',
    '–': '-', '—': '-', '−': '-',
    '\u00a0': ' ', '\u200b': ' ', '\u202f': ' ', '\ufeff': ' ',
    '*': None, '_': None, '`': None,
})


def fold_text(text):
    return ' '.join(unicodedata.normalize('NFKC', text).translate(_TEXT_FOLD).split()).casefold()


def supporting_fragments(quote, folded_source):
    """Return only the quote fragments verified against the supplied source."""
    if not isinstance(quote, str) or len(quote.split()) < 4:
        return []
    fragments = [(fragment, fold_text(fragment)) for fragment in re.split(r'\.{3}|…', quote)]
    fragments = [(fragment, folded) for fragment, folded in fragments if len(folded.split()) >= 2]
    if (sum(len(folded.split()) for _, folded in fragments) >= 4
            and all(folded in folded_source for _, folded in fragments)):
        return [fragment for fragment, _ in fragments]
    return []


def _support_failure(scene, url, quote, known, reason):
    # Keep the URL useful for debugging while omitting credentials, queries and fragments.
    try:
        parsed = urlsplit(url)
        safe_url = parsed._replace(netloc=parsed.netloc.rsplit('@', 1)[-1], query='', fragment='').geturl()
    except ValueError:
        safe_url = '<invalid URL>'
    print(f'Source support: scene={scene!r} source_url={safe_url!r} source_in_supplied={str(known).lower()} '
          f'quote_words={len(quote.split())} quote_excerpt={quote[:80]!r} reason={reason}', flush=True)


def _source_support(verdict, source_text, scene_count):
    supports = verdict.get('scene_support')
    passages, failures, corrected = {}, {}, []
    error = None
    if not isinstance(supports, list):
        supports = []
        error = 'Review lacks per-scene source passages'
        _support_failure(None, '', '', False, 'bad_shape')
    for proof in supports:
        fields = proof if isinstance(proof, dict) else {}
        scene = fields.get('scene')
        scene = scene if type(scene) is int else None
        url, quote = fields.get('source_url'), fields.get('quote')
        known = isinstance(url, str) and url in source_text
        in_range = scene is not None and 1 <= scene <= scene_count
        if set(fields) != {'scene', 'source_url', 'quote'} or not isinstance(url, str) or not isinstance(quote, str):
            reason = 'bad_shape'
        elif not in_range:
            reason = 'bad_scene'
        elif len(quote.split()) < 4:
            reason = 'too_short'
        else:
            fragments = supporting_fragments(quote, source_text.get(url, ''))
            if not fragments:
                matches = [(other_url, matched) for other_url, text in source_text.items()
                           if other_url != url and (matched := supporting_fragments(quote, text))]
                if len(matches) == 1:
                    actual_url, fragments = matches[0]
                    proof = {**proof, 'source_url': actual_url, 'source_url_corrected': True}
            if fragments:
                passages.setdefault(scene, []).extend(fragments)
                corrected.append(proof)
                continue
            reason = 'not_found' if known else 'unknown_source'
        _support_failure(scene, url if isinstance(url, str) else '', quote if isinstance(quote, str) else '',
                         known, reason)
        failures.setdefault(scene if in_range else None, reason)
        error = error or ('Invalid source-support entry' if reason == 'bad_shape'
                          else 'Source-support passage is absent from its source')
    for scene in sorted(set(range(1, scene_count + 1)) - passages.keys() - failures.keys()):
        _support_failure(scene, '', '', False, 'bad_shape')
        failures[scene] = 'bad_shape'
        error = error or 'Source-support review must cover every scene'
    return corrected, passages, failures, error


def _log_reviewer_rejection(verdict, attempt):
    if not isinstance(verdict, dict):
        print(f'Reviewer verdict: not an object ({type(verdict).__name__})', flush=True)
        return [], [], 0, False
    states = {flag: verdict.get(flag) for flag in REVIEW_FLAGS}
    flags = ' '.join(f'{flag}={str(value).lower() if type(value) is bool else "missing"}'
                     for flag, value in states.items())
    model = verdict.get('_review_model') or 'unknown'
    model = ' '.join(model.split()) if isinstance(model, str) else 'unknown'
    raw_issues = verdict.get('issues')
    raw_issues = raw_issues if isinstance(raw_issues, list) else []
    issues = [' '.join(issue.split())[:300] for issue in raw_issues[:8] if isinstance(issue, str)]
    print(f'Reviewer verdict: model={model} {flags} issues={len(raw_issues)} attempt={attempt}', flush=True)
    for i, issue in enumerate(issues, 1):
        print(f'Reviewer issue {i}: {issue}', flush=True)
    failed_flags = [flag for flag, value in states.items() if value is not True]
    return failed_flags, issues, len(raw_issues), bool(raw_issues) or any(value is False for value in states.values())


def _author_plan(topic, sources, system, request, validator, illustration, writer, reviewer, *,
                 normalize=None, scoped_hook_repair=False):
    from tools.openrouter_client import generate_json, review_json
    writer=writer or generate_json; reviewer=reviewer or review_json
    def write_plan(writer_request):
        plan = writer(system=system, user=json.dumps(writer_request), max_tokens=3000, include_model=True).copy()
        model = plan.pop('_review_model', None) or plan.pop('_model', None)
        if not model:
            raise ValueError('Writer model identity unavailable; cannot require independent review')
        if normalize is not None:
            plan.pop('_model', None)
            plan = normalize(plan, topic)
        return plan, model

    answer, writer_model = write_plan(request)
    other_writer_models = []
    try:
        validator(answer,topic)
    except ValueError as exc:
        if str(exc) == 'Opening scene must contain a hook question':
            if scoped_hook_repair:
                other_writer_models = [writer_model, canonical_model(writer_model)]
                revised, revised_model = _repair_scene_one(answer, request, writer)
            else:
                original_plan = deepcopy(answer)
                retry_request = {**request, 'previous_plan': original_plan,
                    'correction': 'Scene 1 narration must contain a question ending in a question mark; the final scene must answer it. Change nothing else.'}
                revised = writer(system=system, user=json.dumps(retry_request), max_tokens=3000, include_model=True)
                revised_model = revised.pop('_review_model', None) or revised.pop('_model', None)
                if not revised_model:
                    raise ValueError('Writer model identity unavailable; cannot require independent review')
                before, after = deepcopy(original_plan), deepcopy(revised)
                try:
                    before['scenes'][0].pop('narration')
                    after['scenes'][0].pop('narration')
                except (KeyError, IndexError, TypeError, AttributeError) as error:
                    raise ValueError('Hook correction changed the plan structure') from error
                if before != after:
                    raise ValueError('Hook correction changed other plan fields')
            validator(revised, topic)
            answer, writer_model = revised, revised_model
        else:
            print('Tech, Drawn authoring rejected; declared labels:',repr(answer.get('labels'))[:300],flush=True)
            scenes=answer.get('scenes')
            if normalize is not None:
                title = answer.get('title')
                title_words = len(title.split()) if isinstance(title, str) else 0
                matches = str(answer.get('question') == topic['question']).lower()
                scene_count = len(scenes) if isinstance(scenes, list) else 0
                print(f'Plan fields: title_type={type(title).__name__} title_words={title_words} '
                      f'question_matches_topic={matches} scene_count={scene_count}', flush=True)
            if isinstance(scenes,list):
                print('Scene structure:',repr([{'id':s.get('id'),'keys':sorted(s),
                                                'base_keys':sorted(s['base_state']) if isinstance(s.get('base_state'),dict) else None,
                                                'event_count':len(s['events']) if isinstance(s.get('events'),list) else None} if isinstance(s,dict)
                                               else {'type':type(s).__name__} for s in scenes])[:1000],flush=True)
            raise
    review_system = (
        'Review every narrated scene against the supplied sources; reject invented causality, '
        'numbers and guarantees. Confirm the final scene answers the opening question and '
        f'the {illustration} and title fit the source and whole story. Return JSON {{supported:boolean, '
        'answers_question:boolean, illustration_relevant:boolean, title_supported:boolean, issues:[string], '
        'scene_support:[{scene:integer,source_url:string,quote:string}]}. '
        'For every scene provide an exact supporting passage from a supplied source. Do not rewrite.'
    )
    source_text = {source['url']: fold_text(source['text']) for source in sources}
    writer_retry = None
    for writer_attempt in range(1 + MAX_REVIEW_WRITER_RETRIES):
        review_request = {'topic': topic, 'sources': sources, 'plan': answer}
        excluded = other_writer_models + [writer_model, canonical_model(writer_model)]
        excluded_identities = {canonical_model(model) for model in excluded}
        repair = None
        for attempt in range(2):
            verdict = reviewer(system=review_system, user=json.dumps(review_request), max_tokens=1200,
                               exclude_models=excluded)
            rejected = (not isinstance(verdict, dict)
                        or any(verdict.get(flag) is not True for flag in REVIEW_FLAGS)
                        or verdict.get('issues') != [])
            if rejected:
                failed_flags, issues, issue_count, retryable = _log_reviewer_rejection(verdict, attempt)
                break
            reviewer_model = verdict.get('_review_model')
            if not reviewer_model or canonical_model(reviewer_model) in excluded_identities:
                raise ValueError('Independent reviewer identity missing or matches the writer')
            corrected, passages, failures, error = _source_support(verdict, source_text, len(answer['scenes']))
            if not error:
                break
            if attempt:
                raise ValueError(f'{first_error} after one repair attempt')
            first_error = error
            repair = {'attempted': True, 'failed_scenes': sorted(scene for scene in failures if scene is not None)}
            review_request['correction'] = [{'scene': scene, 'reason': reason} for scene, reason in failures.items()]
            review_request['instruction'] = (
                'For these scenes only, copy one complete sentence verbatim from a supplied source. '
                'Do not paraphrase. Return the full verdict in the same format.'
            )
        if not rejected:
            break
        rejection = 'Source-support review rejected the authored episode'
        if writer_attempt == MAX_REVIEW_WRITER_RETRIES:
            raise ValueError(f'{rejection} after one writer retry')
        if not retryable:
            raise ValueError(rejection)
        retry_request = {
            **request, 'previous_plan': deepcopy(answer), 'review_issues': issues, 'failed_flags': failed_flags,
            'correction': 'An independent reviewer rejected the previous plan for the listed reasons. '
                          'Fix only those problems; keep the topic, question, structure and labels. Every claim '
                          'and number must be supported by the supplied sources. Return the full plan in the same format.',
        }
        answer, writer_model = write_plan(retry_request)
        validator(answer, topic)
        writer_retry = {'attempted': True, 'failed_flags': failed_flags, 'issue_count': issue_count}
    from tools.video_briefing import numbers
    for i, scene in enumerate(answer['scenes'], 1):
        if numbers(scene['narration']) - numbers(' '.join(passages[i])):
            raise ValueError(f'Scene {i} contains numbers absent from its supporting passages')
    verdict = {**verdict, 'scene_support': corrected}
    verdict.pop('repair', None)
    if repair:
        verdict['repair'] = repair
    result = {'plan': answer, 'model': writer_model, 'source_hashes': {s['url']: s['sha256'] for s in sources},
              'review_verdicts': verdict, 'model_calls': None, 'token_usage': None,
              'usage_note': 'Provider fallback and retry telemetry are not exposed by these wrappers.'}
    if writer_retry:
        result['writer_retry'] = writer_retry
    return result


def build_episode(topic, sources, *, authored_at, writer=None, reviewer=None):
    """Create a source-reviewed version-2 fixture; do not render or publish."""
    result=author(topic,sources,writer=writer,reviewer=reviewer)
    return _build_fixture(topic,sources,authored_at,result,schema_version=2)


def _build_fixture(topic, sources, authored_at, result, *, schema_version):
    from tools.brand import REEL_VOICE
    plan=result['plan']
    return {'schema_version':schema_version, 'episode_id':topic['id'], 'title':plan['title'], 'question':topic['question'],
            'sources':topic['sources'], 'fps':24, 'width':1080, 'height':1920,
            'voice':REEL_VOICE['id'], 'rate':REEL_VOICE['rate'], 'labels':plan['labels'], 'scenes':plan['scenes'],
            'authoring':{'authored_at':authored_at, 'model':result['model'], 'topic_id':topic['id'],
                         'source_hashes':result['source_hashes'], 'review_verdicts':result['review_verdicts'],
                         'source_texts':{s['url']:s['text'] for s in sources},
                         'model_calls':result['model_calls'], 'token_usage':result['token_usage'],
                         'usage_note':result['usage_note']}}
