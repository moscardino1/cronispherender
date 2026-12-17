"""Publication of independently checked Tech, Drawn artifacts."""
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path

from tools.publishing_window import TZ
from tools.tech_drawn_state import TechDrawnLedger, TechDrawnState
from tools.tech_history_state import find_published


def finalize_editorial_state(token, record):
    """Idempotently complete topic and launch state after a durable Reel receipt."""
    state=TechDrawnState(token)
    state.mark_used(record['episode_id'],record['date'])
    path='/contents/tech-drawn-launch/approved.json'
    launch,sha=state.read_path(path)
    if launch and launch.get('approved') is True and not launch.get('first_publish_confirmed'):
        if launch.get('video_sha256')!=record.get('video_sha256'):
            raise ValueError('Published Reel does not match the approved first preview')
        state.write_path(path,{**launch,'first_publish_confirmed':True,'first_date':record['date'],
                               'first_media_id':record['instagram_reel_media_id']},sha)


def run_tech_drawn(day, *, publish=False, state_token='', prepared_dir=None, recovery=False):
    from tools.tech_drawn_artifact import require_queued_export, validate_artifact
    from tools.tech_history import publication_day_guard
    from tools.reel_formats import marker_for
    from tools.delivery_queue import request as queued_request, defer, acknowledge
    stamp=date.fromisoformat(day).isoformat(); folder=Path(prepared_dir) if prepared_dir else None
    if publish and not folder:
        # An uncertain previous publication is reconciled before requesting a render.
        previous,sha=TechDrawnLedger(state_token).read(stamp)
        if not previous: raise ValueError('No prior publication intent to reconcile')
        if previous['state']=='publishing':
            media=find_published(previous['marker'])
            if not media: raise RuntimeError('Previous Instagram publication is uncertain; automatic retry blocked')
            previous={**previous,'state':'published','instagram_reel_media_id':media}
            TechDrawnLedger(state_token).write(previous,sha)
        if previous.get('state')=='published': finalize_editorial_state(state_token,previous)
        return {'ok':True,'skipped':True,'skip_reason':'already_published',**previous}
    if not folder: raise ValueError('A validated prepared artifact is required')
    artifact=validate_artifact(folder,stamp); script=artifact['script']; episode=script['episode']
    if not publish: return {'ok':True,'date':stamp,'published':False,'quality':artifact['quality']}
    launch,_=TechDrawnState(state_token).read_path('/contents/tech-drawn-launch/approved.json')
    if not launch or launch.get('approved') is not True:
        raise ValueError('First Tech, Drawn preview has not been approved')
    if (not launch.get('first_publish_confirmed') and
            (launch.get('fixture_sha256')!=artifact['quality']['run_report']['fixture_sha256']
             or launch.get('video_sha256')!=artifact['quality']['sha256'])):
        raise ValueError('First publication must match the approved preview exactly')
    queue_key=script.get('delivery_queue_id','')
    queued=queued_request(state_token,queue_key) if queue_key else None
    if queued and (queued['date']!=stamp or queued['script'].get('episode')!=episode):
        raise ValueError('Queued Tech, Drawn episode identity mismatch')
    if queued:
        require_queued_export(artifact,queued)
    publication_day_guard(date.fromisoformat(stamp),datetime.now(TZ).date(),recovery,queued=queued is not None)
    ledger=TechDrawnLedger(state_token); previous,sha=ledger.read(stamp)
    if previous and previous['state']=='publishing':
        media=find_published(previous['marker'])
        if not media: raise RuntimeError('Previous Instagram publication is uncertain; automatic retry blocked')
        previous={**previous,'state':'published','instagram_reel_media_id':media}; ledger.write(previous,sha)
        finalize_editorial_state(state_token,previous)
        return {'ok':True,'skipped':True,'skip_reason':'already_published',**previous}
    if previous and previous['state']=='published':
        finalize_editorial_state(state_token,previous)
        return {'ok':True,'skipped':True,'skip_reason':'already_published',**previous}
    if not os.getenv('IG_GRAPH_ACCESS_TOKEN') or not os.getenv('IG_GRAPH_USER_ID'):
        raise RuntimeError('Instagram credentials are missing')
    deferred=defer(folder,'tech_drawn',stamp,state_token,reserve=True)
    if deferred: return deferred
    publication_day_guard(date.fromisoformat(stamp),datetime.now(TZ).date(),recovery,queued=queued is not None)
    state=TechDrawnState(state_token); state.reserve_topic(episode['episode_id'],stamp)
    intent={'date':stamp,'episode_id':episode['episode_id'],'state':'publishing','marker':marker_for(stamp,'tech_drawn'),
            'created_at':datetime.now(TZ).isoformat(),'video_sha256':artifact['quality']['sha256']}
    sha=ledger.write(intent,sha if previous and previous['state']=='deferred' else None)
    from tools.instagram_graph import publish_reel, publish_video_story
    from tools.publishing_window import WindowClosedBeforePublish
    try:
        posted=publish_reel(artifact['video'],artifact['caption'],str(folder),cover_path=artifact['cover'],qa='drawn')
    except WindowClosedBeforePublish:
        deferred=defer(folder,'tech_drawn',stamp,state_token)
        ledger.write({**intent,'state':'deferred','queue_id':deferred['queue_id']},sha)
        return deferred
    media=posted.get('instagram_reel_media_id')
    if not media: raise RuntimeError('Instagram returned no media ID; durable intent retained')
    record={**intent,**posted,'state':'published','published_at':datetime.now(TZ).isoformat()}
    sha=ledger.write(record,sha)
    from tools.reel_pacing import confirm
    confirm(state_token,f'{stamp}-tech_drawn',media); acknowledge(state_token,queue_key,media)
    finalize_editorial_state(state_token,record)
    result={'ok':True,'date':stamp,'published':True,**posted}
    try:
        story_intent={**record,'story_state':'publishing'}; sha=ledger.write(story_intent,sha)
        story=publish_video_story(artifact['video'],str(folder))
        if not story.get('instagram_video_story_media_id'): raise RuntimeError('Instagram returned no Story media ID')
        ledger.write({**story_intent,**story,'story_state':'published'},sha)
        result.update(story,story_state='published')
    except Exception as exc:
        try:
            latest,latest_sha=ledger.read(stamp)
            if latest and latest.get('state')=='published' and latest.get('story_state')=='publishing':
                ledger.write({**latest,'story_state':'unconfirmed'},latest_sha)
        except (RuntimeError,ValueError,OSError):
            pass  # The durable publishing intent still prevents a blind Story retry.
        result.update(story_state='unconfirmed',warning='Reel published; Story outcome is unconfirmed.',story_error=str(exc))
    return result
