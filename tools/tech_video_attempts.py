"""Persistent bounded candidate accounting for one reviewed Origins scene."""
from __future__ import annotations

import json
from pathlib import Path

from tools.tech_video_editor import digest, policy_digest


class SceneAttempts:
    def __init__(self, folder, scene, index, seconds, *, metadata=False):
        self.binding = {'scene_sha256': digest(scene), 'policy_sha256': policy_digest(),
                        'duration': round(float(seconds), 3), 'scene': index}
        if metadata:
            from tools.white_footage import METADATA_METHOD
            self.binding["method"] = METADATA_METHOD
        self.path = Path(folder) / 'visual_review' / f'scene_{index}' / f'candidate_ledger_{digest(self.binding)[:16]}.json'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            record = json.loads(self.path.read_text())
            if record.get('binding') != self.binding:
                raise ValueError('Scene candidate ledger belongs to another scene, policy, or duration')
            self.data = record
        else:
            self.data = {'version': 1, 'binding': self.binding, 'candidates': [], 'finished_rejections': []}
            legacy = self.path.parent / 'attempts.json'
            if legacy.exists() and not metadata:
                old = json.loads(legacy.read_text())
                for attempt in old if isinstance(old, list) else []:
                    if (not isinstance(attempt, dict) or attempt.get('scene_sha256') != self.binding['scene_sha256']
                            or attempt.get('policy_sha256') != self.binding['policy_sha256']
                            or attempt.get('required_seconds') != self.binding['duration']
                            or not attempt.get('source_url')
                            or not (attempt.get('accepted') or attempt.get('failure_type') == 'VisualPlanRejected')):
                        continue
                    item = {'provider': '', 'remote_id': '', 'source_url': attempt['source_url']}
                    if not any(self.same(item, existing['identity']) for existing in self.data['candidates']):
                        self.data['candidates'].append({'identity': item, 'query': attempt.get('query', ''),
                            'broadened': bool(attempt.get('broadened')),
                            'status': 'source_approved' if attempt.get('accepted') else 'source_rejected'})
            self.save()

    def save(self):
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data, indent=2))
        temp.replace(self.path)

    @staticmethod
    def identity(candidate):
        return {'provider': str(candidate.get('provider') or candidate.get('stock_provider') or '').casefold(),
                'remote_id': str(candidate.get('remote_id') or candidate.get('stock_remote_id') or ''),
                'source_url': str(candidate.get('source_url') or candidate.get('stock_url') or '')}

    @staticmethod
    def same(a, b):
        return bool((a.get('provider') and a.get('remote_id') and a.get('provider') == b.get('provider')
                     and a.get('remote_id') == b.get('remote_id')) or
                    (a.get('source_url') and a.get('source_url') == b.get('source_url')))

    def entry(self, candidate):
        identity = self.identity(candidate)
        return next((item for item in self.data['candidates'] if self.same(identity, item['identity'])), None)

    def rejected(self, candidate, media_sha256=''):
        identity = self.identity(candidate)
        return any(self.same(identity, item['identity']) or (media_sha256 and media_sha256 == item.get('media_sha256'))
                   for item in self.data['finished_rejections'])

    def can_try(self, candidate, query, broadened):
        if self.entry(candidate) or self.rejected(candidate):
            return False
        attempts = self.data['candidates']
        return (len(attempts) < 9 and sum(item['broadened'] == broadened for item in attempts) < (3 if broadened else 6)
                and sum(item['query'] == query for item in attempts) < (1 if broadened else 2))

    def begin(self, candidate, query, broadened):
        if not self.can_try(candidate, query, broadened):
            return False
        self.data['candidates'].append({'identity': self.identity(candidate), 'query': query,
                                        'broadened': broadened, 'status': 'pending'})
        self.save()
        return True

    def finish(self, candidate, status, **fields):
        entry = self.entry(candidate)
        if not entry:
            raise ValueError('Unknown visual candidate')
        entry.update(status=status, **fields)
        self.save()

    def uncharge_pending(self, candidate):
        entry = self.entry(candidate)
        if entry and entry['status'] == 'pending':
            self.data['candidates'].remove(entry)
            self.save()

    def reject_finished(self, candidate, media_sha256, *, review_media_sha256, reason, evidence):
        if not self.rejected(candidate, media_sha256):
            self.data['finished_rejections'].append({'identity': self.identity(candidate), 'media_sha256': media_sha256,
                'review_media_sha256': review_media_sha256, 'reason': reason, 'evidence': evidence})
            self.save()

    def approved_count(self):
        return sum(item['status'] == 'source_approved' for item in self.data['candidates'])

    def exhausted(self, reason):
        self.data['exhaustion_reason'] = reason
        self.save()
