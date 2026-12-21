"""Run one governed archive proof and validate it through the actual app on loopback."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from threading import Thread

import requests
from werkzeug.serving import make_server

from tools import origins_archive_preview as archive
from tools import origins_archive_receiver as receiver

REPO = 'moscardino1/cronispherender'
WORKFLOW = '.github/workflows/daily-tech-history.yml'

QUOTA_URL = 'https://openrouter.ai/api/v1/key'
MIN_REPORTED_DAILY_REMAINING = 4


def quota_preflight():
    """One metadata GET with the exact Actions key. No inference or raw logs."""
    key = os.getenv('OPENROUTER_API_KEY','').strip()
    if not key:
        print('quota_preflight_unavailable',flush=True)
        raise SystemExit('No-post Landsat stopped before inference')
    counters = None
    try:
        deadline=time.monotonic()+12
        with requests.Session() as session:
            session.trust_env=False
            with session.get(QUOTA_URL,headers={'Authorization':f'Bearer {key}','Accept':'application/json'},
                             allow_redirects=False,timeout=(4,6),stream=True) as response:
                if response.status_code==200 and response.url==QUOTA_URL:
                    body=bytearray()
                    for part in response.iter_content(chunk_size=4096):
                        if len(body)+len(part)>65536 or time.monotonic()>=deadline:
                            break
                        body.extend(part)
                    else:
                        fields=json.loads(body)['data']['free_model_daily_requests']
                        values={name:fields[name] for name in ('used','limit','remaining')}
                        if (all(type(value) is int and 0<=value<=100_000_000 for value in values.values())
                                and values['limit']>=1
                                and values['remaining']==max(0,values['limit']-values['used'])):
                            counters=values
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        pass  # Never print the exception: it may contain response/request material.
    if counters is None:
        print('quota_preflight_unavailable',flush=True)
        raise SystemExit('No-post Landsat stopped before inference')
    proceed=counters['remaining']>=MIN_REPORTED_DAILY_REMAINING
    print(json.dumps({'event':'quota_preflight_proceed' if proceed else 'quota_preflight_stop',**counters},
                     sort_keys=True),flush=True)
    if not proceed:
        raise SystemExit('No-post Landsat stopped before inference: insufficient reported daily headroom')
    return counters


def run_identity(day, first_origins):
    branch=receiver.PREVIEW_BRANCH
    if (os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('GITHUB_REPOSITORY')!=REPO
            or os.getenv('GITHUB_EVENT_NAME')!='workflow_dispatch' or os.getenv('GITHUB_REF_TYPE')!='branch'
            or os.getenv('GITHUB_REF_NAME')!=branch or os.getenv('GITHUB_RUN_ATTEMPT')!='1'
            or os.getenv('GITHUB_WORKFLOW_REF')!=f'{REPO}/{WORKFLOW}@refs/heads/{branch}'):
        raise ValueError('Landsat receipt proof only runs on its isolated manually dispatched branch')
    try:
        payload=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        inputs=payload['inputs']
    except (KeyError, ValueError, OSError) as exc:
        raise ValueError('Landsat receipt proof lacks a dispatch envelope') from exc
    if inputs!={'publish':'false','date':day} or day!=first_origins:
        raise ValueError('Landsat receipt proof requires explicit no-post and the exact single-day shadow assignment')
    sha=os.environ.get('GITHUB_SHA','')
    checkout=subprocess.check_output(['git','rev-parse','HEAD'],text=True,timeout=10).strip()
    if checkout!=sha:
        raise ValueError('Checked out revision differs from the approved proof branch workflow')
    now=datetime.now(timezone.utc)
    raw=json.dumps({'assignment':'origins-archive-landsat-1','day':day,
                    'first_origins':first_origins,'head_sha':sha,'run_id':os.environ.get('GITHUB_RUN_ID',''),
                    'expires_at':(now+timedelta(minutes=30)).isoformat()})
    return raw, receiver.Approval.parse(raw,now=now)


def roundtrip(folder, raw, approval):
    from app import app
    from requests_toolbelt.multipart.encoder import MultipartEncoder
    _, data, _ = receiver.assignment_plan(approval)
    fields=receiver.transport_fields(data)
    total=0
    for path, maximum in fields.values():
        file=folder/path
        bound=file.stat().st_size
        if file.is_symlink() or not file.is_file() or not 0 < bound <= maximum:
            raise ValueError('Prepared receiver part is too large, empty or not a regular file')
        total+=bound
    if total+65536 > receiver.MAX_REQUEST_BYTES:
        raise ValueError('Prepared receiver proof exceeds the bounded transport')
    key=secrets.token_urlsafe(48)
    with make_server('127.0.0.1',0,app) as server:
        os.environ[receiver.APPROVAL_ENV]=raw
        os.environ[receiver.KEY_ENV]=key
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with requests.Session() as session, ExitStack() as stack:
                session.trust_env=False
                parts={field:(Path(path).name,stack.enter_context((folder/path).open('rb')))
                       for field,(path,_) in fields.items()}
                multipart=MultipartEncoder(fields=parts)
                if multipart.len > receiver.MAX_REQUEST_BYTES:
                    raise ValueError('Multipart no-post receipt request exceeds its exact bound')
                r=session.post(f'http://127.0.0.1:{server.server_port}{receiver.PATH}',
                   params={'publish':'false','date':approval.day.isoformat(),'run_id':approval.run_id,
                           'head_sha':approval.head_sha},headers={'X-Origins-Local-Receiver-Key':key,
                                                               'Content-Type':multipart.content_type},
                   data=multipart,allow_redirects=False,timeout=(5,240))
            if r.status_code!=200:
                raise ValueError(f'Loopback no-post receiver did not validate the artifact (HTTP {r.status_code})')
            receipt=r.json()['receipt']
            if (receipt['format']!=receiver.FORMAT or receipt.get('head_sha')!=approval.head_sha
                    or receipt.get('run_id')!=approval.run_id or receipt.get('date')!=approval.day.isoformat()
                    or receipt.get('validated') is not True or receipt.get('published') is not False
                    or receipt.get('publish_authorized') is not False or receipt.get('ledger_changed') is not False
                    or receipt.get('preview_only') is not True):
                raise ValueError('No-post receiver outcome does not match its approval')
            from tools import brand
            expected={name:brand.sha(folder/path) for name,(path,_) in fields.items()}
            if (receipt.get('bindings')!=expected or receipt.get('derived_follow_photo_sha256')
                    != brand.sha(folder/'archive/follow-photo.png')):
                raise ValueError('Receiver did not validate the runner artifact bytes')
            return receipt
        finally:
            server.shutdown()
            thread.join(timeout=5)
            os.environ.pop(receiver.APPROVAL_ENV,None)
            os.environ.pop(receiver.KEY_ENV,None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--date',required=True)
    p.add_argument('--first-origins',required=True)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args()
    raw,approval=run_identity(args.date,args.first_origins)
    quota_preflight()
    # The isolated archive renderer strips GitHub, Instagram and publish env
    # before any real work; only the verified numeric receipt identity travels.
    output=args.output.resolve()
    archive.run('landsat-1',output,allow_network=True,receipt_run_id=approval.run_id)
    receipt=roundtrip(output,raw,approval)
    (output/'origins_receiver_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:receipt[k] for k in ('assignment','slot','run_id','date','validated','published',
                                             'ledger_changed','publish_authorized','receipt_sha256')},sort_keys=True))


if __name__=='__main__':
    main()
