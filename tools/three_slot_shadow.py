"""Shadow planner and slot claim primitive. No clock, token, worker or publisher here."""
from __future__ import annotations

import argparse
import base64
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
import json
from zoneinfo import ZoneInfo

TORONTO = ZoneInfo('America/Toronto')
STATE_BRANCH = 'cronisphere-history-state'
POSITIONS = (('morning', time(9, 15)), ('midday', time(13, 30)), ('evening', time(17, 30)))
WORKERS = {
    'tech_files': 'daily-tech-files.yml', 'origins': 'daily-tech-history.yml',
    'hot': 'daily-hot-news.yml', 'news': 'daily-youtube-summary.yml', 'tech_drawn': 'tech-drawn.yml',
}


@dataclass(frozen=True)
class Slot:
    day: date
    position: str
    at: datetime
    lane: str

    @property
    def key(self):
        return f'{self.day.isoformat()}-{self.position}'

    @property
    def workflow(self):
        return WORKERS[self.lane]


@dataclass(frozen=True)
class DispatchEvidence:
    """Stationary, same-day snapshot; caller must derive from current owning sources."""
    day: date
    lane: str
    story_id: str
    eligible: bool
    already_posted: bool
    inflight: bool
    uncertain_intent: bool
    queued_delivery: bool
    spacing_ready: bool


def day_slots(day: date, *, first_origins: date, saturday_drawn: str) -> tuple[Slot, ...]:
    """Three fixed positions. Caller must choose one explicit Saturday policy."""
    if type(day) is not date or type(first_origins) is not date:
        raise ValueError('An explicit Toronto date and Origins anchor are required')
    if saturday_drawn not in {'off', 'morning', 'evening'}:
        raise ValueError('Saturday Drawn can replace morning or evening, never an Origins position')
    age = (day - first_origins).days
    lanes = ['tech_files', 'origins' if age >= 0 and age % 2 == 0 else 'hot', 'news']
    if day.weekday() == 5 and saturday_drawn != 'off':
        lanes[0 if saturday_drawn == 'morning' else 2] = 'tech_drawn'
    return tuple(Slot(day, pos, datetime.combine(day, clock, TORONTO), lane)
                 for (pos, clock), lane in zip(POSITIONS, lanes))


def hold_reason(slot: Slot, now: datetime, evidence: DispatchEvidence) -> str | None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Clock timestamp must be timezone-aware')
    local = now.astimezone(TORONTO)
    if local.date() != slot.day or local < slot.at:
        return 'outside_selected_toronto_slot_day'
    from tools.publishing_window import in_window
    if not in_window(local):
        return 'publisher_window_closed'
    if (evidence.day != slot.day or evidence.lane != slot.lane or not isinstance(evidence.story_id, str)
            or not evidence.story_id.strip() or len(evidence.story_id) > 200):
        return 'candidate_not_bound_to_slot'
    if any(type(getattr(evidence, name)) is not bool for name in
           ('eligible', 'already_posted', 'inflight', 'uncertain_intent', 'queued_delivery', 'spacing_ready')):
        return 'candidate_evidence_incomplete'
    compact = ''.join(c for c in evidence.story_id.lower() if c.isalnum())
    if slot.lane == 'origins' and ('tiros' in compact or compact in {'1960002b', '00029'}):
        return 'tiros_preview_is_ineligible'
    checks = ((evidence.already_posted, 'already_posted'), (evidence.inflight, 'worker_inflight'),
              (evidence.uncertain_intent, 'uncertain_publish_intent'), (evidence.queued_delivery, 'queued_delivery_precedes_fresh'),
              (not evidence.spacing_ready, 'publisher_spacing'), (not evidence.eligible, 'candidate_not_eligible'))
    return next((reason for held, reason in checks if held), None)


class GithubContentsSlotClaims:
    """Atomic create-only primitive. A failed/ambiguous response never authorizes send.

    The caller passes the repository's existing GitHub client explicitly. This has no
    workflow entrypoint and cannot dispatch anything. An accepted claim is retained
    for reconciliation; do not delete it on a timeout. Competing lanes get the same key.
    """
    def __init__(self, api):
        self.api = api

    def claim(self, slot: Slot, now: datetime, evidence: DispatchEvidence) -> str:
        reason = hold_reason(slot, now, evidence)
        if reason:
            return reason
        replay_key = f'/contents/reel-slot-v2/{slot.key}.json'
        record = {'key': slot.key, 'lane': slot.lane, 'story_id': evidence.story_id,
                  'state': 'claimed', 'claimed_at': now.isoformat()}
        body = {'branch': STATE_BRANCH, 'message': 'Reserve one reel slot',
                'content': base64.b64encode(json.dumps(record, sort_keys=True).encode()).decode()}
        # No existing SHA means an atomic create; one concurrent attempt can win.
        try:
            response = self.api.request(replay_key, method='PUT', body=body)
        except Exception:
            # This includes conflict and transport uncertainty. Neither is permission
            # to send. Never retry here, even if the file is not visible yet.
            return 'claim_not_confirmed'
        file = response.get('content') if isinstance(response, dict) else None
        if not isinstance(file, dict) or not file.get('sha'):
            return 'claim_not_confirmed'
        return 'claimed_once'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True, type=date.fromisoformat)
    parser.add_argument('--first-origins', required=True, type=date.fromisoformat)
    parser.add_argument('--saturday-drawn', required=True, choices=('off', 'morning', 'evening'))
    args = parser.parse_args()
    slots = day_slots(args.date, first_origins=args.first_origins, saturday_drawn=args.saturday_drawn)
    print(json.dumps([{**asdict(slot), 'key': slot.key, 'workflow': slot.workflow} for slot in slots], default=str))


if __name__ == '__main__':
    main()
