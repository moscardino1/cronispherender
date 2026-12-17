"""Author, render and deliver a weekly Tech, Drawn episode on an Actions runner."""
from contextlib import ExitStack
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

import requests
from tools.publishing_window import TZ, slot_time
from tools.tech_drawn_state import TechDrawnLedger, TechDrawnState


def wait_for_deployment(base,headers):
    from tools.tech_drawn_artifact import ARTIFACT_VERSION,capabilities_digest
    expected=capabilities_digest()
    for _ in range(20):
        try:
            response=requests.get(base+'/api/tech-drawn-capabilities',headers=headers,timeout=(10,30))
            if response.status_code==200 and response.json().get('artifact_upload')==ARTIFACT_VERSION and response.json().get('fixture_digest')==expected:
                return
        except (requests.RequestException,ValueError): pass
        print('Waiting for matching Tech, Drawn publisher deployment...',flush=True);time.sleep(20)
    raise RuntimeError('Matching Tech, Drawn publisher unavailable; no publication attempted')


def wait_for_publication(base,headers,job_id,ledger,day):
    for _ in range(30):
        time.sleep(15)
        try: response=requests.get(base+'/api/tech-drawn-status',headers=headers,timeout=(10,30))
        except requests.RequestException: continue
        if response.status_code!=200: continue
        status=response.json()
        if status.get('job_id')!=job_id:
            record,_=ledger.read(day)
            if record and record.get('state')=='published' and record.get('instagram_reel_media_id'): return record
            raise RuntimeError('Publisher restarted; durable intent will be checked before retry')
        if status.get('state')=='failed': raise RuntimeError(status.get('error') or 'Publication failed')
        if status.get('state')=='completed':
            result=status.get('result') or {}
            if not result.get('ok'): raise RuntimeError('Publisher completed without successful result')
            return result
    raise RuntimeError('Publisher timed out; durable state prevents a blind repeat')


def chosen_topic():
    preferred=os.getenv('TECH_DRAWN_TOPIC_ID','').strip() or None
    if (preferred and os.getenv('PUBLISH_DRAWN','false').lower()=='true'
            and os.getenv('REUSE_DRAWN_ARTIFACT','false').lower()!='true'):
        raise ValueError('A chosen topic must publish from a reviewed preview artifact')
    return preferred


def prepare_episode(day,folder,state,*,queued_concept=None):
    from tools.tech_drawn_authoring import load_catalog,select_topic,fetch_source,build_episode,NeedsAsset
    from tools.tech_drawn_render import validate
    preferred=chosen_topic()
    if queued_concept is not None:
        return validate(queued_concept)
    if preferred and os.getenv('REUSE_DRAWN_ARTIFACT','false').lower()=='true':
        path=folder/'episode.json'
        if not path.is_file():
            raise ValueError('A chosen topic requires its exact reviewed preview fixture')
        episode=validate(json.loads(path.read_text()))
        if episode['episode_id']!=preferred:
            raise ValueError('Reviewed preview does not match the chosen topic')
        return episode
    if not preferred:
        existing,_=state.read_path(state.episode_path(day))
        if existing is not None:
            if existing.get('schema_version')==3:
                raise ValueError('Concept episodes require an explicit choice or an approved queue record')
            validate(existing); return existing
    catalog=load_catalog(); unavailable=[]
    for entry in catalog['topics']:
        saved,_=state.read_path(state.topic_path(entry['id']))
        if saved and saved.get('status') in {'used','reserved','needs_asset'}: unavailable.append(entry['id'])
    topic=select_topic(catalog,unavailable,preferred=preferred)
    sources=[fetch_source(url) for url in topic['sources']]
    try:
        builder=build_episode
        if topic.get('kind')=='concept':
            from tools.tech_drawn_concept import build_concept_episode
            builder=build_concept_episode
        episode=builder(topic,sources,authored_at=datetime.now(TZ).isoformat())
        validate(episode)
    except NeedsAsset as exc:
        state.mark_needs_asset(topic['id'],str(exc));raise
    # A manual preview is retained by run ID, never as the weekly episode.
    return episode if preferred else state.retain_episode(day,episode)


def restore_weekly(day, folder, source_run, *, publish_intent):
    from tools.reel_checkpoint import restore,restore_run
    with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
        stage=Path(temporary)
        if source_run: restore_run('tech_drawn',day,stage,source_run,publish_intent=publish_intent)
        else: restore('tech_drawn',day,stage,publish_intent=publish_intent)
        path=stage/'episode.json'
        if path.is_file() and json.loads(path.read_text()).get('schema_version')==3:
            return
        shutil.copytree(stage,folder,dirs_exist_ok=True)


