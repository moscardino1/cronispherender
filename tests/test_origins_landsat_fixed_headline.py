import json
from unittest.mock import Mock

import pytest

from tools import landsat_fixed_headline as fixed
from tools import origins_archive_preview as archive
from tools import tech_history, tech_video_editor
from tools.openrouter_client import ReviewUnavailable


def source(doc):
    return {'publisher':fixed.PUBLISHER,'url':fixed.URL,
            'text':'Landsat 1 and the Multispectral Scanner System (MSS). '+doc}


def verd():
    return {**dict.fromkeys(('supported','clear','specific_hook','concrete_payoff','filmable','adds_non_obvious_detail'),True),
            'issues':[],'scene_evidence':[{'scene':i,'fact_indices':[i+1]} for i in range(3)],
            '_review_model':'groq/openai/gpt-oss-120b'}


def test_fixed_landsat_uses_fresh_exact_text_no_model_and_blocks_other_episodes():
    episode=archive.load_plan('landsat-1')['episode']
    reader=Mock(return_value=source(fixed.PASSAGE))
    claim=fixed.bind(fixed.HEADLINE,episode,source_reader=reader)
    assert claim['model'] is None and claim['method']==fixed.FORMAT
    reader.assert_called_once_with({'name':fixed.PUBLISHER,'url':fixed.URL})
    assert fixed.require_fresh(claim,episode,source_reader=reader)==claim
    with pytest.raises(ValueError,match='Only the fixed'):
        fixed.bind(fixed.HEADLINE,archive.load_plan('tiros-1')['episode'],source_reader=reader)
    with pytest.raises(ValueError,match='Only the fixed'):
        fixed.bind('Landsat 1 discovered a new continent.',episode,source_reader=reader)
    for doc in (fixed.PASSAGE.replace('primary','only'),fixed.PASSAGE.replace('\u2014','-')):
        with pytest.raises(ValueError,match='exact fixed'):
            fixed.bind(fixed.HEADLINE,episode,source_reader=lambda _:source(doc))


@pytest.mark.parametrize('change',[{'passage':'part of a different passage'},
                                   {'url':'https://example.invalid/related'},{'publisher':'Not NASA'}])
def test_receiver_rejects_changed_passage_or_provenance(change):
    episode=archive.load_plan('landsat-1')['episode']; reader=lambda _:source(fixed.PASSAGE)
    claim=fixed.bind(fixed.HEADLINE,episode,source_reader=reader)
    claim['evidence'][0].update(change)
    with pytest.raises(ValueError,match='pinned source passage'):
        fixed.require_fresh(claim,episode,source_reader=reader)


def test_separate_fixed_source_gate_runs_before_speech_and_preserves_critic(tmp_path,monkeypatch):
    from tools import openrouter_client,post_evidence
    original=archive.load_plan('landsat-1')['episode']
    bound=archive.BoundArchive(tmp_path,tmp_path/'unused',archive.load_plan('landsat-1'))
    calls=[]
    def model(*,user,**kwargs):
        req=json.loads(user)
        assert 'proposed_scenes' in req and req['proposed_cover_title']==fixed.HEADLINE
        calls.append('critic')
        return verd()
    monkeypatch.setattr(openrouter_client,'review_json',model)
    episode,review=tech_video_editor.prepare_episode(original,tmp_path,archive_beats=bound.editorial_beats())
    assert calls==['critic'] and review['passed']
    monkeypatch.setattr(post_evidence,'historical_source',lambda spec,*,exact_url: source('The supporting sentence is now gone.'))
    speech=Mock(side_effect=AssertionError('No speech when source no longer supports the headline'))
    monkeypatch.setattr(tech_history,'synthesize_episode',speech)
    with pytest.raises(tech_history.HeadlineEvidenceError,match='lost its exact'):
        tech_history._render_episode(episode,archive.PILOT_DAY,tmp_path,review,archive_plan=bound)
    speech.assert_not_called(); assert not (tmp_path/'headline_evidence.json').exists()
    assert calls==['critic']
    monkeypatch.setattr(post_evidence,'historical_source',lambda spec,*,exact_url: source(fixed.PASSAGE))
    speech.side_effect=RuntimeError('stop right after headline evidence')
    with pytest.raises(RuntimeError,match='stop right after'):
        tech_history._render_episode(episode,archive.PILOT_DAY,tmp_path,review,archive_plan=bound)
    assert json.loads((tmp_path/'headline_evidence.json').read_text())['method']==fixed.FORMAT
    assert calls==['critic']


def test_fixed_title_is_still_subject_to_critic(tmp_path,monkeypatch):
    from tools import openrouter_client
    data=archive.load_plan('landsat-1'); bound=archive.BoundArchive(tmp_path,tmp_path/'unused',data)
    unavailable=Mock(side_effect=ReviewUnavailable('critic throttled'))
    monkeypatch.setattr(openrouter_client,'review_json',unavailable)
    with pytest.raises(ReviewUnavailable,match='critic throttled'):
        tech_video_editor.prepare_episode(data['episode'],tmp_path,archive_beats=bound.editorial_beats())
    assert not (tmp_path/'editorial_plan.json').exists()


def test_receiver_rejects_fake_critic_even_when_fixed_title_is_good(monkeypatch):
    from tools import origins_archive_receiver as r,post_evidence
    original=archive.load_plan('landsat-1')['episode']; reader=lambda spec,*,exact_url: source(fixed.PASSAGE)
    monkeypatch.setattr(post_evidence,'historical_source',reader)
    claim=fixed.bind(fixed.HEADLINE,original)
    quality={'automated_review':{'editorial':{'writer_model':'source-reviewed-catalog','verdict':verd()}}}
    assert r._require_review_models({'headline_claim':claim},quality,tracked_original=original)=={
        'critic':'groq/openai/gpt-oss-120b','headline_method':fixed.FORMAT}
    quality['automated_review']['editorial']['verdict']['_review_model']='local-engineering-stub'
    with pytest.raises(r.ReceiptRejected):
        r._require_review_models({'headline_claim':claim},quality,tracked_original=original)
