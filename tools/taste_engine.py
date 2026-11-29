"""Advisory, rule-based Origins pool report; never alters production selection."""
import argparse
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo
from datetime import datetime

from tools.tech_video_editor import assess_depth_material
from tools.wikipedia_origins import seed_for

ROOT = Path(__file__).resolve().parents[1]
NOUNS = json.loads((ROOT / 'editorial/taste/filmable_nouns.json').read_text())
WEIGHTS = {'number': 1.0, 'date': .5, 'named_entity': .5, 'causal_tradeoff': 1.5, 'mechanism': 1.0}
CAVEAT = 'Rule-based advisory scoring, not a trained model or a prediction of audience performance. One rejection and no acceptances are labelled.'
ABSTRACT = re.compile(r'\b(field|theory|protocol|algorithms?|learning|software|systems?)\b', re.I)
SURPRISE = re.compile(r'\b(?:\d+(?:[.,]\d+)?\s*(?:%|hz|mhz|ghz|volts?|watts?|years?|meters?|metres?|km|nm|gb|mb|bits?|bytes?|times?)|first|earliest|oldest|largest|smallest|fastest|invented|unlike|instead of|whereas|however|because|so that|limited by|trade[ -]?off)\b', re.I)


def validate_labels(data):
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('labels'), list):
        raise ValueError('Invalid labels schema')
    seen = set()
    for label in data['labels']:
        if not isinstance(label, dict) or label.get('verdict') not in {'accept', 'reject', 'nitpick'}:
            raise ValueError('Invalid label verdict')
        key = label.get('id') or label.get('topic')
        if not key or key in seen:
            raise ValueError('Missing or duplicate label identity')
        seen.add(key)
    return data['labels']


def terms(text):
    return {x for x in re.findall(r'[a-z0-9]+', str(text).casefold()) if len(x) > 3}


def score_story(story, labels):
    lead = story.get('lead_full') if isinstance(story.get('lead_full'), str) and story['lead_full'].strip() else story.get('summary')
    if not isinstance(lead, str) or not lead.strip():
        return {'id': story.get('id'), 'topic': story.get('topic'), 'category': story.get('category'),
                'score': 0, 'features': {}, 'reasons': ['no text']}
    title = str(story.get('topic') or '')
    categories = assess_depth_material({'title': title, 'fact_notes': lead})['categories']
    words = len(lead.split())
    hits = len(SURPRISE.findall(lead))
    density = round(100 * hits / words, 3)
    physical = any(re.search(r'\b' + re.escape(noun) + r'(?:s|es)?\b', lead, re.I) for noun in NOUNS)
    abstract = bool(ABSTRACT.search(title)) and not physical
    thin = words < 70
    depth = sum(WEIGHTS[k] for k, present in categories.items() if present)
    base = max(0.0, 3 + depth + min(density, 3) * .35 - (3 if abstract else 0) - (1 if thin else 0))
    history_raw = 0.0
    for label in labels:
        overlap = len(terms(title) & terms(label.get('topic', ''))) > 0
        same_category = bool(label.get('category') and label['category'] == story.get('category'))
        if overlap or same_category or label.get('id') == story.get('id'):
            history_raw += {'accept': .4, 'reject': -.4, 'nitpick': -.1}[label['verdict']]
    history = max(-base / 6, min(base / 4, history_raw)) if base else 0
    total = round(base + history, 3)
    reasons = []
    if abstract: reasons.append('Abstract topic with no listed physical object in the lead')
    if thin: reasons.append('Fewer than 70 words in the source lead')
    if hits: reasons.append(f'{hits} specific-claim cues in the source lead')
    if history: reasons.append('Small adjustment from labelled feedback on a related topic or category')
    if not any(categories.values()): reasons.append('No depth cue detected')
    if not reasons: reasons.append('Depth and filmability signals are heuristic')
    return {'id': story.get('id'), 'topic': story.get('topic'), 'category': story.get('category'),
            'score': total, 'features': {'depth_categories': categories, 'depth_score': depth,
            'specific_claim_hits': hits, 'surprise_density': density, 'word_count': words,
            'abstract_only': abstract, 'physical_object_cue': physical, 'thin': thin,
            'history_adjustment': round(history, 3)}, 'reasons': reasons}


