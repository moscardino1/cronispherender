import shutil
import subprocess
import pytest
from tools.archival_media import reusable_archival_license, search_commons_archival, search_archive_org
from tools.preview_then_now import refuse_publish_environment
from tools.tech_video_review import VisualPlanRejected, require_frame_verdict
from tools.then_now import archival_label, render_then_now


@pytest.mark.parametrize('url,valid', [
    ('https://creativecommons.org/publicdomain/zero/1.0/', True),
    ('https://creativecommons.org/publicdomain/mark/1.0/', True),
    ('https://creativecommons.org/licenses/by/4.0/', True),
    ('https://creativecommons.org/licenses/by-sa/3.0/', True),
    ('https://creativecommons.org/licenses/by-nc/4.0/', False),
    ('https://creativecommons.org/licenses/by-nd/4.0/', False),
    ('https://unknown.example/license', False), ('', False),
])
def test_licence_filter(url, valid):
    assert reusable_archival_license(url) is valid


def test_no_invented_date():
    assert archival_label({'date': ''}) == 'Archival photograph'
    assert archival_label({'date': '1945'}) == 'Then: 1945'


def test_commons_and_archive_require_license_and_creator(monkeypatch):
    commons = {'query': {'pages': {'1': {'pageid': 1, 'title': 'File:historical.jpg',
        'imageinfo': [{'url': 'https://upload.wikimedia.org/a.jpg', 'descriptionurl': 'https://commons.wikimedia.org/wiki/File:a.jpg',
        'mime': 'image/jpeg', 'extmetadata': {'Artist': {'value': 'Photographer'},
        'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by/4.0/'}}}]}}}}
    monkeypatch.setattr('tools.archival_media.request_json', lambda *a, **k: commons)
    assert search_commons_archival('camera')[0]['author'] == 'Photographer'
    commons['query']['pages']['1']['imageinfo'][0]['extmetadata']['LicenseUrl']['value'] = 'https://creativecommons.org/licenses/by-nc/4.0/'
    assert not search_commons_archival('camera')
    def archive(url, **kwargs):
        if 'advancedsearch' in url:
            return {'response': {'docs': [{'identifier': 'example'}]}}
        return {'metadata': {'creator': 'Archive author', 'licenseurl': 'https://creativecommons.org/publicdomain/zero/1.0/', 'date': '1920'},
                'files': [{'name': 'image.jpg'}]}
    monkeypatch.setattr('tools.archival_media.request_json', archive)
    assert search_archive_org('camera')[0]['date'] == '1920'


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='ffmpeg required')
def test_render_comparison_duration_and_dimensions(tmp_path):
    for name, color in [('then', 'red'), ('now', 'blue')]:
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        f'color={color}:s=320x240:r=24:d=3', '-c:v', 'libx264', str(tmp_path / f'{name}.mp4')], check=True)
    result = render_then_now({'path': tmp_path / 'then.mp4', 'media_type': 'video/mp4', 'date': '1920'},
                             tmp_path / 'now.mp4', tmp_path / 'result.mp4', 4, {'anchor': 'center', 'crop': 'fill'})
    probe = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height:format=duration', '-of', 'json', str(result)], text=True)
    import json
    data = json.loads(probe)
    assert (data['streams'][0]['width'], data['streams'][0]['height']) == (1080, 1920)
    assert abs(float(data['format']['duration']) - 4) < .05
    from tools.reel_credits import decoded_frame
    early = decoded_frame(result, shutil.which('ffmpeg'), .8).getpixel((540, 960))
    late = decoded_frame(result, shutil.which('ffmpeg'), 3.2).getpixel((540, 960))
    assert early[0] > early[2] and late[2] > late[0]


def test_preview_rejects_publish_environment(monkeypatch):
    monkeypatch.setenv('PUBLISH_HISTORY', 'true')
    with pytest.raises(RuntimeError, match='preview-only'):
        refuse_publish_environment()


def test_archival_photo_exception_requires_scoped_slot_and_not_synthetic():
    verdict = {'scene': 0, 'score': 5, 'subject_visible': True, 'contradiction': False,
               'synthetic_or_still': True, 'synthetic': False, 'text_readable': True,
               'evidence': [{'at_seconds': t, 'observation': 'The physical subject is fully visible.',
                             'subject_box': [0.1, 0.1, 0.9, 0.9]} for t in [1, 2, 3]]}
    require_frame_verdict(verdict, [1, 2, 3], 0, stage='archival', archival_slot=True)
    for stage, scoped in [('archival', False), ('source', True), ('finished', True)]:
        with pytest.raises(VisualPlanRejected):
            require_frame_verdict(verdict, [1, 2, 3], 0, stage=stage, archival_slot=scoped)
    with pytest.raises(VisualPlanRejected):
        require_frame_verdict({**verdict, 'synthetic': True}, [1, 2, 3], 0, stage='archival', archival_slot=True)
