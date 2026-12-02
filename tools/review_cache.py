"""Best-effort 3-day cache for bounded review data; never stores media bytes."""
from datetime import datetime, timedelta, timezone
import json

from tools.tech_video_editor import digest, review_digest

TTL = timedelta(days=3)
MAX_BYTES = 20_000


def _store():
    # The watchdog uses only stdlib; it must be able to import cleanup without
    # importing the runner's requests-dependent history client.
    from tools.review_retry_state import _store as history_store
    return history_store()


def candidate_identity(candidate):
    provider = str(candidate.get('provider') or candidate.get('stock_provider') or '').casefold()
    remote_id = str(candidate.get('remote_id') or candidate.get('stock_remote_id') or '')
    source_url = str(candidate.get('source_url') or candidate.get('stock_url') or '')
    return {'provider': provider, 'remote_id': remote_id, 'source_url': source_url}


def fingerprint(scene, index, times):
    return digest({'scene': index, 'narration': scene.get('narration'), 'headline': scene.get('headline'),
                   'visual_contract': scene.get('visual_contract'), 'times': times, 'review_digest': review_digest()})


def cache_key(stage, identity, scene, index, times):
    return digest({'stage': stage, 'identity': identity, 'fingerprint': fingerprint(scene, index, times)})


def get(key, now=None):
    try:
        store = _store()
        if not store:
            return None
        entry, _ = store.read_path(f'/contents/review-cache/{key}.json')
        raw = json.dumps(entry, ensure_ascii=False).encode()
        stamp = datetime.fromisoformat(entry['stored_at'])
        now = now or datetime.now(timezone.utc)
        if (len(raw) > MAX_BYTES or stamp.utcoffset() is None or not timedelta(0) <= now - stamp <= TTL
                or entry.get('review_digest') != review_digest()):
            return None
        return entry
    except (RuntimeError, ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError):
        return None


def put(key, entry):
    try:
        store = _store()
        if not store:
            return
        data = {**entry, 'stored_at': datetime.now(timezone.utc).isoformat(), 'review_digest': review_digest()}
        if len(json.dumps(data, ensure_ascii=False).encode()) > MAX_BYTES:
            return
        path = f'/contents/review-cache/{key}.json'
        _, sha = store.read_path(path)
        store.write_path(path, data, sha)
    except (RuntimeError, ValueError, TypeError, KeyError, OSError):
        print('::warning::Review cache write unavailable', flush=True)


def cleanup(api, now):
    try:
        listing = api.request('/contents/review-cache', ref='cronisphere-history-state') or []
        deleted = 0
        for item in listing:
            if deleted >= 20:
                break
            name = item.get('name', '')
            if len(name) != 69 or not name.endswith('.json') or any(c not in '0123456789abcdef' for c in name[:-5]):
                continue
            path = '/contents/review-cache/' + name
            file = api.request(path, ref='cronisphere-history-state')
            if not file:
                continue
            import base64
            record = json.loads(base64.b64decode(file['content']))
            stamp = datetime.fromisoformat(record['stored_at'])
            if stamp.utcoffset() is not None and now - stamp > TTL:
                api.request(path, method='DELETE', body={'message': 'Remove expired visual review',
                    'branch': 'cronisphere-history-state', 'sha': file['sha']})
                deleted += 1
    except (RuntimeError, ValueError, TypeError, KeyError, OSError, OverflowError):
        print('::warning::Review cache cleanup unavailable', flush=True)