def rank_pool(stories, labels):
    by_id = {s.get('id'): s for s in stories}
    expanded = [{**label, 'topic': by_id.get(label.get('id'), {}).get('topic', label.get('topic', '')),
                 'category': by_id.get(label.get('id'), {}).get('category', label.get('category', ''))} for label in labels]
    results = [score_story(story, expanded) for story in stories]
    return sorted(results, key=lambda result: (-result['score'], str(result.get('id') or '')))


def build_report(stories, labels, pool_bytes, *, as_of, pool_path, top=30, llm_check=0):
    ranked = rank_pool(stories, labels)
    lookup = {item['id']: (index + 1, item) for index, item in enumerate(ranked)}
    upcoming = []
    for offset in range(14):
        day = as_of + timedelta(days=offset)
        selected = seed_for(day, path=pool_path)
        if selected:
            episode, _ = selected
            rank, item = lookup[episode['id']]
            upcoming.append({'date': day.isoformat(), 'id': item['id'], 'topic': item['topic'], 'rank': rank, 'score': item['score']})
    if llm_check:
        from tools.openrouter_client import review_json, ReviewUnavailable
        chosen = {item['id'] for item in ranked[:llm_check] + ranked[-llm_check:]}
        for item in ranked:
            if item['id'] not in chosen: continue
            story = next(s for s in stories if s['id'] == item['id'])
            try:
                verdict = review_json(system='Assess whether this source contains a non-obvious detail. Return JSON adds_non_obvious_detail (boolean) and reason (one short line).',
                    user=json.dumps({'topic': story.get('topic'), 'source': story.get('lead_full') or story.get('summary')}), max_tokens=200)
                if type(verdict.get('adds_non_obvious_detail')) is not bool or not isinstance(verdict.get('reason'), str): raise ValueError('invalid verdict')
                item['llm_check'] = {'adds_non_obvious_detail': verdict['adds_non_obvious_detail'], 'reason': verdict['reason']}
            except (ReviewUnavailable, ValueError, RuntimeError):
                item['llm_check'] = 'unavailable'
    return {'scorer_version': 1, 'pool_sha256': hashlib.sha256(pool_bytes).hexdigest(), 'labels_count': len(labels),
            'caveat': CAVEAT, 'as_of': as_of.isoformat(), 'top': top, 'ranked': ranked,
            'unfilmable_or_abstract': [x for x in ranked if x['features'].get('abstract_only')],
            'next_14_scheduled_stories': upcoming}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pool', type=Path, default=ROOT / 'editorial/research/wikipedia_technology_stories.json')
    parser.add_argument('--labels', type=Path, default=ROOT / 'editorial/taste/labels.json')
    parser.add_argument('--top', type=int, default=30)
    parser.add_argument('--llm-check', type=int, default=0, choices=range(11))
    parser.add_argument('--as-of', type=date.fromisoformat, default=datetime.now(ZoneInfo('America/Toronto')).date())
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.top < 1: parser.error('--top must be positive')
    raw = args.pool.read_bytes()
    report = build_report(json.loads(raw)['stories'], validate_labels(json.loads(args.labels.read_text())), raw,
                          as_of=args.as_of, pool_path=args.pool, top=args.top, llm_check=args.llm_check)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    lines = ['# Origins taste report', '', CAVEAT, '', f"Pool SHA-256: `{report['pool_sha256']}`", f"Labels: {report['labels_count']}",
             f"Abstract-only flags: {len(report['unfilmable_or_abstract'])}", '', f'## Top {args.top}']
    lines += [f"- {x['topic']}: {x['score']}" for x in report['ranked'][:args.top]]
    lines += ['', '## Abstract-only leads']
    lines += [f"- {x['topic']}: {x['score']}" for x in report['unfilmable_or_abstract']]
    lines += ['', '## Next 14 scheduled stories']
    lines += [f"- {x['date']}: {x['topic']} (rank {x['rank']}, score {x['score']})" for x in report['next_14_scheduled_stories']]
    args.output.with_suffix('.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__': main()
