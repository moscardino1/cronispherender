"""Rendered synthetic QA fixture; audio is a test tone, never publication media."""
import copy
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from tools import tech_drawn_authoring as authoring, tech_drawn_render as render
from tools.prepublish_qa import QARejected, check_drawn_reel, check_reel
from tests.test_tech_drawn_authoring import review_ok


def render_fixture(tmp_path_factory, *, white=False):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'): pytest.skip('FFmpeg unavailable')
    base=tmp_path_factory.mktemp('drawn-qa'); out=base/'2026-11-28'; out.mkdir()
    text=['Your game gets slow when the phone gets hot. Why?',
          'Busy processors can produce heat as a demanding game keeps running for a while on your phone.',
          'The phone may reduce processor speed to lower the power it uses and limit additional heat.',
          'That safety response is called thermal throttling and performance can change while the device protects itself.',
          'Reducing the workload gives the phone a chance to cool gradually as its power needs fall.',
          'The slowdown can be a protective response rather than a sign that your phone is broken.']
    scenes=[{'id':i+1,'narration':line,'base_state':{'persistent_id':'phone','label':'none','heat':'medium','game':'smooth',
              'cross_section':False,'protection':False,'chip_activity':'high'},
             'events':[],'phrase_anchor':''} for i,line in enumerate(text)]
    topic={'id':'fixture','question':'Why does your phone slow down?', 'angle':'heat',
           'sources':['https://developer.android.com/games/optimize/power'],'status':'available','used_date':None}
    import hashlib
    source={'url':topic['sources'][0],'text':'The source supports this fixture claim'}
    source['sha256']=hashlib.sha256(source['text'].encode()).hexdigest()
    plan={'title':topic['question'],'question':topic['question'],'labels':['HEAT BUILDS'],'scenes':scenes}
    fixture=authoring.build_episode(topic,[source],authored_at='2026-11-28T20:30:00-05:00',
        writer=lambda **kw:{**copy.deepcopy(plan),'_review_model':'writer:free'},
        reviewer=lambda **kw:review_ok(source['url']))
    fixture_path=base/'synthetic.json'; fixture_path.write_text(json.dumps(fixture,indent=2))
    words=[{'text':w,'start':i*.4,'end':i*.4+.25} for i,w in enumerate(' '.join(text).split())]
    def fake_audio(folder,data,reuse):
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=42',
                        '-y',str(folder/'narration.mp3')],check=True)
        return words,{'rate':'+0%','attempts':[]},[]
    with patch.object(render,'get_audio',side_effect=fake_audio):
        render.render(fixture_path,out,white=white)
    return out


@pytest.fixture(scope='module')
def rendered(tmp_path_factory):
    return render_fixture(tmp_path_factory)


@pytest.fixture(scope='module')
def rendered_white(tmp_path_factory):
    return render_fixture(tmp_path_factory,white=True)


def test_valid_drawn_artifact_passes_and_footage_qa_rejects(rendered):
    assert check_drawn_reel(rendered)['passed']
    with pytest.raises(QARejected): check_reel(rendered)


def test_missing_word_and_duplicate_subtitle_stream_rejected(rendered,monkeypatch):
    quality=json.loads((rendered/'video_quality.json').read_text())
    script=json.loads((rendered/'script.json').read_text()); script['words']=script['words'][:-1]
    with pytest.raises(QARejected): check_drawn_reel(rendered,quality=quality,script=script)
    measured=render.probe(rendered/'tech-drawn.mp4'); measured['streams'].append({'codec_type':'subtitle'})
    monkeypatch.setattr(render,'probe',lambda path:measured)
    with pytest.raises(QARejected,match='codec, stream'): check_drawn_reel(rendered,quality=quality)


def test_bad_series_brand_rejected(rendered):
    quality=json.loads((rendered/'video_quality.json').read_text()); quality['brand']['end']['lane']='TECH FILES'
    with pytest.raises(QARejected): check_drawn_reel(rendered,quality=quality)


def test_static_opening_and_late_narration_are_rejected(rendered,monkeypatch):
    from PIL import Image
    import tools.reel_credits as credits
    monkeypatch.setattr(credits,'decoded_frame',lambda *args:Image.new('RGB',(1080,1920),'white'))
    with pytest.raises(QARejected,match='static'): check_drawn_reel(rendered)
    script=json.loads((rendered/'script.json').read_text()); script['words'][0]['start']=.6
    with pytest.raises(QARejected): check_drawn_reel(rendered,script=script)


def test_footage_script_cannot_enter_drawn_qa(rendered):
    with pytest.raises(QARejected,match='only the Tech, Drawn edition'):
        check_drawn_reel(rendered,script={'edition':'tech_files'})


def test_encoded_drawn_preview_passes_authenticated_upload(rendered,tmp_path,monkeypatch):
    import io
    import app
    from tools.tech_drawn_artifact import FILES
    monkeypatch.chdir(tmp_path);monkeypatch.setenv('SCHEDULED_POST_SECRET','test-secret')
    files={field:(io.BytesIO((rendered/filename).read_bytes()),filename) for field,(filename,_) in FILES.items()}
    response=app.app.test_client().post('/api/tech-drawn-artifact?date=2026-11-28&publish=false',data=files,
        headers={'X-Scheduled-Post-Secret':'test-secret'})
    assert response.status_code==200, response.json
    assert response.json['published'] is False



def test_encoded_white_drawn_keeps_diagrams_and_requires_exact_export(rendered_white):
    from tools.tech_drawn_artifact import require_queued_export, validate_artifact
    from tools.white_story import FORMAT

    artifact=validate_artifact(rendered_white,'2026-11-28')
    quality=artifact['quality']
    script=artifact['script']
    qa=json.loads((rendered_white/'prepublish_qa.json').read_text())
    assert script['presentation']==qa['brand']==FORMAT
    assert script['episode']['scenes']==script['scenes']
    assert qa['white_story_meme']['art']
    assert quality['source_end_card']['white_follow']['series']=='Tech, Drawn'
    queued={'script':script,'video_sha256':quality['sha256'],'cover_sha256':quality['cover_sha256']}
    require_queued_export(artifact,queued)
    with pytest.raises(ValueError,match='exact approved export'):
        require_queued_export(artifact,{**queued,'cover_sha256':'0'*64})
