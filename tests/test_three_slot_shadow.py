from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from threading import Lock
import base64
import json
from unittest.mock import Mock

import pytest

from tools.three_slot_shadow import DispatchEvidence, GithubContentsSlotClaims, day_slots, hold_reason


def plan(day, start=date(2027, 1, 30), drawn='off'):
    return day_slots(day, first_origins=start, saturday_drawn=drawn)


def test_three_positions_and_alternation_cross_month_and_year():
    for anchor in (date(2027, 1, 30), date(2026, 12, 31)):
        days = [plan(anchor + timedelta(days=i), start=anchor) for i in range(5)]
        assert [d[1].lane for d in days] == ['origins', 'hot', 'origins', 'hot', 'origins']
        assert all([s.position for s in d] == ['morning', 'midday', 'evening'] for d in days)
        assert all([(s.at.hour,s.at.minute) for s in d] == [(9,15),(13,30),(17,30)] for d in days)


def test_saturday_can_only_replace_a_slot():
    start = date(2027, 1, 30)
    assert [s.lane for s in plan(start, drawn='evening')] == ['tech_files', 'origins', 'tech_drawn']
    assert [s.lane for s in plan(start, drawn='morning')] == ['tech_drawn', 'origins', 'news']
    with pytest.raises(ValueError): plan(start, drawn='midday')


def test_toronto_evening_and_dst_are_date_bounded():
    before, after = plan(date(2027,3,13))[1], plan(date(2027,3,14))[1]
    assert (before.at.astimezone(timezone.utc).hour, after.at.astimezone(timezone.utc).hour)==(18,17)
    assert before.lane != after.lane
    event = datetime(2027,3,14,1,59,tzinfo=timezone.utc)
    assert hold_reason(before, event, evidence(before)) is None  # Mar 13, 8:59 PM Toronto.
    assert hold_reason(before, event+timedelta(minutes=1), evidence(before)) == 'publisher_window_closed'
    assert hold_reason(after, event, evidence(after)) == 'outside_selected_toronto_slot_day'


def evidence(slot):
    return DispatchEvidence(slot.day, slot.lane, 'landsat-1', True, False, False, False, False, True)


@pytest.mark.parametrize('change,expected', [
    ({'story_id':'Archive Preview: TIROS-1'}, 'tiros_preview_is_ineligible'),
    ({'story_id':'1960-002B'}, 'tiros_preview_is_ineligible'),
    ({'already_posted':True}, 'already_posted'),
    ({'already_posted':None}, 'candidate_evidence_incomplete'),
    ({'inflight':True}, 'worker_inflight'),
    ({'uncertain_intent':True}, 'uncertain_publish_intent'),
    ({'queued_delivery':True}, 'queued_delivery_precedes_fresh'),
    ({'spacing_ready':False}, 'publisher_spacing'),
    ({'eligible':False}, 'candidate_not_eligible'),
    ({'lane':'hot'}, 'candidate_not_bound_to_slot'),
])
def test_hold_never_touches_state(change, expected):
    slot=plan(date(2027,1,30))[1]
    api=Mock(); claim=GithubContentsSlotClaims(api)
    assert claim.claim(slot, slot.at, replace(evidence(slot),**change)) == expected
    api.request.assert_not_called()


def test_clock_and_watchdog_compete_for_slot_even_with_changed_lane():
    class FakeContents:
        def __init__(self):
            self.lock=Lock(); self.records={}
        def request(self,path,method,body):
            assert method == 'PUT' and 'sha' not in body
            assert body['branch']=='cronisphere-history-state'
            with self.lock:
                if path in self.records: raise RuntimeError('conflict')
                self.records[path]=json.loads(base64.b64decode(body['content']))
                return {'content': {'sha':'atomic-create'}}

    slot=plan(date(2027,1,30))[1]
    changed=replace(slot,lane='hot')
    storage=FakeContents(); claim=GithubContentsSlotClaims(storage)
    with ThreadPoolExecutor(max_workers=2) as pool:
        work=[pool.submit(claim.claim,x,x.at,evidence(x)) for x in (slot,changed)]
    assert sorted(x.result() for x in work)==['claim_not_confirmed','claimed_once']
    assert len(storage.records)==1
    assert list(storage.records)[0]=='/contents/reel-slot-v2/2027-01-30-midday.json'


def test_timeout_never_authorizes_send_or_auto_retry():
    slot=plan(date(2027,1,30))[1]
    api=Mock();api.request.side_effect=TimeoutError('possibly committed before timeout')
    assert GithubContentsSlotClaims(api).claim(slot,slot.at,evidence(slot))=='claim_not_confirmed'
    assert api.request.call_count==1
