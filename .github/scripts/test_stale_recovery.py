"""Offline watchdog regressions for stale checkpoint recovery."""
import base64
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('dispatch_due_reels', ROOT / '.github/scripts/dispatch_due_reels.py')
watchdog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watchdog)
CONFIG = json.loads((ROOT / 'editorial/reel_schedule.json').read_text())
NOW = datetime.fromisoformat('2026-11-27T09:50:00-05:00')
DAY = '2026-11-26'

def fail(run_id, created, updated=None):
    return {'id':run_id, 'head_branch':'main', 'event':'workflow_dispatch', 'status':'completed',
            'conclusion':'failure', 'created_at':created, 'updated_at':updated or created}

def artifact(day=DAY, kind='tech_files', expired=False):
    return {'name':f'reel-work-{kind}-{day}-0123456789abcdef', 'expired':expired}

class API:
    def __init__(self, runs=None, artifacts=None, holds=None):
        self.runs=runs or []; self.artifacts=artifacts or {}; self.records=holds or {}; self.sent=[]; self.artifact_calls=[]
    def request(self, path, *, method='GET', body=None, **params):
        if method=='PUT':
            self.records[path]=json.loads(base64.b64decode(body['content'])); return {}
        if method=='POST':
            self.sent.append((path,body)); return {}
        if path.startswith('/actions/runs/') and path.endswith('/artifacts'):
            run_id=int(path.split('/')[3]); self.artifact_calls.append(run_id)
            return {'artifacts':self.artifacts.get(run_id,[])}
        if path.endswith('/runs'):
            return {'workflow_runs':self.runs if 'daily-tech-files.yml' in path else []}
        if path=='/contents/reel-delivery-queue': return []
        if path in self.records:
            return {'content':base64.b64encode(json.dumps(self.records[path]).encode()).decode(),'sha':'abc'}
        return None

class Tests(unittest.TestCase):
    def setUp(self):
        self.old=fail(45922972649,'2026-11-27T01:30:00Z')
        self.new=fail(45977341429,'2026-11-27T09:52:00Z')
        self.hold_path='/contents/review-retry/2026-11-26-tech_files.json'
        self.config={**CONFIG,'slots':[CONFIG['slots'][0]]}
    def stale(self,api):
        return watchdog.recover(api,NOW,self.config,editorial_day=DAY)
    def test_older_valid_checkpoint_selected(self):
        api=API([self.old,self.new],{self.old['id']:[artifact()]})
        result=self.stale(api)
        self.assertEqual(result[0]['status'],'recovery_dispatched')
        self.assertEqual(api.artifact_calls,[self.new['id'],self.old['id']])
        self.assertEqual(api.sent[0][1]['inputs'],{'publish':'true','source_run_id':str(self.old['id']),'date':DAY,'replay':'true'})
    def test_expired_and_mismatched_day_rejected(self):
        for artifacts in ([artifact(expired=True)],[artifact(day='2026-11-25')]):
            with self.subTest(artifacts=artifacts):
                api=API([self.old],{self.old['id']:artifacts})
                self.assertEqual(self.stale(api)[0]['status'],'stale_checkpoint_missing')
                self.assertEqual(api.records[self.hold_path]['replay_skips'],1)
                self.assertFalse(api.sent)
    def test_missing_skips_and_same_sweep_prepares_fresh(self):
        # The latest failed replay was created today: do not replay its stale input.
        later=fail(46019553359,'2026-11-27T14:00:00Z')
        api=API([self.old,later],holds={self.hold_path:{'reason':'review_unavailable','not_before':'2026-11-27T08:00:00-05:00'}})
        statuses=watchdog.recover_due(api,NOW,self.config)
        self.assertIn('stale_checkpoint_missing',[s['status'] for s in statuses])
        self.assertEqual(api.records[self.hold_path]['replay_skips'],1)
        self.assertEqual(api.records[self.hold_path]['reason'],'review_unavailable')
        self.assertEqual(api.sent[0][1]['inputs'],{'publish':'true'})
    def test_cap_persists_drop_without_more_artifact_queries(self):
        api=API([self.old],holds={self.hold_path:{'replay_skips':2}})
        self.assertEqual(self.stale(api)[0]['status'],'stale_slot_dropped')
        self.assertTrue(api.records[self.hold_path]['dropped'])
        api.artifact_calls.clear()
        self.assertEqual(self.stale(api)[0]['status'],'stale_slot_dropped')
        self.assertEqual(api.artifact_calls,[])
        self.assertEqual(api.sent,[])
    def test_stale_news_carveout(self):
        config={**CONFIG,'slots':[CONFIG['slots'][2]]}
        api=API()
        self.assertEqual(watchdog.recover(api,NOW,config,editorial_day=DAY)[0]['status'],'stale_news_not_regenerated')
    def test_one_valid_checkpoint_preserves_replay_inputs(self):
        api=API([self.old],{self.old['id']:[artifact()]})
        self.assertEqual(self.stale(api)[0]['status'],'recovery_dispatched')
        self.assertEqual(api.sent[0][1]['inputs'],{'publish':'true','source_run_id':str(self.old['id']),'date':DAY,'replay':'true'})
    def test_origins_checkpoint_matches_the_kind_its_worker_restores(self):
        origin = next(s for s in CONFIG['slots'] if s['id'] == 'origins')
        self.assertEqual(origin['checkpoint_kind'], 'origins')
        api = API([self.old], {self.old['id']: [artifact(kind='origins')]})
        self.assertEqual(watchdog.verified_replay_source(api, [self.old], origin['checkpoint_kind'], DAY), str(self.old['id']))
        original_request = api.request
        def origins_request(path, **kwargs):
            if path == '/actions/workflows/daily-tech-history.yml/runs':
                return {'workflow_runs': [self.old]}
            return original_request(path, **kwargs)
        with patch.object(api, 'request', side_effect=origins_request):
            result = watchdog.recover(api, NOW, {**CONFIG, 'slots': [origin]}, editorial_day=DAY)
        self.assertEqual(result[0]['status'], 'recovery_dispatched')
        self.assertEqual(api.sent[0][1]['inputs'], {'publish':'true', 'source_run_id':str(self.old['id']), 'date':DAY, 'recovery':'true'})
        api = API([self.old], {self.old['id']: [artifact(kind='tech_backup')]})
        self.assertIsNone(watchdog.verified_replay_source(api, [self.old], origin['checkpoint_kind'], DAY))
    def test_archived_failure_shapes_do_not_block_fresh(self):
        runs=[self.old,self.new,fail(46019553359,'2026-11-27T14:00:00Z')]
        api=API(runs,{self.old['id']:[artifact('2026-11-25')]},holds={self.hold_path:{'reason':'review_unavailable'}})
        statuses=watchdog.recover_due(api,NOW,self.config)
        print('Mocked sweep:', [(s['date'],s['status']) for s in statuses if 'date' in s])
        self.assertIn(('2026-11-26','stale_checkpoint_missing'),[(s.get('date'),s['status']) for s in statuses])
        self.assertEqual(api.sent[0][1]['inputs'],{'publish':'true'})
    def test_failed_state_write_blocks_dispatch(self):
        api=API([self.old])
        original=api.request
        def request(path, **kwargs):
            if kwargs.get('method')=='PUT': raise RuntimeError('write conflict')
            return original(path,**kwargs)
        with patch.object(api,'request',side_effect=request), self.assertRaises(RuntimeError): self.stale(api)
        self.assertEqual(api.sent,[])

if __name__=='__main__': unittest.main()
