"""Optional offline pool maintenance; never invoked by publishing or CI.

Preview with `python -m scripts.refresh_wikipedia_leads`; use --write to save.
Extracts from `action=query` may silently use the current page even with revids,
so parse the pinned oldid instead and verify the returned revision explicitly.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import time

import requests
from bs4 import BeautifulSoup

from tools.spoken_text import complete_sentences
from tools.wikipedia_origins import POOL, load_pool
from tools.wikipedia_tech_stories import API, USER_AGENT


def clean_space(text):
    return re.sub(r'\s+', ' ', text).strip()


def fetch_pinned_lead(session, revision_id):
    response = session.get(API, params={'action': 'parse', 'format': 'json', 'formatversion': 2,
        'oldid': revision_id, 'prop': 'text', 'section': 0, 'maxlag': 5}, timeout=(10, 35))
    response.raise_for_status()
    data = response.json()
    if data.get('error'):
        raise ValueError('Wikipedia rejected pinned revision: ' + str(data['error'].get('code', 'unknown')))
    parsed = data.get('parse', {})
    if parsed.get('revid') != revision_id or not isinstance(parsed.get('text'), str):
        raise ValueError('Wikipedia response does not match the requested revision')
    soup = BeautifulSoup(parsed['text'], 'html.parser')
    for tag in soup.select('sup.reference, .mw-editsection, .reference, .noprint, style, script'):
        tag.decompose()
    return clean_space(' '.join(p.get_text(' ', strip=True) for p in soup.select('p')))


def compatible_expansion(story, lead):
    summary = clean_space(story['summary'])
    lead = clean_space(lead)
    sentences = complete_sentences(summary)
    return (len(lead) > len(summary) and summary in lead and bool(sentences)
            and all(clean_space(sentence) in lead for sentence in sentences))


def refresh(data, session, *, sleep=time.sleep):
    result = deepcopy(data)
    changed, skipped = [], []
    for story in result['stories']:
        revision = story['source']['revision_id']
        lead = fetch_pinned_lead(session, revision)
        if compatible_expansion(story, lead):
            story['lead_full'] = lead
            changed.append(story['id'])
        else:
            skipped.append(story['id'])
        sleep(0.25)
    return result, changed, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pool', type=Path, default=POOL)
    parser.add_argument('--write', action='store_true', help='Atomically replace the pool after validation')
    args = parser.parse_args()
    load_pool(args.pool)
    data = json.loads(args.pool.read_text(encoding='utf-8'))
    with requests.Session() as session:
        session.headers.update({'User-Agent': USER_AGENT})
        result, changed, skipped = refresh(data, session)
    print(f'{len(changed)} expanded leads; {len(skipped)} unchanged; write={args.write}')
    if args.write:
        tmp = args.pool.with_name(args.pool.name + '.tmp')
        try:
            tmp.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
            load_pool(tmp)
            tmp.replace(args.pool)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
