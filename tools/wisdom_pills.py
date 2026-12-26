"""Manual Wisdom Pills delivery, bound to one GitHub run and one reviewed export."""
import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from flask import Blueprint, jsonify, request
from PIL import Image
from tools import instagram_graph
from tools.render_reel_preview import authorized_action
from tools.tech_history_state import HistoryLedger, find_published

ROUTE = '/wisdom-pills'
WORKFLOW = 'moscardino1/cronispherender/.github/workflows/wisdom-pills.yml@refs/heads/main'
AUDIENCE = 'cronisphere-wisdom-pills-send'
ENVIRONMENT = 'cronisphere-one-button-hot'
ACTOR_ID = '9267948'
FILES = {'final_reel.mp4', 'cover.png', 'caption.txt', '01_research.json', '02_script.json', 'manifest.json'}
ROOT = Path('output/wisdom_pills')


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Sends(HistoryLedger):
    @staticmethod
    def path(run_id):
        if not re.fullmatch(r'[0-9]+', run_id):
            raise ValueError('Invalid run ID')
        return f'/contents/wisdom-pills-sends/{run_id}.json'

    def read(self, run_id):
        response = self._request('GET', self.path(run_id), allowed=(200, 404), params={'ref': self.branch})
        if response.status_code == 404:
            return None, None
        data = response.json()
        return json.loads(base64.b64decode(data['content'])), data['sha']

    def create(self, row):
        payload = {'branch': self.branch, 'message': 'Reserve Wisdom Pills send ' + row['run_id'],
                   'content': base64.b64encode(json.dumps(row).encode()).decode()}
        response = self._request('PUT', self.path(row['run_id']), allowed=(201, 409, 422), json=payload)
        if response.status_code != 201:
            raise RuntimeError('This run already has a send attempt')

    def confirm(self, row):
        previous, sha = self.read(row['run_id'])
        if not sha or any(previous.get(key) != row[key] for key in ('run_id', 'video_sha256', 'cover_sha256', 'caption_sha256')):
            raise RuntimeError('Wisdom Pills send intent changed')
        self._request('PUT', self.path(row['run_id']), allowed=(200,), json={
            'branch': self.branch, 'message': 'Confirm Wisdom Pills send ' + row['run_id'],
            'sha': sha, 'content': base64.b64encode(json.dumps(row).encode()).decode()})


def validate(folder):
    with ZipFile(folder / 'upload.zip') as archive:
        if len(archive.namelist()) != len(FILES) or set(archive.namelist()) != FILES or any(item.file_size > (100_000_000 if item.filename.endswith('.mp4') else 5_000_000)
                                                     for item in archive.infolist()):
            raise ValueError('Unexpected or oversized Wisdom Pills export')
        for name in FILES:
            (folder / name).write_bytes(archive.read(name))
    video, cover = folder / 'final_reel.mp4', folder / 'cover.png'
    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video)], timeout=20))
    streams = probe['streams']
    if not any(s.get('codec_type') == 'video' and s.get('width') == 1080 and s.get('height') == 1920 for s in streams):
        raise ValueError('Expected a 1080x1920 video')
    if not any(s.get('codec_type') == 'audio' for s in streams) or not 5 <= float(probe['format']['duration']) <= 180:
        raise ValueError('Missing audio or invalid Reel duration')
    with Image.open(cover) as img:
        if img.size != (1080, 1920):
            raise ValueError('Invalid cover dimensions')
        img.verify()
    research = json.loads((folder / '01_research.json').read_text())
    script = json.loads((folder / '02_script.json').read_text())
    if not research.get('sources') or not script.get('citation_audit', {}).get('valid_ids_used'):
        raise ValueError('Wisdom Pills needs cited research')
    caption = (folder / 'caption.txt').read_text().strip()
    if not 20 <= len(caption) <= 2140 or 'Sources:' not in caption:
        raise ValueError('Missing or oversized sourced caption')
    return video, cover, caption


