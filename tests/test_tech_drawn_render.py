"""Offline tests for the production fixture adapter; no TTS is requested."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools import tech_drawn_authoring as authoring
from tools import tech_drawn_render as render
from tests.test_tech_drawn_authoring import sample, review_ok


class ProductionFixtureTests(unittest.TestCase):
    def setUp(self):
        self.topic={'id':'fixture','question':'Why does a phone slow down?','angle':'heat',
                    'sources':['https://developer.android.com/games/optimize/power'], 'status':'available','used_date':None}
        import hashlib
        self.source={'url':self.topic['sources'][0],'text':'The source supports this fixture claim'}
        self.source['sha256']=hashlib.sha256(self.source['text'].encode()).hexdigest()
        self.fixture=authoring.build_episode(self.topic,[self.source],authored_at='2026-11-28T20:30:00-05:00',
            writer=Mock(return_value={**sample(),'_review_model':'writer:free'}),reviewer=Mock(return_value=review_ok(self.source['url'])))
        self.script=[s['narration'] for s in self.fixture['scenes']]
        self.words=[{'text':word,'start':i*.4,'end':i*.4+.3} for i,word in enumerate(' '.join(self.script).split())]
        self.duration=len(self.words)*.4+.1
    def test_validate_fixture_and_reject_extra_keys(self):
        self.assertEqual(render.validate(self.fixture),self.fixture)
        malformed=copy.deepcopy(self.fixture);malformed['__bad']='x'
        with self.assertRaises(ValueError): render.validate(malformed)
    def test_duration_boundaries(self):
        self.assertEqual([render.video_duration_ok(n) for n in (39,40,60,90,91)],
                         [False,True,True,True,False])
    def test_scene_boundaries_and_punctuation(self):
        boundaries=render.align(self.words,self.duration,self.script)
        self.assertEqual(len(boundaries),len(self.script))
        self.assertEqual(boundaries[0]['start'],0)
        self.assertEqual(boundaries[-1]['end'],self.duration)
        self.assertEqual(render.restore_punctuation(self.words,self.script)[0]['text'],self.words[0]['text'])
    def test_complete_caption_word_coverage(self):
        chunks=render.caption_chunks(self.words,render.font(54))
        self.assertEqual(render.words_of(' '.join(' '.join(lines) for _,_,lines in chunks)),render.words_of(' '.join(self.script)))
        self.assertTrue(all(len(lines)<=2 for _,_,lines in chunks))
        self.assertTrue(all(3<=sum(len(line.split()) for line in lines)<=5 for _,_,lines in chunks))
    def test_frames_are_deterministic_and_move(self):
        bounds=render.align(self.words,self.duration,self.script)
        self.assertEqual({s['base_state']['persistent_id'] for s in self.fixture['scenes']},{'phone'})
        self.assertEqual((render.BG,render.WHITE,render.BLUE,render.MUTED,render.HEAT),
                         ('#07090D','#FFFFFF','#65A9FF','#B8C6D9','#FF9B54'))
        for scene,bound in zip(self.fixture['scenes'],bounds):
            for stamp in (bound['start'],(bound['start']+bound['end'])/2,bound['end']-.01):
                first=render.draw_frame(scene,bound,self.words,stamp,(270,480))
                self.assertEqual(first.tobytes(),render.draw_frame(scene,bound,self.words,stamp,(270,480)).tobytes())
        self.assertNotEqual(render.draw_frame(self.fixture['scenes'][0],bounds[0],self.words,0,(270,480)).tobytes(),
                            render.draw_frame(self.fixture['scenes'][0],bounds[0],self.words,.25,(270,480)).tobytes())
    def test_missing_fact_review_fails(self):
        fixture=copy.deepcopy(self.fixture);fixture['authoring']['review_verdicts']['supported']=False
        with self.assertRaisesRegex(ValueError,'fact review'): render.validate(fixture)
    def test_audio_cache_requires_exact_script_voice_and_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder); (out/'narration.mp3').write_bytes(b'voice')
            (out/'words.json').write_text(json.dumps(self.words))
            digest=lambda name:hashlib.sha256((out/name).read_bytes()).hexdigest()
            manifest={'rate':'+0%','hash':render.audio_key(self.fixture['voice'],'+0%',self.script),
                      'audio_sha256':digest('narration.mp3'),'words_sha256':digest('words.json')}
            (out/'audio_manifest.json').write_text(json.dumps(manifest))
            with patch.object(render,'duration',return_value=self.duration):
                self.assertEqual(render.get_audio(out,self.fixture,True)[0],self.words)
                (out/'narration.mp3').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'does not match'): render.get_audio(out,self.fixture,True)
    def test_tts_retry_delay_is_bounded(self):
        err=Mock();err.headers={'Retry-After':'120'}
        self.assertEqual(render.tts_retry_delay(err,0),30)
        err.headers={'Retry-After':'not-a-number'}
        self.assertEqual(render.tts_retry_delay(err,1),4)

if __name__=='__main__': unittest.main()
