import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import render as r


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads(r.FIXTURE.read_text())
        self.words=[]
        for i, word in enumerate(' '.join(r.SCRIPT).split()):
            self.words.append({'text':word,'start':i*.4,'end':i*.4+.3})
        self.dur=len(self.words)*.4+.1
        self.bounds=r.align(self.words,self.dur)

    def test_fixture(self): self.assertIs(r.validate(self.data),self.data)
    def test_reject_unknown_actions_assets_keys_and_labels(self):
        for path,value in [(('scenes',0,'events'),[{'action':'execute','target':'phone','start_fraction':0,'end_fraction':1,'params':{}}]),(('scenes',0,'base_state','label'),'FAKE'),(('scenes',1,'events',0,'target'),'../bad'),(('__bad',),True)]:
            d=copy.deepcopy(self.data); target=d
            for key in path[:-1]: target=target[key]
            target[path[-1]]=value
            with self.subTest(path=path),self.assertRaises(ValueError): r.validate(d)
    def test_reject_nonfinite_and_bad_points(self):
        for event in [dict(action='reveal',target='label',start_fraction=math.nan,end_fraction=1,params={'opacity':1}),dict(action='slide',target='phone',start_fraction=0,end_fraction=1,params={'from':[0,0],'to':[1.1,0]})]:
            d=copy.deepcopy(self.data); d['scenes'][0]['events']=[event]
            with self.assertRaises(ValueError): r.validate(d)
    def test_timing_and_phrase(self):
        self.assertEqual(self.bounds[0]['start'],0)
        self.assertEqual(self.bounds[-1]['end'],self.dur)
        for sid, phrase in r.PHRASES.items(): self.assertGreaterEqual(r.phrase_time(self.words,self.bounds[sid-1],phrase),self.bounds[sid-1]['start'])
        with self.assertRaises(ValueError): r.phrase_time(self.words,self.bounds[0],'missing phrase')
    def test_captions_cover_and_escape(self):
        chunks=r.caption_chunks(self.words,r.font(54))
        self.assertEqual(r.words_of(' '.join(' '.join(lines) for _,_,lines in chunks)),r.words_of(' '.join(r.SCRIPT)))
        self.assertTrue(all(len(lines)<=2 for _,_,lines in chunks))
        self.assertEqual(r.ass_escape('{a}'),r'\{a\}')
    def test_frame_determinism_and_all_scenes(self):
        for scene,b in zip(self.data['scenes'],self.bounds):
            for t in (b['start'],(b['start']+b['end'])/2,b['end']-.01):
                frame=r.draw_frame(scene,b,self.words,t,(270,480)); self.assertEqual(frame.size,(270,480)); self.assertIsNotNone(frame.getbbox())
                self.assertEqual(frame.tobytes(),r.draw_frame(scene,b,self.words,t,(270,480)).tobytes())
        first=r.draw_frame(self.data['scenes'][0],self.bounds[0],self.words,.01,(270,480)).tobytes()
        later=r.draw_frame(self.data['scenes'][0],self.bounds[0],self.words,.3,(270,480)).tobytes()
        self.assertNotEqual(first,later)
    def test_audio_cache_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder); (p/'narration.mp3').write_bytes(b'a'); (p/'words.json').write_text('[]'); (p/'audio_manifest.json').write_text(json.dumps({'rate':'+0%','hash':'bad'}))
            with self.assertRaisesRegex(ValueError,'does not match'): r.get_audio(p,self.data,True)
    def test_audio_cache_match(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder); (p/'narration.mp3').write_bytes(b'a'); (p/'words.json').write_text(json.dumps(self.words));
            manifest={'rate':'+0%','hash':r.audio_key(self.data['voice'],'+0%'),'audio_sha256':hashlib.sha256((p/'narration.mp3').read_bytes()).hexdigest(),'words_sha256':hashlib.sha256((p/'words.json').read_bytes()).hexdigest()}
            (p/'audio_manifest.json').write_text(json.dumps(manifest))
            with patch.object(r,'duration',return_value=self.dur): self.assertEqual(r.get_audio(p,self.data,True)[0],self.words)

    def test_natural_rate_keeps_short_narration_without_resynthesis(self):
        short_words=[{**w,'start':w['start']*.7,'end':w['end']*.7} for w in self.words]
        async def fake_speech(text, path, voice, rate):
            path.write_bytes(b'audio'); return short_words
        with tempfile.TemporaryDirectory() as folder, patch.object(r,'speech',fake_speech), \
                patch.object(r,'duration',return_value=self.dur*.7), \
                patch.object(r,'trim_silence',side_effect=lambda src,words,dst:(dst.write_bytes(src.read_bytes()) and (0,'none'))):
            _, manifest, requests = r.get_audio(Path(folder),self.data,False,natural_rate=True)
            self.assertEqual(manifest['rate'],'+0%')
            self.assertEqual(len(requests),1)


if __name__=='__main__': unittest.main()
