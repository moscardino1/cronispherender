"""Offline checks for weekly-lane isolation and delivery identities."""
import base64
import importlib.util
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from tools.delivery_queue import DeliveryQueue
from tools.reel_formats import marker_for
from tools import brand
from tools import reel_checkpoint
from tools.reel_delivery_policy import stale_news
from tools.tech_drawn_state import TechDrawnLedger, TechDrawnState

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('dispatch_due_reels', ROOT / '.github/scripts/dispatch_due_reels.py')
watchdog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watchdog)
CONFIG = json.loads((ROOT / 'editorial/reel_schedule.json').read_text())


def test_queue_identity_and_marker():
    assert DeliveryQueue._path('2026-11-28-tech_drawn') == '/contents/reel-delivery-queue/2026-11-28-tech_drawn.json'
    assert marker_for('2026-11-28', 'tech_drawn') == '[Tech, Drawn: 2026-11-28]'
    assert TechDrawnLedger._path('2026-11-28')=='/contents/tech-drawn/2026-11-28.json'
    assert TechDrawnState.episode_path('2026-11-28')=='/contents/tech-drawn-episodes/2026-11-28.json'


def test_checkpoint_keeps_reviewed_fixture_without_reauthoring(tmp_path):
    source=tmp_path/'2026-11-28'; source.mkdir()
    for name in ('episode.json','words.json','aligned_scenes.json','captions.ass'):
        (source/name).write_text('fixture')
    name=reel_checkpoint.key('tech_drawn','2026-11-28')
    archive=tmp_path/'checkpoint.zip'
    assert reel_checkpoint.pack(source,archive,name)
    restored=tmp_path/'restored'
    reel_checkpoint.unpack(archive.read_bytes(),restored,name)
    assert all((restored/name).read_text()=='fixture' for name in ('episode.json','words.json','aligned_scenes.json','captions.ass'))
    assert reel_checkpoint.checkpoint_target('tech_drawn',tmp_path,'2026-11-28')==('2026-11-28',source)


def test_weekly_episode_is_not_expired_as_daily_news():
    record={'slot':'tech_drawn','date':'2026-11-27'}
    assert not stale_news(record,datetime.fromisoformat('2026-11-28T20:30:00-05:00'))


def test_drawn_cover_and_end_have_valid_brand_manifests(tmp_path):
    cover=brand.render_drawn_cover(tmp_path/'cover.jpg','Why does your phone slow down?')
    end=brand.render_drawn_end(tmp_path/'end.png','Source: Android, Apple')
    cover_report=brand.manifest(cover); end_report=brand.manifest(end)
    brand.validate_card(cover,cover_report)
    brand.validate_card(end,end_report)
    assert cover_report['layout']=='drawn_cover_v1'
    assert end_report['lane']=='TECH, DRAWN' and end_report['kind']=='series_end'
    assert 'follow @cronispherenews' in ' '.join(item['text'] for item in end_report['text'])


def test_weekly_slot_never_auto_recovers_or_dispatches_queued_episode():
    slot = next(s for s in CONFIG['slots'] if s['id'] == 'tech_drawn')
    config = {**CONFIG, 'slots': [slot]}
    record = {'id':'2026-11-28-tech_drawn','slot':'tech_drawn','date':'2026-11-28','state':'queued',
              'not_before':'2026-11-28T09:00:00-05:00','lease_until':'2026-11-28T20:59:00-05:00','dispatches':[]}
    def request(path, **kwargs):
        if path == '/contents/reel-delivery-queue':
            return [{'name':record['id']+'.json'}]
        if path.endswith(record['id']+'.json'):
            return {'content':base64.b64encode(json.dumps(record).encode()).decode(),'sha':'fixture'}
        return None
    api=Mock(request=Mock(side_effect=request))
    now=datetime.fromisoformat('2026-11-28T20:45:00-05:00')
    assert watchdog.recover(api,now,config) == []
    assert watchdog.recover_due(api,now,config) == []
    assert not any(call.kwargs.get('method') in {'POST','PUT'} for call in api.request.call_args_list)
    assert not any('/actions/workflows/tech-drawn.yml' in call.args[0] for call in api.request.call_args_list)


def test_scheduled_job_skips_wrong_weekday_before_credentials(monkeypatch):
    from tools import run_tech_drawn_job as worker
    fake=Mock(); fake.now.return_value=datetime.fromisoformat('2026-11-27T20:30:00-05:00')
    monkeypatch.setattr(worker,'datetime',fake);monkeypatch.setenv('GITHUB_EVENT_NAME','schedule')
    assert worker.main()=={'skipped':True,'reason':'not_this_weekday'}


def test_scheduled_job_cannot_publish_before_first_preview_approval(monkeypatch):
    from tools import run_tech_drawn_job as worker
    from unittest.mock import patch
    fake=Mock();fake.now.return_value=datetime.fromisoformat('2026-11-28T20:30:00-05:00')
    monkeypatch.setattr(worker,'datetime',fake)
    for name,value in {'GITHUB_EVENT_NAME':'schedule','CRONISPHERE_PUBLIC_URL':'https://example.org',
                       'SCHEDULED_POST_SECRET':'fixture','GITHUB_TOKEN':'fixture','PUBLISH_DRAWN':'true'}.items():
        monkeypatch.setenv(name,value)
    state=Mock();state.read_path.return_value=(None,None)
    with patch.object(worker,'TechDrawnState',return_value=state), patch('tools.delivery_queue.request',return_value=None):
        assert worker.main()=={'skipped':True,'reason':'first_preview_approval_required'}


def test_workflow_is_valid_yaml_and_preview_defaults_to_no_publish():
    import yaml
    workflow=yaml.load((ROOT/'.github/workflows/tech-drawn.yml').read_text(),Loader=yaml.BaseLoader)
    assert workflow['on']['schedule'][0]['timezone']=='America/Toronto'
    assert workflow['on']['schedule'][0]['cron']=='30 20 * * 6'
    inputs=workflow['on']['workflow_dispatch']['inputs']
    assert inputs['publish']['default']=='false'
    assert inputs['approve_first_preview']['default']=='false'
