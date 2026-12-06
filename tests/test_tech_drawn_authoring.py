import copy
import hashlib
import json
import unittest
from unittest.mock import Mock

from tools.tech_drawn_authoring import (ASSETS, NeedsAsset, TopicPoolExhausted, anchor_index,
    author, build_episode, load_catalog, select_topic, validate_plan, validate_source_url)


def scene(i):
    words=['A phone runs a busy game and shows a simple moving ball clearly while its processor works on the demanding task.']*6
    words[0]='Your phone gets hot while the game slows down. Why?'
    words[-1]='Lower workloads can reduce heat so performance may recover again.'
    return {'id':i,'narration':words[i-1],
            'base_state':{'persistent_id':'phone','label':'none','heat':'medium','game':'smooth',
                          'cross_section':False,'protection':False,'chip_activity':'high'},
            'events':[],'phrase_anchor':''}


def sample():
    return {'title':'Why does a phone slow down?', 'question':'Why does a phone slow down?',
            'labels':['HEAT BUILDS'], 'scenes':[scene(i) for i in range(1,7)]}


def review_ok(url):
    return {'supported':True,'answers_question':True,'illustration_relevant':True,'title_supported':True,'issues':[], '_review_model':'reviewer:free', 'scene_support':[
        {'scene':i,'source_url':url,'quote':'The source supports this fixture claim'} for i in range(1,7)]}