def main():
    from tools.tech_drawn_artifact import FILES,require_queued_export,validate_artifact
    from tools.reel_checkpoint import restore_run
    from tools.delivery_queue import request as queued_request,defer
    from tools.tech_history import publication_day_guard
    from tools.tech_drawn_render import render
    preferred=chosen_topic()
    now=datetime.now(TZ); event=os.getenv('GITHUB_EVENT_NAME','')
    if event=='schedule':
        if now.weekday()!=5: return {'skipped':True,'reason':'not_this_weekday'}
        if now.time()<slot_time('tech_drawn'): return {'skipped':True,'reason':'before_slot'}
    base=os.environ['CRONISPHERE_PUBLIC_URL'].rstrip('/'); secret=os.environ['SCHEDULED_POST_SECRET']; token=os.environ['GITHUB_TOKEN']
    if not base.startswith('https://') or not secret or not token: raise RuntimeError('Publisher URL or credentials missing')
    headers={'X-Scheduled-Post-Secret':secret}; publish=os.getenv('PUBLISH_DRAWN','false').lower()=='true'
    recovery=os.getenv('RECOVER_DRAWN','false').lower()=='true'; reuse=os.getenv('REUSE_DRAWN_ARTIFACT','false').lower()=='true'
    queued=queued_request(token); day=date.fromisoformat(queued['date'] if queued else os.getenv('EDITORIAL_DATE') or now.date().isoformat())
    if queued: recovery=day!=now.date()
    if publish: publication_day_guard(day,now.date(),recovery,queued=bool(queued))
    stamp=day.isoformat(); state=TechDrawnState(token)
    if publish:
        launch,_=state.read_path('/contents/tech-drawn-launch/approved.json')
        if not launch or launch.get('approved') is not True:
            if (event!='workflow_dispatch' or not reuse or not os.getenv('REUSE_DRAWN_RUN_ID')
                    or os.getenv('APPROVE_FIRST_DRAWN','false').lower()!='true'):
                return {'skipped':True,'reason':'first_preview_approval_required'}
    ledger=TechDrawnLedger(token) if publish else None
    previous,_=ledger.read(stamp) if ledger else (None,None)
    if previous and previous['state']=='published':
        from tools.tech_drawn import finalize_editorial_state
        finalize_editorial_state(token,previous)
        return {'date':stamp,'skipped':True,'reason':'already_published',**previous}
    if previous and previous['state']=='publishing':
        wait_for_deployment(base,headers)
        response=requests.post(base+'/api/tech-drawn',headers={**headers,'X-Content-History-Token':token},json={'date':stamp},timeout=(10,45))
        if response.status_code!=202: raise RuntimeError(f'Reconciliation HTTP {response.status_code}')
        return wait_for_publication(base,headers,response.json()['job_id'],ledger,stamp)
    folder=Path('output/tech_drawn')/stamp;folder.mkdir(parents=True,exist_ok=True)
    source_run=os.getenv('RESTORE_REEL_RUN') or (queued.get('source_run_id') if queued else None)
    queued_episode=queued['script'].get('episode') if queued else None
    from tools.white_story import FORMAT
    queued_concept=queued_episode if queued_episode and queued_episode.get('schema_version')==3 else None
    queued_white=queued is not None and queued['script'].get('presentation')==FORMAT
    if queued_concept is not None or queued_white:
        source_run=queued.get('source_run_id')
        if not source_run:
            raise ValueError('Exact reviewed export unavailable for queue delivery')
        producer_requires_publish=publish
        if queued_white:
            prior_preview,_=state.read_path(state.preview_path(source_run))
            if (prior_preview and prior_preview.get('date')==stamp and queued.get('video_sha256')
                    and prior_preview.get('video_sha256')==queued['video_sha256']):
                producer_requires_publish=False
        if not reuse and not restore_run('tech_drawn',stamp,folder,source_run,publish_intent=producer_requires_publish):
            raise ValueError('Exact reviewed export unavailable for queue delivery')
    elif not reuse and not preferred:
        restore_weekly(stamp,folder,source_run,publish_intent=publish)
    exact_episode=queued_episode if queued_white else queued_concept
    episode=prepare_episode(stamp,folder,state,queued_concept=exact_episode) if exact_episode else prepare_episode(stamp,folder,state)
    episode_path=folder/'episode.json'
    if episode_path.exists() and json.loads(episode_path.read_text())!=episode:
        raise ValueError('Retained fixture differs from episode checkpoint')
    episode_path.write_text(json.dumps(episode,indent=2,ensure_ascii=False)+'\n')
    if not reuse and exact_episode is None:
        white=queued is None and os.getenv('SCHEDULED_WHITE_STORY')=='1'
        render(episode_path,folder,reuse_audio=all((folder/p).exists() for p in ('narration.mp3','words.json','audio_manifest.json')),
               overwrite=True,**({'white':True} if white else {}))
    artifact=validate_artifact(folder,stamp)
    if queued:
        require_queued_export(artifact,queued)
    if (preferred or queued_concept) and artifact['script']['episode']!=episode:
        raise ValueError('Reviewed export does not match the selected episode')
    if publish and episode.get('schema_version')==3 and queued_concept is None and not preferred:
        raise ValueError('A concept reel must publish from a reviewed preview of its chosen topic')
    if publish and (preferred or queued_concept or not launch or launch.get('approved') is not True):
        run_id=source_run if queued_concept else os.getenv('REUSE_DRAWN_RUN_ID','')
        preview,_=state.read_path(state.preview_path(run_id))
        quality=json.loads((folder/'video_quality.json').read_text())
        if (not preview or preview.get('date')!=stamp or preview.get('video_sha256')!=quality.get('sha256')
                or preview.get('fixture_sha256')!=quality['run_report']['fixture_sha256']):
            raise ValueError('Approved preview does not match the independently validated artifact')
    if publish and (not launch or launch.get('approved') is not True):
        state.write_path('/contents/tech-drawn-launch/approved.json',{'approved':True,'first_publish_confirmed':False,
            'preview_run_id':run_id,'date':stamp,'fixture_sha256':preview['fixture_sha256'],
            'video_sha256':preview['video_sha256'],'approved_at':datetime.now(TZ).isoformat()})
    if queued:
        path=folder/'script.json'; saved=json.loads(path.read_text()); saved['delivery_queue_id']=queued['id']
        path.write_text(json.dumps(saved,indent=2,ensure_ascii=False)+'\n')
        quality_path=folder/'video_quality.json';quality=json.loads(quality_path.read_text())
        quality['script_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        quality_path.write_text(json.dumps(quality,indent=2)+'\n')
        validate_artifact(folder,stamp)
    if publish:
        deferred=defer(folder,'tech_drawn',stamp,token)
        if deferred: return deferred
    wait_for_deployment(base,headers)
    for _ in range(6):
        with ExitStack() as stack:
            files={field:(name,stack.enter_context((folder/name).open('rb'))) for field,(name,_) in FILES.items()}
            response=requests.post(base+'/api/tech-drawn-artifact',headers={**headers,'X-Content-History-Token':token},
                params={'date':stamp,'publish':str(publish).lower(),'recovery':str(recovery).lower()},files=files,timeout=(10,180 if artifact['script'].get('presentation')==FORMAT else 120))
        if response.status_code!=409: break
        print('Publisher busy; retaining the reviewed artifact and waiting.',flush=True);time.sleep(30)
    if response.status_code==200 and not publish and response.json().get('ok'):
        run_id=os.getenv('GITHUB_RUN_ID','')
        if run_id:
            quality=json.loads((folder/'video_quality.json').read_text())
            state.write_path(state.preview_path(run_id),{'date':stamp,'video_sha256':quality['sha256'],
                'fixture_sha256':quality['run_report']['fixture_sha256'],'validated_at':datetime.now(TZ).isoformat()})
        return {'date':stamp,'skipped':True,'reason':'preview_validated'}
    if response.status_code!=202: raise RuntimeError(f'Artifact upload HTTP {response.status_code}: {response.text[:600]}')
    result=wait_for_publication(base,headers,response.json()['job_id'],ledger,stamp)
    (folder/'publication.json').write_text(json.dumps(result,indent=2))
    if publish and (result.get('published') or result.get('state')=='published') and result.get('instagram_reel_media_id'):
        prior,sha=state.read_path('/contents/tech-drawn-launch/approved.json')
        if prior and prior.get('approved') is True and not prior.get('first_publish_confirmed'):
            state.write_path('/contents/tech-drawn-launch/approved.json',{**prior,'first_publish_confirmed':True,
                'first_date':stamp,'first_media_id':result['instagram_reel_media_id']},sha)
    return result


if __name__=='__main__':
    from tools.reel_run_result import report
    report(main,'tech_drawn')
