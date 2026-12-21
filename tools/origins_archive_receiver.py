"""Isolated Origins assignment and receiver receipt. It has no publishing path."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Lock

from flask import Blueprint, jsonify, request

from tools import origins_archive_preview as archive
from tools.tech_history_artifact import FILES
from tools.three_slot_shadow import day_slots

FORMAT = 'origins_archive_no_post_receipt_v1'
ASSIGNMENTS = Path(__file__).resolve().parents[1] / 'editorial' / 'origins_archive_assignments.json'
MAX_REQUEST_BYTES = 96_000_000
APPROVAL_ENV = 'ORIGINS_ARCHIVE_LOCAL_RECEIVER_APPROVAL'
KEY_ENV = 'ORIGINS_ARCHIVE_LOCAL_RECEIVER_KEY'
PATH = '/api/tech-history-archive-receipt'
PREVIEW_BRANCH = 'preview/origins-landsat-1'
SHA40 = re.compile(r'[a-f0-9]{40}')
RUN_ID = re.compile(r'[1-9]\d{5,16}')
RID = re.compile(r'[a-z0-9-]{6,80}')
router = Blueprint('origins_archive_no_post', __name__)
_LOCK = Lock()


class ReceiptRejected(ValueError):
    """This receiver did not issue a no-post receipt."""


@dataclass(frozen=True)
class Approval:
    assignment: str
    day: date
    first_origins: date
    head_sha: str
    run_id: str
    expires_at: datetime

    @classmethod
    def parse(cls, raw, *, now):
        if (not raw or len(raw) > 1200 or now.tzinfo is None):
            raise ReceiptRejected('No valid local receiver approval')
        try:
            value = json.loads(raw)
            if not isinstance(value, dict) or set(value) != {'assignment','day','first_origins','head_sha','run_id','expires_at'}:
                raise ValueError('unexpected approval fields')
            assignment, head_sha, run_id = (value[k] for k in ('assignment','head_sha','run_id'))
            if not RID.fullmatch(assignment) or not SHA40.fullmatch(head_sha) or not RUN_ID.fullmatch(run_id):
                raise ValueError('identity shape')
            day, anchor = (date.fromisoformat(value[field]) for field in ('day','first_origins'))
            if day.isoformat() != value['day'] or anchor.isoformat() != value['first_origins']:
                raise ValueError('noncanonical date')
            expires = datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'))
            if expires.utcoffset() != timedelta(0) or not now < expires <= now + timedelta(hours=2):
                raise ValueError('outside short authorization window')
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ReceiptRejected('No valid local receiver approval') from exc
        result = cls(assignment, day, anchor, head_sha, run_id, expires)
        assignment_plan(result)
        return result


def assignment_plan(approval: Approval):
    register = json.loads(ASSIGNMENTS.read_text(encoding='utf-8'))
    if register.get('version') != 'origins_archive_assignments_v1':
        raise ReceiptRejected('Invalid assignment registry')
    assignment = register['assignments'].get(approval.assignment)
    if (not assignment or assignment.get('pilot') != 'landsat-1' or assignment.get('slot') != 'midday'
            or assignment.get('lane') != 'origins' or assignment.get('approval') != 'no_post_receipt_only'):
        raise ReceiptRejected('No approved archive candidate for this receipt')
    slot = day_slots(approval.day, first_origins=approval.first_origins, saturday_drawn='off')[1]
    if slot.position != assignment['slot'] or slot.lane != assignment['lane']:
        raise ReceiptRejected('The candidate day is not an Origins slot')
    data = archive.load_plan(assignment['pilot'])
    if (data['asset']['rights'].get('publication_cleared') is not True or data.get('preview_only') is not True
            or data['episode'].get('series') != 'Tech Origins'):
        raise ReceiptRejected('Archive candidate is not eligible for this isolated proof')
    return assignment, data, slot


def transport_fields(data):
    return {**FILES, 'master': ('archive/master.m4v', data['asset']['bytes']),
            'photo': ('archive/first-photo.jpg', data['cover_photo']['bytes']),
            **{f'trim{i}': (f'archive/timed_{i}.mp4', 12_000_000) for i in range(3)}}


def _save(data, files, folder):
    expected = transport_fields(data)
    if (set(files.keys()) != set(expected) or any(len(files.getlist(k)) != 1 for k in expected)):
        raise ReceiptRejected('Unexpected or missing archive receiver parts')
    (folder / 'archive').mkdir(mode=0o700)
    for field, (filename, limit) in expected.items():
        count = 0
        # Path and limit come only from the fixed transport contract, never an upload filename.
        with (folder / filename).open('xb') as f:
            stream = files[field].stream
            while block := stream.read(262144):
                count += len(block)
                if count > limit:
                    raise ReceiptRejected('Archive receiver part exceeds its bound')
                f.write(block)
        if count == 0:
            raise ReceiptRejected('Archive receiver part was empty')


def _require_review_models(script, quality, *, tracked_original=None):
    from tools.groq_client import FREE_MODELS
    from tools.openrouter_client import model_identity
    from tools import landsat_fixed_headline
    editorial = quality['automated_review']['editorial']
    critic = editorial['verdict']['_review_model']
    headline = script['headline_claim']['model']
    # The tracked CI path supplies these IDs. This is a fail-closed wire check,
    # not cryptographic provider attestation or a way to bless files made elsewhere.
    def actual(name):
        return isinstance(name, str) and (name in {'groq/'+m for m in FREE_MODELS}
               or re.fullmatch(r'[A-Za-z0-9._-]+/[A-Za-z0-9._-]+:free', name) is not None)
    if not actual(critic) or model_identity(critic) == model_identity(editorial.get('writer_model')):
        raise ReceiptRejected('Actual independent critic and headline review are required')
    if tracked_original is not None and landsat_fixed_headline.tracked_episode(tracked_original):
        landsat_fixed_headline.require_fresh(script['headline_claim'], tracked_original)
        return {'critic':critic, 'headline_method':landsat_fixed_headline.FORMAT}
    if not actual(headline):
        raise ReceiptRejected('Actual independent critic and headline review are required')
    return {'critic':critic, 'headline':headline}


def _expected_match(folder, bound, script, quality, ffmpeg):
    """Recheck representative source and final encoded pixels, never file names alone."""
    from PIL import Image, ImageChops, ImageStat
    from tools.reel_credits import decoded_frame
    from tools.tech_video_review import sample_sheet
    video = folder/'tech-history.mp4'
    photos = quality['source_end_card']['scene_visuals']
    results = quality['automated_review']['final_scenes']
    for i, (timing, meta, final, beat) in enumerate(zip(script['scene_timing'], photos, results, bound.data['beats'], strict=True)):
        expected_scene = {**script['scenes'][i], **timing}
        bound.require_source(expected_scene, meta, i, verify_pixels=True)
        stamps = [frame['at_seconds'] for frame in final['frames']]
        _, measured = sample_sheet(video, stamps, folder/'receiver_frames'/f'final_{i}.jpg')
        if measured != final['frames']:
            raise ReceiptRejected('The encoded final frames differ from their reviewed samples')
        duration = timing['end'] - timing['start']
        x,y,w,h = beat['crop']
        for portion in (.29, .64):
            local = duration * portion
            trim = decoded_frame(folder/'archive'/f'timed_{i}.mp4', ffmpeg, local)
            if trim.size != (w,h):
                raise ReceiptRejected('Archive clip pixels do not fit the reviewed crop')
            a=trim.resize((96,72), Image.Resampling.BILINEAR)
            errors=[]
            # Independent FFmpeg decoders may round to adjacent input frames.
            for jitter in (-.042,0,.042):
                m=decoded_frame(bound.master,ffmpeg,beat['in']+local+jitter)
                reference=m.crop((x,y,x+w,y+h)).resize(a.size, Image.Resampling.BILINEAR)
                errors.append(sum(ImageStat.Stat(ImageChops.difference(a,reference)).mean)/3)
            if min(errors)>9:
                raise ReceiptRejected('Timed footage differs from the actual pinned archive')
            # The middle of the image stays clear of title and subtitle overlays.
            fw,fh=1080,round(h*1080/w)
            if fh>1440: fw,fh=round(w*1440/h),1440
            cx,cy=(1080-fw)//2,180+(1440-fh)//2
            body=decoded_frame(video,ffmpeg,timing['start']+local)
            inset=(.25,.30,.75,.61)
            source_box=tuple(round(v*n) for v,n in zip(inset,(w,h,w,h)))
            body_box=tuple(round(v*n)+d for v,n,d in zip(inset,(fw,fh,fw,fh),(cx,cy,cx,cy)))
            area=trim.crop(source_box).resize((80,60),Image.Resampling.BILINEAR)
            composite=body.crop(body_box).resize(area.size,Image.Resampling.BILINEAR)
            # A very early opening title can cross the middle; all scenes also
            # have a checked late frame. The title itself is checked by QA.
            if timing['start']+local < 3.05:
                continue
            if sum(ImageStat.Stat(ImageChops.difference(area,composite)).mean)/3 > 18:
                raise ReceiptRejected('The finished cut does not visibly match the reviewed timed source')


def evaluate(folder, approval, *, now):
    from tools import brand
    from tools.prepublish_qa import check_reel
    from tools.video_briefing import verify_media
    from tools.tech_video_editor import policy_digest
    _,data,slot = assignment_plan(approval)
    if not now < approval.expires_at:
        raise ReceiptRejected('Receiver approval expired')
    script=json.loads((folder/'script.json').read_text())
    quality=json.loads((folder/'video_quality.json').read_text())
    bound = archive.BoundArchive(folder.resolve(),folder/'archive/master.m4v',data)
    bound.require_bound(bound.episode,folder)
    archive._require_master(bound.photo,data['cover_photo'])
    cover=folder/'reel_cover.jpg'; video=folder/'tech-history.mp4'
    if (script.get('id') != bound.episode['id'] or script.get('date') != archive.PILOT_DAY
            or script.get('archive_preview') != bound.marker or quality.get('archive_preview') != bound.marker
            or quality.get('render_run_id') != approval.run_id
            or quality.get('sha256') != brand.sha(video) or quality.get('cover_sha256') != brand.sha(cover)
            or quality.get('caption_sha256') != brand.sha(folder/'caption.txt')
            or quality.get('source') != bound.episode['source']
            or any(k in script for k in ('delivery_queue_id','publish','publishing','source_run_id'))):
        raise ReceiptRejected('Artifact identity, review run or actual media differs from the no-post assignment')
    models=_require_review_models(script,quality,tracked_original=bound.episode)
    # Recreate the exact follow source from the received pinned still; do not
    # transport a second multi-megabyte source image that is already derivable.
    bound._cropped_photo().save(bound.follow_photo)
    from tools.post_contract import require_headline
    source=bound.episode['source']
    refs=require_headline(script.get('headline_claim'))['evidence']
    if not all(ref.get('url') == source['url'] and ref.get('publisher') == source['name'] for ref in refs):
        raise ReceiptRejected('The headline does not use the tracked mission source')
    ffmpeg,ffprobe=shutil.which('ffmpeg'),shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise ReceiptRejected('Receiver video tools missing')
    qa=check_reel(folder,archive_plan=bound)
    if qa.get('passed') is not True or qa.get('published') is not False or qa.get('preview_only') is not True:
        raise ReceiptRejected('Archive QA did not pass in no-post mode')
    verify_media(video,ffmpeg,ffprobe,end_card=quality['source_end_card'],private_archive=True)
    _expected_match(folder,bound,script,quality,ffmpeg)
    bindings={name:brand.sha(folder/rel) for name,(rel,_) in transport_fields(data).items()}
    body={'format':FORMAT,'assignment':approval.assignment,'slot':slot.key,'head_sha':approval.head_sha,
          'run_id':approval.run_id,'date':approval.day.isoformat(),'proof_label_date':archive.PILOT_DAY,
          'plan_sha256':bound.marker['plan_sha256'],'policy_sha256':policy_digest(),'bindings':bindings,
          'derived_follow_photo_sha256':brand.sha(bound.follow_photo),
          'review_models':models,'checked_at':now.isoformat(),'validated':True,
          'preview_only':True,'published':False,'ledger_changed':False,'publish_authorized':False}
    body['receipt_sha256']=sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return body


@router.post(PATH)
def no_post_receipt():
    # A staging-only loopback receiver. Not exposed via the regular Render secret,
    # cookie, query token or outside network, and never starts a worker.
    key=os.getenv(KEY_ENV,'')
    offered=request.headers.get('X-Origins-Local-Receiver-Key','')
    if (request.remote_addr not in {'127.0.0.1','::1'} or any(x in request.headers for x in ('X-Forwarded-For','Forwarded'))
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,120}', key)
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,120}',offered) or not compare_digest(offered, key)):
        return jsonify(ok=False),404
    try:
        now=datetime.now(timezone.utc)
        approval=Approval.parse(os.getenv(APPROVAL_ENV,''),now=now)
    except ReceiptRejected:
        return jsonify(ok=False),404
    if (set(request.args.keys()) != {'publish','date','run_id','head_sha'}
            or any(len(request.args.getlist(k))!=1 for k in request.args.keys())
            or request.args.get('publish')!='false' or request.args.get('date')!=approval.day.isoformat()
            or request.args.get('run_id')!=approval.run_id or request.args.get('head_sha')!=approval.head_sha):
        return jsonify(ok=False,error='Explicit bound no-post validation only'),400
    if request.content_length is None or not 0 < request.content_length <= MAX_REQUEST_BYTES:
        return jsonify(ok=False,error='Missing or excessive receiver upload size'),413
    if not _LOCK.acquire(blocking=False):
        return jsonify(ok=False,error='Local no-post receipt validation already running'),409
    try:
        _,data,_=assignment_plan(approval)
        with tempfile.TemporaryDirectory(prefix='origins-no-post-') as temp:
            folder=Path(temp)
            if request.form:
                raise ReceiptRejected('No form parameters are accepted')
            _save(data,request.files,folder)
            receipt=evaluate(folder,approval,now=now)
            if datetime.now(timezone.utc)>=approval.expires_at:
                raise ReceiptRejected('Receiver approval expired during validation')
        return jsonify(ok=True,receipt=receipt),200
    except (ValueError, RuntimeError, OSError, KeyError, IndexError, AttributeError, TypeError, subprocess.SubprocessError):
        # Response bodies and traceback may include arbitrary multipart data, path
        # names or prompt content. Keep the external rejection coarse and fail closed.
        return jsonify(ok=False,error='Archive assignment or no-post receipt validation failed'),400
    finally:
        _LOCK.release()
