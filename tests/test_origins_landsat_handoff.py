from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock
import shutil
import subprocess

import pytest

from tools import origins_archive_preview as archive


def test_landsat_rights_and_preview_mode_are_distinct():
    landsat = archive.load_plan('landsat-1')
    tiros = archive.load_plan('tiros-1')
    assert landsat['asset']['rights']['publication_cleared'] is True
    assert tiros['asset']['rights']['publication_cleared'] is False
    assert landsat['episode']['archive_preview']['published'] is False
    assert landsat['episode']['archive_preview']['plan_sha256'] != tiros['episode']['archive_preview']['plan_sha256']
    assert landsat['episode']['id'] != tiros['episode']['id']


@pytest.mark.parametrize('field,value', [('url', archive.ASSET_URL), ('credit','NASA / NOAA'), ('sha256', '0'*64)])
def test_landsat_refuses_substituted_asset(field, value):
    plan = archive.load_plan('landsat-1')
    plan['asset'][field]=value
    with pytest.raises(ValueError,match='rights pin'):
        archive._validate_landsat(plan)


def test_landsat_is_not_a_receiver_approved_episode_even_if_source_rights_clear(tmp_path, monkeypatch):
    from tools import tech_history
    from tools.tech_history_artifact import validate_artifact, FILES
    path=tmp_path/'file';path.mkdir()
    for name,_ in FILES.values(): (path/name).write_bytes(b'placeholder')
    plan=archive.load_plan('landsat-1')
    (path/'script.json').write_text(json.dumps(plan['episode']))
    (path/'video_quality.json').write_text('{}')
    selector=Mock(side_effect=AssertionError('Production assignment must not run'))
    monkeypatch.setattr(tech_history,'select_episode',selector)
    with pytest.raises(ValueError,match='cannot be promoted'):
        validate_artifact(path, archive.PILOT_DAY, token='must-not-be-used')
    selector.assert_not_called()


def test_credits_use_the_individual_archive_provider(tmp_path):
    from tools.reel_credits import render_end_card
    from PIL import Image
    plan=archive.load_plan('landsat-1')
    items=archive.BoundArchive(tmp_path,tmp_path/'master',plan)
    photo=tmp_path/'source.jpg'; Image.new('RGB',(1200,1400),'orange').save(photo)
    _,receipt=render_end_card(tmp_path,['Historical source: NASA Science\nhttps://science.nasa.gov/mission/landsat-1/'],
                            series='Tech Origins',background_photo=photo,
                            private_archive_credits=(items.credit,items.photo_credit))
    assert receipt['brand']['footer']=='Source: NASA Science · Footage: NASA / Goddard Space Flight Center'
    assert list(receipt['caption_credits'])==[items.credit,items.photo_credit]
    assert 'NOAA' not in receipt['brand']['footer']


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='needs local video tools')
def test_archive_trim_removes_inherited_timecode_stream(tmp_path):
    original=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=30',
                    '-t','4','-c:v','libx264','-threads','1','-timecode','00:00:00:00',str(original)],check=True)
    _,_,original_streams=archive._probe(original)
    assert {x['codec_type'] for x in original_streams}=={'video','data'}
    plan=archive.load_plan('landsat-1'); output=tmp_path/'clip.mp4'
    beat=deepcopy(plan['beats'][0]); beat.update({'in': 0.0, 'out': 3.5})
    archive.BoundArchive(tmp_path,original,plan)._trim(output,beat,3.5)
    _,_,streams=archive._probe(output)
    assert [x['codec_type'] for x in streams]==['video']
