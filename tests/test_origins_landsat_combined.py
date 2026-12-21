"""Combined Landsat regression: one confirmed minute wait, no caption repair call."""
from copy import deepcopy
import json
from unittest.mock import Mock

from tools import groq_client, openrouter_client as provider, origins_archive_preview as archive
from tools import review_budget, review_retry_state, tech_history, tech_video_editor

WRITER='openai/gpt-oss-120b:free'
CRITIC='qwen/qwen3.8-27b:free'


def run_sequence(folder, patcher):
    data=archive.load_plan('landsat-1')
    original=data['episode']
    bound=archive.BoundArchive(folder, folder/'archive/master.m4v', data)
    why_collision=original['scenes'][-1]['narration'].split('. ')[-1]
    calls=[]
    verdict={**dict.fromkeys(('supported','clear','specific_hook','concrete_payoff','filmable','adds_non_obvious_detail'),True),
             'issues':[], 'scene_evidence':[{'scene':i,'fact_indices':[i+1]} for i in range(3)]}
    def http(*_, **kwargs):
        payload=kwargs['json']
        prompt=json.loads(payload['messages'][1]['content'])
        stage='critic' if 'proposed_scenes' in prompt else 'writer' if 'original_scenes' in prompt else 'unexpected'
        model=payload['model']
        calls.append((stage,model))
        ix=len(calls)
        if ix==1:
            assert stage=='critic'
            body={'error':{'metadata':{'limit_source':'openrouter_free_tier_per_minute','headers':{'X-RateLimit-Limit':'20'}}}}
            status,headers=429,{'Retry-After':'1'}
        else:
            status,headers=200,{}
            if ix==2:
                assert stage=='critic'
                answer={**verdict,'supported':False,'scene_evidence':[], 'issues':[{
                  'scene':0,'field':'narration','quote':'experimental backup scanner',
                  'defect':'The first critic fixture requires an editorial rewrite.'}]}
            elif ix==3:
                assert stage=='writer'
                answer={'scenes':deepcopy(original['scenes']),'share_reason':why_collision}
            elif ix==4:
                assert stage=='critic' and model==CRITIC
                assert prompt['proposed_why_it_matters']==original['share_reason']
                assert prompt['proposed_cover_title']==original['cover_title']
                answer=verdict
            else:
                raise AssertionError('Unexpected extra provider call')
            body={'model':model,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(answer)}}]}
        res=Mock(status_code=status,headers=headers)
        res.iter_content.return_value=iter([json.dumps(body).encode()])
        return Mock(__enter__=Mock(return_value=res),__exit__=Mock(return_value=False))
    elapsed=Mock()
    patcher.setenv('ACTIONS_PROVIDER_FAST_FAIL','1')
    patcher.setenv('OPENROUTER_API_KEY','fake-only')
    patcher.setenv('GROQ_API_KEY','fake-only')
    patcher.setenv('REVIEW_PRIMARY_PROVIDER','openrouter')
    patcher.setattr(provider,'_DAILY_QUOTA_RESET',0)
    patcher.setattr(provider,'_CACHED_REVIEW_MODELS',{False:[WRITER,CRITIC]})
    patcher.setattr(provider,'_filter_rate_limited_models',lambda m:m)
    patcher.setattr(provider.requests,'post',http)
    patcher.setattr(provider.time,'sleep',elapsed)
    patcher.setattr(review_budget,'require_lane_budget',Mock())
    patcher.setattr(review_budget,'record_call',Mock())
    patcher.setattr(review_retry_state,'provider_reset',lambda _:0)
    patcher.setattr(groq_client,'generate_json',Mock(side_effect=AssertionError('No Groq needed in this fixture')))
    with provider.review_request_budget():
        episode,review=tech_video_editor.prepare_episode(original,folder,archive_beats=bound.editorial_beats(),
                 archive_stage=lambda stage:tech_history._archive_stage(folder,stage))
        assert provider.remaining_review_requests()==provider._REVIEW_REQUEST_LIMIT-4
    elapsed.assert_called_once_with(1.25)
    assert calls==[('critic',WRITER),('critic',WRITER),('writer',WRITER),('critic',CRITIC)]
    assert review['passed'] and episode['share_reason']==original['share_reason']
    return episode,review


def test_combined_caption_collision_and_confirmed_minute_reset(tmp_path,monkeypatch,capsys):
    run_sequence(tmp_path,monkeypatch)
    out=capsys.readouterr().out
    assert 'editorial_pinned_caption_fallback' in out
    assert 'editorial_why_repair' not in out
    assert 'openrouter_free_tier_per_minute' in out
    assert 'fake-only' not in out
