"""Offline tests for reviewed-episode durability and launch protection."""
import copy
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from tools import run_tech_drawn_job as worker
from tools.tech_drawn_authoring import NeedsAsset
from tools.tech_drawn_state import TechDrawnState


class MemoryState:
    def __init__(self): self.records={}; self.marked=[]
    episode_path=staticmethod(TechDrawnState.episode_path)
    topic_path=staticmethod(TechDrawnState.topic_path)
    def read_path(self,path): return self.records.get(path),None
    def retain_episode(self,day,episode): self.records[self.episode_path(day)]=copy.deepcopy(episode);return episode
    def mark_needs_asset(self,topic,reason): self.marked.append((topic,reason))


def test_retained_fixture_resumes_without_source_or_model_calls(tmp_path):
    state=MemoryState(); saved={'retained':'fixture'};state.records[state.episode_path('2026-11-28')]=saved
    with patch('tools.tech_drawn_render.validate') as validate, patch('tools.tech_drawn_authoring.fetch_source') as fetch, \
         patch('tools.tech_drawn_authoring.build_episode') as build:
        assert worker.prepare_episode('2026-11-28',tmp_path,state)==saved
        validate.assert_called_once_with(saved);fetch.assert_not_called();build.assert_not_called()


def test_unknown_asset_is_recorded_and_not_published(tmp_path):
    state=MemoryState()
    catalog={'topics':[{'id':'phone_heat','status':'available','sources':['https://developer.android.com/games/optimize/power']}]}
    with patch('tools.tech_drawn_authoring.load_catalog',return_value=catalog), \
         patch('tools.tech_drawn_authoring.fetch_source',return_value={'url':'fixture'}), \
         patch('tools.tech_drawn_authoring.build_episode',side_effect=NeedsAsset('needs_asset: unknown')):
        with pytest.raises(NeedsAsset): worker.prepare_episode('2026-11-28',tmp_path,state)
    assert state.marked[0][0]=='phone_heat'
    assert state.episode_path('2026-11-28') not in state.records


def test_topic_pool_skips_reserved_and_used_entries():
    from tools.tech_drawn_authoring import select_topic,TopicPoolExhausted
    catalog={'topics':[{'id':'one','status':'available'},{'id':'two','status':'available'}]}
    assert select_topic(catalog,['one'])['id']=='two'
    with pytest.raises(TopicPoolExhausted):select_topic(catalog,['one','two'])


def test_published_reel_does_not_republish_on_reconciliation():
    from tools.tech_drawn import run_tech_drawn
    record={'date':'2026-11-28','episode_id':'phone_heat','state':'published','marker':'[Tech, Drawn: 2026-11-28]',
            'video_sha256':'a'*64,'instagram_reel_media_id':'media'}
    ledger=Mock(); ledger.read.return_value=(record,'sha')
    with patch('tools.tech_drawn.TechDrawnLedger',return_value=ledger), \
         patch('tools.tech_drawn.finalize_editorial_state') as finalize, \
         patch('tools.instagram_graph.publish_reel') as publish:
        result=run_tech_drawn('2026-11-28',publish=True,state_token='fixture')
    assert result['instagram_reel_media_id']=='media'
    finalize.assert_called_once();publish.assert_not_called()


def test_first_published_story_failure_never_retries_the_reel(tmp_path,monkeypatch):
    from tools.tech_drawn import run_tech_drawn
    monkeypatch.setenv('IG_GRAPH_ACCESS_TOKEN','fixture')
    monkeypatch.setenv('IG_GRAPH_USER_ID','fixture')
    episode={'episode_id':'phone_heat'}
    script={'edition':'tech_drawn','episode':episode}
    artifact={'script':script,'video':'fixture.mp4','cover':'fixture.jpg','caption':'fixture',
              'quality':{'sha256':'a'*64,'run_report':{'fixture_sha256':'b'*64}}}
    ledger=Mock();ledger.read.return_value=(None,None);ledger.write.return_value='sha'
    state=Mock();state.read_path.return_value=({'approved':True,'first_publish_confirmed':True},'sha')
    with patch('tools.tech_drawn_artifact.validate_artifact',return_value=artifact), \
         patch('tools.tech_drawn.TechDrawnState',return_value=state), \
         patch('tools.tech_drawn.TechDrawnLedger',return_value=ledger), \
         patch('tools.tech_drawn.finalize_editorial_state'), \
         patch('tools.tech_history.publication_day_guard'), \
         patch('tools.delivery_queue.defer',return_value=None), \
         patch('tools.delivery_queue.acknowledge'), \
         patch('tools.reel_pacing.confirm'), \
         patch('tools.instagram_graph.publish_reel',return_value={'instagram_reel_media_id':'media'}) as reel, \
         patch('tools.instagram_graph.publish_video_story',side_effect=RuntimeError('story failed')):
        result=run_tech_drawn('2026-11-28',publish=True,state_token='fixture',prepared_dir=tmp_path)
    assert result['published'] and result['story_state']=='unconfirmed'
    assert reel.call_count==1


def test_unapproved_preview_is_blocked_before_any_publish(tmp_path):
    from tools.tech_drawn import run_tech_drawn
    artifact={'script':{'edition':'tech_drawn','episode':{'episode_id':'phone_heat'}},
              'quality':{'sha256':'a'*64,'run_report':{'fixture_sha256':'b'*64}}}
    state=Mock();state.read_path.return_value=(None,None)
    with patch('tools.tech_drawn_artifact.validate_artifact',return_value=artifact), \
         patch('tools.tech_drawn.TechDrawnState',return_value=state), \
         patch('tools.instagram_graph.publish_reel') as reel:
        with pytest.raises(ValueError,match='has not been approved'):
            run_tech_drawn('2026-11-28',publish=True,state_token='fixture',prepared_dir=tmp_path)
    reel.assert_not_called()