class TestAuthoring(unittest.TestCase):
    def setUp(self):
        self.topic={'id':'fixture','question':'Why does a phone slow down?','angle':'heat',
                    'sources':['https://developer.android.com/games/optimize/power'], 'status':'available','used_date':None}
        self.source={'url':self.topic['sources'][0],'text':'The source supports this fixture claim'}
        self.source['sha256']=hashlib.sha256(self.source['text'].encode()).hexdigest()
    def test_source_support_rejection(self):
        with self.assertRaisesRegex(ValueError,'Source-support'):
            author(self.topic,[self.source],writer=Mock(return_value={**sample(),'_review_model':'writer:free'}),
                   reviewer=Mock(return_value={'supported':False,'issues':['unsupported']}))
    def test_same_underlying_model_cannot_review_its_own_work(self):
        verdict=review_ok(self.source['url']); verdict['_review_model']='openai/example:free'
        with self.assertRaisesRegex(ValueError,'Independent reviewer'):
            author(self.topic,[self.source],writer=Mock(return_value={**sample(),'_review_model':'groq/openai/example'}),
                   reviewer=Mock(return_value=verdict))
    def test_unknown_asset_and_missing_persistent(self):
        p=sample();p['scenes'][1]['base_state']['persistent_id']='mystery'
        with self.assertRaises(NeedsAsset): validate_plan(p,self.topic)
        p=sample();p['scenes'][1]['base_state']['persistent_id']='battery'
        with self.assertRaisesRegex(ValueError,'Persistent'): validate_plan(p,self.topic)
    def test_bad_or_ambiguous_anchor(self):
        p=sample();p['scenes'][1]['base_state']['label']='HEAT BUILDS';p['scenes'][1]['phrase_anchor']='missing'
        with self.assertRaisesRegex(ValueError,'anchor'): validate_plan(p,self.topic)
        with self.assertRaisesRegex(ValueError,'anchor'): anchor_index('hot phone and hot phone','hot phone')
    def test_word_band_and_hook(self):
        for n in (2,201):
            p=sample();p['scenes'][2]['narration']='word '*n
            with self.assertRaisesRegex(ValueError,'90–200'): validate_plan(p,self.topic)
        p=sample();p['scenes'][0]['narration']=p['scenes'][0]['narration'].replace('?','.')
        with self.assertRaisesRegex(ValueError,'hook'): validate_plan(p,self.topic)
    def test_word_band_boundaries(self):
        for count in (89,90,150,200,201):
            p=sample()
            other=sum(len(s['narration'].split()) for s in p['scenes'] if s['id'] != 2)
            p['scenes'][1]['narration']='word ' * (count-other)
            if 90 <= count <= 200:
                validate_plan(p,self.topic)
            else:
                with self.assertRaisesRegex(ValueError,'90–200'): validate_plan(p,self.topic)
    def test_invalid_cover_title_fails_before_review(self):
        p=sample();p['title']='Phone heat'
        reviewer=Mock()
        with self.assertRaisesRegex(ValueError,'complete factual title'):
            author(self.topic,[self.source],writer=Mock(return_value={**p,'_review_model':'writer:free'}),reviewer=reviewer)
        reviewer.assert_not_called()
    def test_valid_authoring_provenance(self):
        p=sample(); self.assertTrue(90 <= sum(len(s['narration'].split()) for s in p['scenes']) <=200)
        result=author(self.topic,[self.source],writer=Mock(return_value={**copy.deepcopy(p),'_review_model':'writer:free'}),
                      reviewer=Mock(return_value=review_ok(self.source['url'])))
        self.assertIsNone(result['model_calls'])
        self.assertIsNone(result['token_usage'])
        self.assertEqual(result['source_hashes'][self.source['url']],self.source['sha256'])
    def test_missing_hook_gets_one_bounded_writer_retry_then_independent_review(self):
        first=sample(); first['scenes'][0]['narration']=first['scenes'][0]['narration'].replace('Why?', 'Why.')
        fixed=copy.deepcopy(first); fixed['scenes'][0]['narration']=fixed['scenes'][0]['narration'].replace('Why.', 'Why?')
        writer=Mock(side_effect=[{**first,'_review_model':'writer:free'}, {**fixed,'_review_model':'writer:free'}])
        reviewer=Mock(return_value=review_ok(self.source['url']))
        result=author(self.topic,[self.source],writer=writer,reviewer=reviewer)
        self.assertEqual(writer.call_count,2)
        self.assertIn('question mark',json.loads(writer.call_args_list[1].kwargs['user'])['correction'])
        self.assertEqual(result['plan'],fixed)
        reviewer.assert_called_once()
    def test_hook_retry_does_not_change_other_scenes_or_loop(self):
        first=sample(); first['scenes'][0]['narration']=first['scenes'][0]['narration'].replace('Why?', 'Why.')
        altered=copy.deepcopy(first); altered['scenes'][0]['narration']=altered['scenes'][0]['narration'].replace('Why.', 'Why?')
        altered['scenes'][1]['narration'] += ' New detail.'
        writer=Mock(side_effect=[{**first,'_review_model':'writer:free'}, {**altered,'_review_model':'writer:free'}])
        reviewer=Mock()
        with self.assertRaisesRegex(ValueError,'changed other'):
            author(self.topic,[self.source],writer=writer,reviewer=reviewer)
        self.assertEqual(writer.call_count,2)
        reviewer.assert_not_called()

    def test_unrelated_invalid_plan_does_not_trigger_hook_retry(self):
        invalid=sample(); invalid['title']='Short'
        writer=Mock(return_value={**invalid,'_review_model':'writer:free'})
        with self.assertRaisesRegex(ValueError,'title'):
            author(self.topic,[self.source],writer=writer,reviewer=Mock())
        writer.assert_called_once()
    def test_pool_and_urls(self):
        with self.assertRaises(TopicPoolExhausted): select_topic({'topics':[]})
        with self.assertRaises(ValueError): validate_source_url('https://example.org/article')
        self.assertEqual(select_topic(load_catalog())['id'], 'phone_heat')
    def test_fixture_is_stable_with_identical_inputs(self):
        def generate(**kwargs): return {**copy.deepcopy(sample()),'_review_model':'writer:free'}
        def review(**kwargs): return review_ok(self.source['url'])
        args={'authored_at':'2026-11-28T20:30:00-05:00','writer':generate,'reviewer':review}
        one=build_episode(self.topic,[self.source],**args)
        two=build_episode(self.topic,[self.source],**args)
        self.assertEqual(one,two)
        self.assertEqual(one['schema_version'],2)
        self.assertEqual(one['authoring']['topic_id'],'fixture')
    def test_event_rejects_unsafe_parameters(self):
        p=sample();p['scenes'][1]['events']=[{'action':'slide','target':'phone','start_fraction':0,
            'end_fraction':1,'params':{'from':[0,0],'to':[1,float('nan')]}}]
        with self.assertRaisesRegex(ValueError,'slide'): validate_plan(p,self.topic)

if __name__=='__main__': unittest.main()