def register(app, lock):
    blueprint = Blueprint('wisdom_pills', __name__)

    @blueprint.post(ROUTE + '/<run_id>/send')
    def send(run_id):
        token = request.headers.get('Authorization', '').removeprefix('Bearer ')
        if not re.fullmatch(r'[0-9]+', run_id) or not authorized_action(token, run_id, os.getenv('RENDER_GIT_COMMIT'), audience=AUDIENCE,
                                 workflow=WORKFLOW, environment=ENVIRONMENT, actor_id=ACTOR_ID):
            return jsonify({'error': 'unauthorized'}), 403
        if not lock.acquire(blocking=False):
            return jsonify({'error': 'publisher_busy'}), 409
        try:
            store = Sends()
            prior, _ = store.read(run_id)
            if prior:
                if prior.get('state') == 'published' and prior.get('instagram_reel_media_id'):
                    if not prior.get('instagram_reel_permalink'):
                        prior['instagram_reel_permalink'] = instagram_graph.reel_permalink(prior['instagram_reel_media_id'])
                        store.confirm(prior)
                    return jsonify(prior)
                # Read the actual account before declaring an uncertain transport a failure.
                if prior.get('state') == 'publishing' and prior.get('marker') and prior.get('caption_sha256'):
                    media_id = find_published(prior['marker'], caption_digest=prior['caption_sha256'])
                    if media_id:
                        prior.update(state='published', instagram_reel_media_id=media_id,
                                     instagram_reel_permalink=instagram_graph.reel_permalink(media_id))
                        store.confirm(prior)
                        return jsonify(prior)
                return jsonify({'error': 'send_outcome_unknown_never_retry'}), 409
            if request.mimetype != 'application/zip' or not request.content_length or request.content_length > 105_000_000:
                return jsonify({'error': 'invalid_upload'}), 413
            folder = ROOT / run_id
            folder.mkdir(parents=True, exist_ok=True)
            upload = folder / 'upload.zip'
            with upload.open('xb') as output:
                size = 0
                while block := request.stream.read(262144):
                    size += len(block)
                    if size > 105_000_000:
                        raise ValueError('Upload exceeded maximum size')
                    output.write(block)
            video, cover, caption = validate(folder)
            marker = f'[Wisdom Pills: {run_id}]'
            caption = caption + '\n\n' + marker
            row = {'run_id': run_id, 'state': 'publishing', 'video_sha256': _sha(video),
                   'cover_sha256': _sha(cover), 'caption_sha256': hashlib.sha256(caption.encode()).hexdigest(),
                   'marker': marker}
            store.create(row)  # A lost acknowledgement is an uncertain send. Never retry it.
            ig = instagram_graph
            api = os.getenv('IG_GRAPH_API_VERSION', 'v23.0')
            user = os.environ['IG_GRAPH_USER_ID']
            secret = os.environ['IG_GRAPH_ACCESS_TOKEN']
            base = f'https://graph.facebook.com/{api}/{user}'
            container = ig._create_media_container(base + '/media', secret, {
                'media_type': 'REELS', 'video_url': ig._public_media_url(str(video), str(folder)),
                'cover_url': ig._public_media_url(ig._ensure_jpeg(str(cover)), str(folder)),
                'caption': caption, 'share_to_feed': 'true'})
            result = ig._json_or_error(ig._publish_request(base + '/media_publish',
                data={'creation_id': container, 'access_token': secret}, timeout=(5, 30), allow_outside_window=True))
            media_id = str(result['id'])
            row.update(state='published', instagram_reel_media_id=media_id)
            store.confirm(row)
            row['instagram_reel_permalink'] = ig.reel_permalink(media_id)
            store.confirm(row)
            return jsonify(row)
        except Exception as exc:
            app.logger.error('WISDOM_PILLS stage=send error_type=%s', type(exc).__name__)
            return jsonify({'error': 'send_outcome_unknown_never_retry'}), 503
        finally:
            lock.release()

    app.register_blueprint(blueprint)
