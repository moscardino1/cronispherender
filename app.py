import os
import subprocess
import threading
import time
import json
import traceback
from pathlib import Path
from flask import Flask
from flask import jsonify
from flask import request
import requests
from flask import send_from_directory
from dotenv import load_dotenv
from tools.runtime_secrets import materialize_session_secrets
from tools.manual_cover_bridge import bridge as manual_cover_bridge
from tools.render_reel_preview import register as register_render_reel_preview
from tools import one_button_hot, signed_hot_receiver, wisdom_pills

load_dotenv()
if os.environ.get("SCHEDULED_POST_TIMEZONE", "Europe/Rome") == "Europe/Rome":
    os.environ["SCHEDULED_POST_TIMEZONE"] = "America/Toronto"

app = Flask(__name__)
app.register_blueprint(manual_cover_bridge)
register_render_reel_preview(app)

scheduled_post_lock = threading.Lock()
scheduled_post_status = {
    "state": "idle",
    "kind": None,
    "slot": None,
    "publish": True,
    "result": None,
    "error": None,
    "updated_at": None,
}
youtube_daily_lock = threading.Lock()
signed_hot_receiver.register(app, youtube_daily_lock)
one_button_hot.register(app, youtube_daily_lock)
one_button_hot.register(app, youtube_daily_lock, fresh_hot=True)
wisdom_pills.register(app, youtube_daily_lock)
youtube_daily_status = {
    "state": "idle",
    "result": None,
    "error": None,
    "updated_at": None,
}
tech_history_status = {"state": "idle", "result": None, "error": None, "updated_at": None}
tech_drawn_status = {"state": "idle", "result": None, "error": None, "updated_at": None}
evening_briefing_status = {"state": "idle", "result": None, "error": None, "updated_at": None}
youtube_instagram_lock = threading.Lock()
instagram_insights_lock = threading.Lock()
instagram_insights_status = {
    "state": "idle",
    "result": None,
    "error": None,
    "updated_at": None,
}
youtube_instagram_status = {
    "state": "idle",
    "result": None,
    "error": None,
    "updated_at": None,
}
STATUS_DIR = Path("output/job_status")


def _is_render() -> bool:
    return os.environ.get("RENDER") == "true"

@app.route('/')
def home():
    from tools.dashboard import build_dashboard_status, render_public_home

    html = render_public_home(build_dashboard_status(private=False))
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}

@app.route('/health')
def health():
    status = {"ok": True}
    if os.getenv("RENDER") == "true":
        status.update(commit=os.getenv("RENDER_GIT_COMMIT"), manual_reel="preview_only")
        if os.getenv("CRONISPHERE_FIRST_REEL_ENABLED") == "1":
            status["first_reel_pilot_enabled"] = True
    return jsonify(status)

@app.route('/dashboard')
def dashboard():
    from tools.dashboard import build_dashboard_status, dashboard_authorized, render_private_dashboard

    if not dashboard_authorized(request.args.get("token")):
        return jsonify({"ok": False}), 404

    refresh = request.args.get("refresh") == "1"
    html = render_private_dashboard(build_dashboard_status(private=True, refresh=refresh))
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}

@app.route('/control-center')
def control_center():
    from tools.dashboard import build_dashboard_status, dashboard_authorized, render_private_dashboard

    if not dashboard_authorized(request.args.get("token")):
        return jsonify({"ok": False}), 404

    refresh = request.args.get("refresh") == "1"
    html = render_private_dashboard(build_dashboard_status(private=True, refresh=refresh), title="Control center")
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}

@app.route('/api/status')
def api_status():
    from tools.dashboard import build_dashboard_status, dashboard_authorized

    if not dashboard_authorized(request.args.get("token")):
        return jsonify({"ok": False}), 404

    refresh = request.args.get("refresh") == "1"
    return jsonify(build_dashboard_status(private=True, refresh=refresh))

@app.route('/api/scheduled-post', methods=['POST'])
def scheduled_post():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404

    payload = request.get_json(silent=True, cache=False) or {}
    kind = request.args.get("kind") or payload.get("kind", "")
    slot = request.args.get("slot") or payload.get("slot", "")
    publish_raw = str(request.args.get("publish") or payload.get("publish") or "true").lower()
    publish = publish_raw not in {"0", "false", "no", "preview"}
    from tools.publishing_policy import carousels_enabled
    if publish and not carousels_enabled():
        return jsonify({"ok": True, "state": "paused", "published": False,
                        "reason": "carousel_publishing_paused"}), 200
    content_history_token = request.headers.get("X-Content-History-Token", "").strip()
    groq_api_key = request.headers.get("X-Groq-Api-Key", "").strip()
    valid_slots = {
        "catch_up",
        "market_open",
        "ai_lunch",
        "tech_signal",
        "power_close",
        "night_dossier",
        "daily_editorial",
        "schedule_announcement",
    }
    if slot:
        if slot not in valid_slots:
            return jsonify({"ok": False, "error": "invalid scheduled slot"}), 400
    elif kind not in {"finance", "ai"}:
        return jsonify({"ok": False, "error": "kind must be finance or ai"}), 400

    if not scheduled_post_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy", "status": scheduled_post_status}), 409

    thread = threading.Thread(
        target=_run_scheduled_post,
        args=(kind or None, slot or None, publish, content_history_token, groq_api_key),
        daemon=True,
    )
    thread.start()
    return jsonify({"ok": True, "state": "started", "kind": kind or None, "slot": slot or None, "publish": publish}), 202

@app.route('/api/scheduled-status')
def scheduled_status():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    status = _read_job_status("scheduled_post", scheduled_post_status)
    return jsonify({"ok": True, **status, "recent_logs": _recent_scheduled_logs()})

@app.route('/api/editorial-highlight', methods=['POST'])
def editorial_highlight():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404

    try:
        from tools.editorial_highlight import publish_editorial_highlight

        return jsonify(publish_editorial_highlight()), 200
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

@app.route('/api/format-lab', methods=['POST'])
def format_lab():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404

    try:
        from tools.prototype_formats import render_format_prototypes

        output_dir = render_format_prototypes()
        _append_log(f"FORMAT_LAB_DONE output_dir={output_dir}")
        return jsonify({"ok": True, "output_dir": str(output_dir), "publish_status": "lab_only_not_published"}), 200
    except Exception as exc:
        _append_log(f"FORMAT_LAB_FAIL error={exc}")
        return jsonify({"ok": False, "error": str(exc)}), 500

@app.route('/api/instagram-insights', methods=['POST'])
def instagram_insights():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    if not instagram_insights_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy", "status": instagram_insights_status}), 409
    _update_job_status(instagram_insights_status, "instagram_insights", {
        "state": "queued", "result": None, "error": None, "updated_at": time.time(),
    })
    content_history_token = request.headers.get("X-Content-History-Token", "").strip()
    threading.Thread(target=_run_instagram_insights, args=(content_history_token,), daemon=True).start()
    return jsonify({"ok": True, "state": "started"}), 202

@app.route('/api/instagram-caption-fix', methods=['POST'])
def instagram_caption_fix():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from tools.instagram_caption_fix import fix_caption

    result, status = fix_caption(request.get_json(silent=True), app.logger)
    return jsonify(result), status


@app.route('/api/instagram-insights-status')
def instagram_insights_status_route():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    return jsonify({"ok": True, **_read_job_status("instagram_insights", instagram_insights_status)})

def _manual_reels_only():
    from tools.manual_reel import enabled
    return os.getenv("CRONISPHERE_REEL_CUTOVER") == "1" or enabled()


@app.route('/api/youtube-daily', methods=['POST'])
def youtube_daily():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    payload = request.get_json(silent=True, cache=False) or {}
    date_value = request.args.get("date") or payload.get("date")
    force = request.args.get("force") in {"1", "true", "yes"} or bool(payload.get("force"))
    upload = _request_bool("upload", payload, default=True)
    publish_instagram = _request_bool("publish_instagram", payload, default=False)
    if _manual_reels_only() and publish_instagram:
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    if not youtube_daily_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy", "status": youtube_daily_status}), 409
    _update_job_status(
        youtube_daily_status,
        "youtube_daily",
        {
            "state": "queued",
            "date": date_value,
            "force": force,
            "upload": upload,
            "publish_instagram": publish_instagram,
            "result": None,
            "error": None,
            "updated_at": time.time(),
        },
    )
    thread = threading.Thread(
        target=_run_youtube_daily,
        args=(date_value, force, upload, publish_instagram),
        daemon=True,
    )
    thread.start()
    return jsonify(
        {
            "ok": True,
            "state": "started",
            "date": date_value,
            "force": force,
            "upload": upload,
            "publish_instagram": publish_instagram,
        }
    ), 202

@app.route('/api/youtube-status')
def youtube_status():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    return jsonify({"ok": True, **_read_job_status("youtube_daily", youtube_daily_status)})


@app.route('/api/tech-history', methods=['POST'])
def tech_history():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from datetime import datetime, date
    from zoneinfo import ZoneInfo
    from uuid import uuid4
    payload = request.get_json(silent=True) or {}
    date_value = request.args.get("date") or payload.get("date") or datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    publish = _request_bool("publish", payload, default=False)
    if publish and _manual_reels_only():
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    recovery = _request_bool("recovery", payload, default=False)
    try:
        day = date.fromisoformat(date_value)
        from tools.tech_history import load_catalog, select_episode
        select_episode(day, load_catalog(), token=request.headers.get("X-Content-History-Token", "").strip())
        if publish:
            from tools.tech_history import publication_day_guard
            publication_day_guard(day, datetime.now(ZoneInfo("America/New_York")).date(), recovery)
    except (ValueError, TypeError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    # Reuse the existing render lock: history and the evening news renderer must
    # not compete for the free Render instance's CPU/memory.
    if not youtube_daily_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy"}), 409
    job_id = uuid4().hex
    _update_job_status(tech_history_status, "tech_history", {
        "state": "queued", "job_id": job_id, "date": date_value, "publish": publish,
        "result": None, "error": None, "updated_at": time.time(),
    })
    token = request.headers.get("X-Content-History-Token", "").strip()
    threading.Thread(target=_run_tech_history, args=(date_value, publish, token, None, recovery), daemon=True).start()
    return jsonify({"ok": True, "state": "started", "job_id": job_id, "date": date_value}), 202


@app.route('/api/tech-history-status')
def tech_history_status_route():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    return jsonify({"ok": True, **_read_job_status("tech_history", tech_history_status)})


@app.route('/api/tech-history-capabilities')
def tech_history_capabilities():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from tools.tech_history import catalog_sha256
    from tools.tech_history_artifact import ARTIFACT_VERSION
    from tools.tech_video_editor import policy_digest
    from tools.white_story import FORMAT
    return jsonify({"ok": True, "artifact_upload": ARTIFACT_VERSION, "past_episode_recovery": 1,
                    "catalog_sha256": catalog_sha256(), "video_policy_sha256": policy_digest(), "white_story": FORMAT})


@app.route('/api/tech-history-artifact', methods=['POST'])
def tech_history_artifact():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    from uuid import uuid4
    import shutil
    from tools.tech_history_artifact import MAX_UPLOAD, save_upload, validate_artifact
    if request.content_length is None or request.content_length > MAX_UPLOAD:
        return jsonify({"ok": False, "error": "Missing/excessive upload size"}), 413
    day = request.args.get("date", "")
    publish = _request_bool("publish", {}, default=False)
    if publish and _manual_reels_only():
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    recovery = _request_bool("recovery", {}, default=False)
    try:
        target = date.fromisoformat(day)
        if publish:
            from tools.tech_history import publication_day_guard
            if not request.args.get("queue_id"):
                publication_day_guard(target, datetime.now(ZoneInfo("America/New_York")).date(), recovery)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not youtube_daily_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy"}), 409
    job_id = uuid4().hex
    folder = Path("output/tech_history") / day / job_id
    worker_started = False
    folder_created = False
    try:
        folder.mkdir(parents=True, exist_ok=False)
        folder_created = True
        save_upload(request.files, folder)
        token = request.headers.get("X-Content-History-Token", "").strip()
        artifact = validate_artifact(folder, day, token=token)
        if not publish:
            return jsonify({"ok": True, "published": False, "date": day, "quality": artifact["quality"]})
        _update_job_status(tech_history_status, "tech_history", {
            "state": "queued", "job_id": job_id, "date": day, "publish": True,
            "result": None, "error": None, "updated_at": time.time(),
        })
        thread = threading.Thread(target=_run_tech_history, args=(day, True, token, str(folder), recovery), daemon=True)
        thread.start()
        worker_started = True
        return jsonify({"ok": True, "state": "started", "job_id": job_id, "date": day}), 202
    except (ValueError, RuntimeError, OSError) as exc:
        # Only this request's newly created, explicit directory is removed.
        if folder_created:
            shutil.rmtree(folder, ignore_errors=True)
        return jsonify({"ok": False, "error": str(exc)}), 400
    finally:
        if not worker_started:
            youtube_daily_lock.release()

@app.route('/api/tech-drawn-capabilities')
def tech_drawn_capabilities():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({'ok':False}),404
    from tools.tech_drawn_artifact import ARTIFACT_VERSION, capabilities_digest
    return jsonify({'ok':True,'artifact_upload':ARTIFACT_VERSION,'fixture_digest':capabilities_digest()})


@app.route('/api/tech-drawn-status')
def tech_drawn_status_route():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({'ok':False}),404
    return jsonify({'ok':True,**_read_job_status('tech_drawn',tech_drawn_status)})


@app.route('/api/tech-drawn',methods=['POST'])
def tech_drawn_reconcile():
    if not _scheduled_authorized(_scheduled_token()): return jsonify({'ok':False}),404
    if _manual_reels_only():
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    from datetime import date
    from uuid import uuid4
    payload=request.get_json(silent=True) or {}
    day=str(request.args.get('date') or payload.get('date') or '')
    try: date.fromisoformat(day)
    except ValueError: return jsonify({'ok':False,'error':'Invalid date'}),400
    if not youtube_daily_lock.acquire(blocking=False): return jsonify({'ok':False,'state':'busy'}),409
    job_id=uuid4().hex
    _update_job_status(tech_drawn_status,'tech_drawn',{'state':'queued','job_id':job_id,'date':day,'result':None,'error':None,'updated_at':time.time()})
    token=request.headers.get('X-Content-History-Token','').strip()
    threading.Thread(target=_run_tech_drawn,args=(day,True,token,None,True),daemon=True).start()
    return jsonify({'ok':True,'state':'started','job_id':job_id,'date':day}),202


@app.route('/api/tech-drawn-artifact',methods=['POST'])
def tech_drawn_artifact():
    if not _scheduled_authorized(_scheduled_token()): return jsonify({'ok':False}),404
    from datetime import date
    from uuid import uuid4
    import shutil
    from tools.tech_drawn_artifact import MAX_UPLOAD, save_upload, validate_artifact
    if request.content_length is None or request.content_length>MAX_UPLOAD:
        return jsonify({'ok':False,'error':'Missing or excessive upload size'}),413
    day=request.args.get('date',''); publish=_request_bool('publish',{},default=False)
    if publish and _manual_reels_only():
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    recovery=_request_bool('recovery',{},default=False)
    try: date.fromisoformat(day)
    except ValueError: return jsonify({'ok':False,'error':'Invalid date'}),400
    if not youtube_daily_lock.acquire(blocking=False): return jsonify({'ok':False,'state':'busy'}),409
    job_id=uuid4().hex; folder=Path('output/tech_drawn')/day/job_id; started=False; created=False
    try:
        folder.mkdir(parents=True,exist_ok=False); created=True
        save_upload(request.files,folder); artifact=validate_artifact(folder,day)
        token=request.headers.get('X-Content-History-Token','').strip()
        if publish:
            from tools.tech_drawn_state import TechDrawnState
            retained,_=TechDrawnState(token).read_path(TechDrawnState.episode_path(day))
            if retained!=artifact['script']['episode']: raise ValueError('Artifact does not match retained reviewed episode')
        if not publish: return jsonify({'ok':True,'published':False,'date':day,'quality':artifact['quality']})
        _update_job_status(tech_drawn_status,'tech_drawn',{'state':'queued','job_id':job_id,'date':day,'result':None,'error':None,'updated_at':time.time()})
        threading.Thread(target=_run_tech_drawn,args=(day,True,token,str(folder),recovery),daemon=True).start()
        started=True
        return jsonify({'ok':True,'state':'started','job_id':job_id,'date':day}),202
    except (ValueError,RuntimeError,OSError) as exc:
        if created: shutil.rmtree(folder,ignore_errors=True)
        return jsonify({'ok':False,'error':str(exc)}),400
    finally:
        if not started: youtube_daily_lock.release()


@app.route('/api/evening-briefing-capabilities')
def evening_briefing_capabilities():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from tools.evening_script import VERSION
    from tools.evening_publish import ARTIFACT_VERSION
    from tools import manual_reel, story_claims, white_story, white_story_meme
    from tools.reel_cover_colors import VERSION as COVER_VERSION
    extra = {"white_story": white_story.FORMAT, "white_story_meme": white_story_meme.VERSION,
             "white_story_meme_hold": white_story.EXTENDED_MEME_HOLD, "rotating_photo_card": COVER_VERSION}
    if os.getenv("IG_VIDEO_UPLOAD_MODE", "url") == "resumable":
        extra.pop("rotating_photo_card")  # Route cannot preserve a standalone JPEG.
    if story_claims.enabled("news"):
        extra["news_story_claims"] = story_claims.CAPABILITY
        if manual_reel.enabled() and manual_reel.receiver_authorized(request.headers.get(manual_reel.AUTH)):
            extra["manual_reel"] = manual_reel.VERSION
    if request.args.get("slot") == "hot":
        from tools.hot_white_canary import FORMAT, delivery_enabled, enabled
        if enabled():
            extra.update(hot_white_format=FORMAT, hot_white_delivery=delivery_enabled())
            if delivery_enabled() and story_claims.enabled("hot"):
                raw = os.getenv("HOT_WHITE_SERVER_APPROVAL", "")
                try:
                    approval = json.loads(raw)
                except ValueError:
                    approval = None
                if isinstance(approval, dict):
                    extra["hot_white_approval_fingerprint"] = story_claims.fingerprint(approval)
    if request.args.get("slot") == "tech_files":
        from tools import files_white
        if files_white.receiver_enabled():
            extra["tech_files_white_format"] = files_white.FORMAT
    if "hot_white_format" in extra or "tech_files_white_format" in extra:
        from tools.reel_credits import WHITE_FOLLOW_VERSION
        from tools.white_spoken import VERSION as SPOKEN
        from tools.white_motion import VERSION as MOTION
        extra.update(white_follow_version=WHITE_FOLLOW_VERSION, white_spoken_version=SPOKEN,
                     white_motion_version=MOTION)
    return jsonify({**extra, "ok": True, "artifact_upload": ARTIFACT_VERSION, "script_version": VERSION,
                    "publisher_busy": youtube_daily_lock.locked(),
                    "archived_replay": 1,
                    "slots": ["news", "hot"],
                    "editions": ["after_close", "daily_news", "tech_files", "tech_backup"]})


@app.route('/api/evening-briefing-status')
def evening_briefing_status_route():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    status = _read_job_status("evening_briefing", evening_briefing_status)
    slot = request.args.get("slot")
    if slot and slot != status.get("slot", "news"):
        return jsonify({"ok": True, "state": "idle"})
    return jsonify({"ok": True, **status})


@app.route('/api/evening-briefing-reconcile', methods=['POST'])
def evening_briefing_reconcile():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from tools.evening_publish import reconcile
    try:
        slot = request.args.get("slot", "news")
        from tools.publishing_window import slot_for
        edition = request.args.get("edition", "after_close")
        slot_for(edition, slot)
        result = reconcile(request.args.get("date", ""), request.headers.get("X-Content-History-Token", ""),
                           edition=edition, **({"slot": slot} if slot == "hot" else {}))
        return jsonify(result or {"ok": False, "error": "No existing publication intent"}), 200 if result else 404
    except (ValueError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409


@app.route('/api/evening-briefing-artifact', methods=['POST'])
def evening_briefing_artifact():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    from datetime import date
    from uuid import uuid4
    import shutil
    from tools import manual_reel, story_claims
    from tools.evening_publish import FILES, MAX_UPLOAD, save_upload, validate_artifact, publication_guard
    from tools.reel_cover_colors import VERSION as COVER_VERSION
    from tools.scheduled_photo_card import PHOTO_FIELD
    from tools import files_white
    from tools.reel_checkpoint import LIMIT
    artifact_format = request.args.get("format")
    publish = _request_bool("publish", {}, default=False)
    manual = request.headers.get(manual_reel.HEADER)
    if publish and manual_reel.enabled() and manual != manual_reel.VERSION:
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    if manual is not None and (manual != manual_reel.VERSION or not manual_reel.enabled()
            or not manual_reel.receiver_authorized(request.headers.get(manual_reel.AUTH))):
        return jsonify({"ok": False, "error": "Manual Reel receiver authorization unavailable"}), 403
    files_format = artifact_format if artifact_format == files_white.FORMAT else None
    hot_format = artifact_format if files_format is None else None
    fields = files_queue = None
    color_transport = request.headers.get("X-Rotating-Photo-Card")
    if color_transport is not None:
        if (artifact_format is not None or color_transport != COVER_VERSION
                or os.getenv("IG_VIDEO_UPLOAD_MODE", "url") == "resumable"):
            return jsonify({"ok": False, "error": "Unsupported rotating photo-card transport"}), 400
        fields = {**FILES, **PHOTO_FIELD}
        MAX_UPLOAD += sum(limit for _, limit in PHOTO_FIELD.values())
    if files_format:
        if not files_white.receiver_enabled():
            return jsonify({"ok": False, "error": "White Files capability disabled"}), 400
        MAX_UPLOAD = LIMIT + 1_000_000
    if hot_format is not None:
        from tools import hot_white_canary as hot
        if not hot.enabled() or hot_format != hot.FORMAT:
            return jsonify({"ok": False, "error": "Hot white capability disabled"}), 400
        MAX_UPLOAD += sum(limit for _, limit in (*hot.SIDECARS.values(), *hot.MEDIA.values()))
    if request.content_length is None or request.content_length > MAX_UPLOAD:
        return jsonify({"ok": False, "error": "Missing/excessive upload size"}), 413
    day = request.args.get("date", "")
    edition = request.args.get("edition", "after_close")
    slot = request.args.get("slot", "news")
    wire_slot = slot
    if files_format and wire_slot == "tech_files":
        slot = "news"  # Preserve the existing Tech Files ledger and worker.
    slot_options = {"slot": slot} if slot == "hot" else {}
    pilot = _request_bool("pilot", {}, default=False)
    replay = _request_bool("replay", {}, default=False)
    youtube = _request_bool("youtube", {}, default=False)
    token = request.headers.get("X-Content-History-Token", "").strip()
    claim_protocol = request.headers.get("X-News-Story-Claims")
    try:
        from tools.publishing_window import slot_for
        effective_slot = slot_for(edition, slot)
        claimed = publish and story_claims.enabled(effective_slot)
        if claim_protocol and (not claimed or claim_protocol != story_claims.CAPABILITY):
            raise ValueError("Receiver does not support the News story claim protocol")
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError("Use a canonical editorial date")
        if manual:
            if (not color_transport or artifact_format is not None or pilot or replay or youtube
                    or any(request.args.get(key) for key in ("queue_id", "source_urls", "forced", "single_source", "replace"))):
                raise ValueError("Manual Reel requires the current White Story transport")
            if publish:
                publication_guard(day, edition=edition, manual=True, **slot_options)
                if not token or effective_slot in {"hot", "news"} and not claimed:
                    raise ValueError("Manual publication requires durable state and shared News claims")
        elif files_format:
            if (wire_slot != "tech_files" or edition != "tech_files" or pilot or replay or youtube or not publish
                    or not token or request.args.get("queue_id") != f"{day}-tech_files"
                    or any(request.args.get(key) for key in ("source_urls", "forced", "single_source", "replace"))):
                raise ValueError("White Files requires its explicit Tech Files slot, date and queue")
            from tools.delivery_queue import request as queued_request
            files_queue = queued_request(token, request.args["queue_id"])
            if files_queue.get("format") != files_format:
                raise ValueError("White Files upload requires the matching queued format")
            fields = files_white.transport_fields(request.files)
        elif hot_format is not None:
            if (slot != "hot" or edition != "daily_news" or pilot or replay or youtube
                    or any(request.args.get(key) for key in ("source_urls", "forced", "single_source", "replace"))
                    or (not publish and request.args.get("queue_id"))):
                raise ValueError("Hot white requires automatic Hot/daily_news without replay or replacement")
            fields = hot.transport_fields(request.files)
        elif publish:
            if not request.args.get("queue_id"):
                publication_guard(day, pilot, edition=edition, replay=replay, **slot_options)
            if not token:
                raise ValueError("Durable-state token required for publishing")
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not youtube_daily_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy"}), 409
    job_id = uuid4().hex
    folder = Path("output/evening_briefing") / day / job_id
    created, started = False, False
    try:
        folder.mkdir(parents=True, exist_ok=False)
        created = True
        if hot_format is not None:
            save_upload(request.files, folder, fields=fields)
            artifact = validate_artifact(folder, day, edition=edition, slot=slot, hot_format=hot_format)
            if not publish:
                shutil.rmtree(folder)
                return jsonify({"ok": True, "published": False, "quality": artifact["quality"]})
            if not token or request.args.get("queue_id") != f"{day}-hot" or claim_protocol != story_claims.CAPABILITY:
                raise ValueError("White Hot publication requires the claimed Hot queue protocol")
            hot.require_delivery()
            if not hot.delivery_enabled():
                raise ValueError("Hot white delivery is disabled")
        else:
            save_upload(request.files, folder, **({"fields": fields} if files_format or color_transport else {}))
        claim_options = {}
        queued = None
        if claimed and request.args.get("queue_id"):
            from tools.delivery_queue import request as queued_request
            key = request.args["queue_id"]
            if key != f"{day}-{effective_slot}":
                raise ValueError("News queue does not match receiver slot and date")
            queued = queued_request(token, key)
            claim_options["queue_id"] = key
        validation_options = {"queued": queued} if queued else {}
        if files_format:
            artifact = validate_artifact(folder, day, edition=edition, queued=files_queue, files_format=files_format)
            claim_options["queue_id"] = files_queue["id"]
        elif hot_format is None:
            artifact = validate_artifact(folder, day, pilot=pilot, edition=edition, replay=replay,
                                         **slot_options, **validation_options)
        else:
            hot.receiver_approval(folder, artifact, day, hot.current_time(), queued)
        if bool((artifact.get("script") or {}).get("rotating_photo_card")) != bool(color_transport):
            raise ValueError("Rotating cover does not match its declared upload transport")
        saved_manual = (artifact.get("script") or {}).get("manual_reel")
        if bool(saved_manual) != bool(manual):
            raise ValueError("Export does not match its manual receiver contract")
        if manual:
            manual_reel.require_format(artifact, publish=publish)
        if not publish:
            if color_transport:
                shutil.rmtree(folder)  # No job starts and the temporary reviewed files need not remain.
            return jsonify({"ok": True, "published": False, "quality": artifact["quality"]})
        if manual:
            claim_options["manual"] = True
        elif claimed:
            script = artifact["script"]
            if script.get("delivery_queue_id") and script["delivery_queue_id"] != claim_options.get("queue_id"):
                raise ValueError("Upload must name its claimed News queue explicitly")
            story_claims.prepare_artifact(token, day, effective_slot, folder, script,
                                          story_claims.current_time(), queued=queued)
        _update_job_status(evening_briefing_status, "evening_briefing", {
            "state": "queued", "job_id": job_id, "date": day, "slot": slot, "result": None, "error": None,
            "updated_at": time.time()})
        threading.Thread(target=_run_evening_briefing,
            args=(folder, day, token, pilot, youtube, job_id), kwargs={**slot_options, **claim_options}, daemon=True).start()
        started = True
        return jsonify({"ok": True, "state": "started", "job_id": job_id, "date": day}), 202
    except manual_reel.Held as exc:
        if created:
            shutil.rmtree(folder, ignore_errors=True)
        return jsonify({"ok": False, "held": True, "reason": exc.reason, "not_before": exc.not_before}), 409
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        if created:
            shutil.rmtree(folder, ignore_errors=True)
        return jsonify({"ok": False, "error": str(exc)}), 400
    finally:
        if not started:
            youtube_daily_lock.release()



@app.post('/api/one-reel-pilot/<action_run_id>/<preview_run_id>')
def send_one_reel_pilot(action_run_id, preview_run_id):
    import shutil
    from tempfile import mkdtemp
    from uuid import uuid4
    from tools import one_reel_pilot as first, render_reel_preview as preview
    from tools.manual_reel import Held
    from tools.manual_reel_stage import require_run_id

    try:
        require_run_id(action_run_id)
        require_run_id(preview_run_id)
    except ValueError:
        return jsonify({"ok": False}), 404
    bearer, _, jwt_token = request.headers.get('Authorization', '').partition(' ')
    if (request.args or request.content_length not in (None, 0) or bearer.lower() != 'bearer'
            or not preview.authorized_action(jwt_token, action_run_id, os.getenv('RENDER_GIT_COMMIT'),
                audience=first.AUDIENCE, workflow=f'moscardino1/cronispherender/{first.WORKFLOW}@refs/heads/main',
                environment=first.ENVIRONMENT)):
        return jsonify({"ok": False}), 403
    try:
        first.approval(preview_run_id)
    except Held as exc:
        return jsonify({"ok": False, "reason": exc.reason}), 409
    except (ValueError, RuntimeError, KeyError, TypeError):
        return jsonify({"ok": False, "reason": "pilot_approval_unverifiable"}), 503
    if not youtube_daily_lock.acquire(blocking=False):
        return jsonify({"ok": False, "reason": "publisher_busy"}), 409
    folder, started = None, False
    try:
        parent = Path('output/evening_briefing')
        parent.mkdir(parents=True, exist_ok=True)
        folder = Path(mkdtemp(prefix='first-reel-', dir=parent))
        scope = first.restore_preview(preview_run_id, folder)
        token = first.validate(folder, scope)
        job_id = uuid4().hex
        first.FirstSend(token).consume(first.require_exact(folder, preview_run_id), action_run_id, job_id)
        _update_job_status(evening_briefing_status, 'evening_briefing', {
            'state': 'queued', 'job_id': job_id, 'date': scope['date'], 'slot': 'hot',
            'result': None, 'error': None, 'updated_at': time.time()})
        threading.Thread(target=_run_evening_briefing,
            args=(folder, scope['date'], token, False, False, job_id),
            kwargs={'slot': 'hot', 'manual': True, 'reviewed_pilot': preview_run_id}, daemon=True).start()
        started = True
        return jsonify({"accepted": True, "job_id": job_id, "preview_run_id": preview_run_id}), 202
    except Held as exc:
        return jsonify({"ok": False, "reason": exc.reason, "not_before": exc.not_before}), 409
    except Exception:
        # No request or private text in public responses, and no send after ambiguous reservation.
        return jsonify({"ok": False, "reason": "pilot_preflight_or_acceptance_unconfirmed"}), 503
    finally:
        if not started:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
            youtube_daily_lock.release()


def _run_evening_briefing(folder, day, token, pilot, youtube, job_id, *, slot="news", queue_id=None,
                         manual=False, reviewed_pilot=None):
    from tools.manual_reel import Held

    try:
        from tools.evening_publish import publish
        _update_job_status(evening_briefing_status, "evening_briefing", {
            "state": "running", "job_id": job_id, "date": day, "updated_at": time.time()})
        options = {"slot": slot} if slot == "hot" else {}
        if queue_id:
            options["queue_id"] = queue_id
        if manual:
            options["manual"] = True
        if reviewed_pilot is not None:
            options["reviewed_pilot"] = reviewed_pilot
        result = publish(folder, day, token, pilot=pilot, youtube=youtube, **options)
        _update_job_status(evening_briefing_status, "evening_briefing", {
            "state": "completed", "job_id": job_id, "date": day, "result": result, "error": None,
            "updated_at": time.time()})
    except Held as exc:
        _update_job_status(evening_briefing_status, "evening_briefing", {
            "state": "completed", "job_id": job_id, "date": day, "slot": slot, "error": None,
            "result": {"held": True, "reason": exc.reason, "not_before": exc.not_before}, "updated_at": time.time()})
    except Exception as exc:
        _update_job_status(evening_briefing_status, "evening_briefing", {
            "state": "failed", "job_id": job_id, "date": day, "error": str(exc), "updated_at": time.time()})
    finally:
        if reviewed_pilot is not None:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
        youtube_daily_lock.release()


@app.route('/api/youtube-instagram', methods=['POST'])
def youtube_instagram():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    if _manual_reels_only():
        return jsonify({"ok": False, "error": "Use the manual Reel workflow"}), 410
    if not youtube_instagram_lock.acquire(blocking=False):
        return jsonify({"ok": False, "state": "busy", "status": youtube_instagram_status}), 409

    payload = request.get_json(silent=True, cache=False) or {}
    date_value = request.args.get("date") or payload.get("date")
    _update_job_status(
        youtube_instagram_status,
        "youtube_instagram",
        {
            "state": "queued",
            "date": date_value,
            "result": None,
            "error": None,
            "updated_at": time.time(),
        },
    )
    thread = threading.Thread(target=_run_youtube_instagram, args=(date_value,), daemon=True)
    thread.start()
    return jsonify({"ok": True, "state": "started", "date": date_value}), 202

@app.route('/api/youtube-instagram-status')
def youtube_instagram_status_route():
    if not _scheduled_authorized(_scheduled_token()):
        return jsonify({"ok": False}), 404
    return jsonify({"ok": True, **_read_job_status("youtube_instagram", youtube_instagram_status)})

@app.route('/media/<path:filename>')
def media(filename):
    expected_secret = os.environ.get("PUBLIC_MEDIA_SECRET") or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected_secret or request.args.get("secret") != expected_secret:
        return jsonify({"ok": False}), 404
    return send_from_directory("output", filename)

def _scheduled_token() -> str | None:
    return request.headers.get("X-Scheduled-Post-Secret") or request.args.get("token")

def _scheduled_authorized(token: str | None) -> bool:
    expected = os.environ.get("SCHEDULED_POST_SECRET") or os.environ.get("DASHBOARD_SECRET", "")
    return bool(expected and token == expected)


def _request_bool(name: str, payload: dict, *, default: bool) -> bool:
    if name in request.args:
        return request.args.get(name, "").strip().lower() in {"1", "true", "yes"}
    if name in payload:
        value = payload.get(name)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes"}
    return default


def _recent_scheduled_logs() -> list[str]:
    log_path = "cronisphere.log"
    try:
        with open(log_path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()[-120:]
    except OSError:
        return []

    relevant_markers = (
        "SCHEDULED_",
        "FETCH_NEWS",
        "GENERATE_COPY",
        "GENERATE_IMAGES",
        "POST_INSTAGRAM",
        "FORMAT_LAB",
        "PUBBLICATO",
        "Errore",
        "Instagram API error",
    )
    relevant = [line.strip() for line in lines if any(marker in line for marker in relevant_markers)]
    return relevant[-40:]

def _append_log(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    try:
        with open("cronisphere.log", "a", encoding="utf-8") as handle:
            handle.write(f"[{timestamp}] {message}\n")
    except OSError:
        pass

def _job_status_path(name: str) -> Path:
    return STATUS_DIR / f"{name}.json"

def _read_job_status(name: str, fallback: dict) -> dict:
    path = _job_status_path(name)
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return dict(fallback)

def _update_job_status(target: dict, name: str, updates: dict) -> None:
    target.update(updates)
    try:
        STATUS_DIR.mkdir(parents=True, exist_ok=True)
        temp_path = _job_status_path(name).with_suffix(".tmp")
        temp_path.write_text(json.dumps(target, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(_job_status_path(name))
    except OSError as exc:
        print(f"⚠️ Could not persist {name} status: {exc}", flush=True)

def _run_scheduled_post(
    kind: str | None,
    slot: str | None,
    publish: bool = True,
    content_history_token: str = "",
    groq_api_key: str = "",
) -> None:
    previous_content_history_token = os.environ.get("GITHUB_CONTENT_LOG_TOKEN")
    if content_history_token:
        os.environ["GITHUB_CONTENT_LOG_TOKEN"] = content_history_token
    try:
        _update_job_status(
            scheduled_post_status,
            "scheduled_post",
            {
                "state": "running",
                "kind": kind,
                "slot": slot,
                "publish": publish,
                "groq_fallback_available": bool(groq_api_key or os.getenv("GROQ_API_KEY", "")),
                "result": None,
                "error": None,
                "updated_at": time.time(),
            },
        )
        try:
            from tools.scheduled_posts import run_scheduled_post

            result = run_scheduled_post(
                kind=kind, slot=slot, publish=publish, groq_api_key=groq_api_key,
            )  # type: ignore[arg-type]
            state = "completed" if result.get("ok") or result.get("skipped") else "failed"
            _update_job_status(
                scheduled_post_status,
                "scheduled_post",
                {
                    "state": state,
                    "kind": result.get("kind") or kind,
                    "slot": result.get("slot") or slot,
                    "publish": publish,
                    "result": result,
                    "error": result.get("error"),
                    "updated_at": time.time(),
                },
            )
        except Exception as exc:
            error_detail = traceback.format_exc()
            _append_log(f"SCHEDULED_JOB_EXCEPTION error={exc}")
            _update_job_status(
                scheduled_post_status,
                "scheduled_post",
                {
                    "state": "failed",
                    "kind": kind,
                    "slot": slot,
                    "publish": publish,
                    "result": {"ok": False, "error": str(exc), "traceback": error_detail},
                    "error": str(exc),
                    "updated_at": time.time(),
                },
            )
    finally:
        if content_history_token:
            if previous_content_history_token is None:
                os.environ.pop("GITHUB_CONTENT_LOG_TOKEN", None)
            else:
                os.environ["GITHUB_CONTENT_LOG_TOKEN"] = previous_content_history_token
        scheduled_post_lock.release()

def _run_instagram_insights(content_history_token: str = "") -> None:
    previous_content_history_token = os.environ.get("GITHUB_CONTENT_LOG_TOKEN")
    if content_history_token:
        os.environ["GITHUB_CONTENT_LOG_TOKEN"] = content_history_token
    try:
        _update_job_status(instagram_insights_status, "instagram_insights", {
            "state": "running", "result": None, "error": None, "updated_at": time.time(),
        })
        try:
            from tools.instagram_insights import collect
            result = collect()
            _update_job_status(instagram_insights_status, "instagram_insights", {
                "state": "completed" if result.get("ok") else "failed",
                "result": result, "error": None if result.get("ok") else result.get("errors"),
                "updated_at": time.time(),
            })
        except Exception as exc:
            _update_job_status(instagram_insights_status, "instagram_insights", {
                "state": "failed", "result": None, "error": str(exc), "updated_at": time.time(),
            })
    finally:
        if content_history_token:
            if previous_content_history_token is None:
                os.environ.pop("GITHUB_CONTENT_LOG_TOKEN", None)
            else:
                os.environ["GITHUB_CONTENT_LOG_TOKEN"] = previous_content_history_token
        instagram_insights_lock.release()

def _run_tech_drawn(date_value: str, publish: bool, state_token: str = '', prepared_dir=None, recovery=False) -> None:
    try:
        _update_job_status(tech_drawn_status,'tech_drawn',{'state':'running','updated_at':time.time()})
        from tools.tech_drawn import run_tech_drawn
        result=run_tech_drawn(date_value,publish=publish,state_token=state_token,prepared_dir=prepared_dir,recovery=recovery)
        _update_job_status(tech_drawn_status,'tech_drawn',{'state':'completed','result':result,'error':None,'updated_at':time.time()})
    except Exception as exc:
        _update_job_status(tech_drawn_status,'tech_drawn',{'state':'failed','result':None,'error':str(exc),'updated_at':time.time()})
    finally:
        youtube_daily_lock.release()


def _run_tech_history(date_value: str, publish: bool, state_token: str = "", prepared_dir=None, recovery=False) -> None:
    try:
        _update_job_status(tech_history_status, "tech_history", {"state": "running", "updated_at": time.time()})
        from tools.tech_history import run_tech_history
        result = run_tech_history(date_value, publish=publish, state_token=state_token, prepared_dir=prepared_dir, recovery=recovery)
        _update_job_status(tech_history_status, "tech_history", {
            "state": "completed", "result": result, "error": None, "updated_at": time.time(),
        })
    except Exception as exc:
        _update_job_status(tech_history_status, "tech_history", {
            "state": "failed", "result": None, "error": str(exc), "updated_at": time.time(),
        })
    finally:
        youtube_daily_lock.release()


def _run_youtube_daily(
    date_value: str | None,
    force: bool = False,
    upload: bool = True,
    publish_instagram: bool = False,
) -> None:
    try:
        _update_job_status(
            youtube_daily_status,
            "youtube_daily",
            {
                "state": "running",
                "date": date_value,
                "force": force,
                "upload": upload,
                "publish_instagram": publish_instagram,
                "result": None,
                "error": None,
                "updated_at": time.time(),
            },
        )
        try:
            from tools.youtube_daily import run_daily_youtube

            result = run_daily_youtube(date_value=date_value, upload=upload, force=force)
            completed = bool(result.get("ok") or result.get("skipped"))
            instagram_result = None
            if completed and publish_instagram and not result.get("skipped"):
                instagram_result = _run_chained_youtube_instagram(result.get("date") or date_value)
                result["instagram_result"] = instagram_result
                if not (instagram_result.get("ok") or instagram_result.get("skipped")):
                    completed = False
            _update_job_status(
                youtube_daily_status,
                "youtube_daily",
                {
                    "state": "completed" if completed else "failed",
                    "date": result.get("date") or date_value,
                    "force": force,
                    "upload": upload,
                    "publish_instagram": publish_instagram,
                    "result": result,
                    "error": result.get("error")
                    or ((instagram_result or {}).get("error") if instagram_result else None),
                    "updated_at": time.time(),
                },
            )
        except Exception as exc:
            _update_job_status(
                youtube_daily_status,
                "youtube_daily",
                {
                    "state": "failed",
                    "date": date_value,
                    "force": force,
                    "upload": upload,
                    "publish_instagram": publish_instagram,
                    "result": None,
                    "error": str(exc),
                    "updated_at": time.time(),
                },
            )
    finally:
        youtube_daily_lock.release()

def _run_chained_youtube_instagram(date_value: str | None) -> dict:
    if not youtube_instagram_lock.acquire(blocking=False):
        return {"ok": False, "state": "busy", "error": "youtube_instagram_job_busy"}
    try:
        return _publish_youtube_instagram_job(date_value)
    finally:
        youtube_instagram_lock.release()

def _run_youtube_instagram(date_value: str | None) -> None:
    try:
        _publish_youtube_instagram_job(date_value)
    finally:
        youtube_instagram_lock.release()

def _publish_youtube_instagram_job(date_value: str | None) -> dict:
    _update_job_status(
        youtube_instagram_status,
        "youtube_instagram",
        {
            "state": "running",
            "date": date_value,
            "result": None,
            "error": None,
            "updated_at": time.time(),
        },
    )
    try:
        from tools.youtube_daily import publish_daily_video_to_instagram

        result = publish_daily_video_to_instagram(date_value=date_value)
        completed = bool(result.get("ok") or result.get("skipped"))
        _update_job_status(
            youtube_instagram_status,
            "youtube_instagram",
            {
                "state": "completed" if completed else "failed",
                "date": result.get("date") or date_value,
                "result": result,
                "error": result.get("error"),
                "updated_at": time.time(),
            },
        )
        return result
    except Exception as exc:
        result = {"ok": False, "error": str(exc), "date": date_value}
        _update_job_status(
            youtube_instagram_status,
            "youtube_instagram",
            {
                "state": "failed",
                "date": date_value,
                "result": result,
                "error": str(exc),
                "updated_at": time.time(),
            },
        )
        return result

@app.route('/telegram/<path:secret>', methods=['POST'])
def telegram_webhook(secret):
    expected_secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected_secret or secret != expected_secret:
        return jsonify({"ok": False}), 404

    from tools.telegram_webhook import handle_telegram_update

    handle_telegram_update(request.get_json(silent=True) or {}, os.environ["TELEGRAM_CHAT_ID"])
    return jsonify({"ok": True})

def configure_telegram_webhook():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
    public_url = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    if not token or not secret or not public_url:
        print("⚠️ Telegram webhook not configured: missing token, secret, or public URL.", flush=True)
        return

    webhook_url = f"{public_url.rstrip('/')}/telegram/{secret}"
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/setWebhook",
            json={"url": webhook_url, "drop_pending_updates": False},
            timeout=(5, 15),
        )
        print(f"🔗 Telegram webhook setup: {resp.status_code} {resp.text[:200]}", flush=True)
    except Exception as exc:
        print(f"⚠️ Telegram webhook setup failed: {exc}", flush=True)

def configure_telegram_webhook_async():
    def _runner():
        time.sleep(2)
        configure_telegram_webhook()

    threading.Thread(target=_runner, daemon=True).start()


def validate_render_env() -> None:
    if not _is_render():
        return

    required = [
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "TELEGRAM_WEBHOOK_SECRET",
        "PUBLIC_MEDIA_SECRET",
        "DASHBOARD_SECRET",
        "IG_PUBLISH_MODE",
        "IG_GRAPH_ACCESS_TOKEN",
        "IG_GRAPH_USER_ID",
        "IMAGE_PROVIDER",
        "IMAGE_MODE",
        "PEXELS_API_KEY",
    ]

    missing = [name for name in required if not os.environ.get(name)]
    if not (os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENROUTERKEY")):
        missing.append("OPENROUTER_API_KEY or OPENROUTERKEY")

    if missing:
        print(f"⚠️ Missing Render env vars: {', '.join(missing)}", flush=True)
    else:
        print("✅ Render env check passed.", flush=True)

if __name__ == "__main__":
    materialize_session_secrets()
    validate_render_env()

    telegram_mode = os.environ.get("TELEGRAM_MODE", "polling").lower()
    if telegram_mode == "webhook":
        print("🚀 Starting Telegram Webhook Orchestrator...", flush=True)
        configure_telegram_webhook_async()
    else:
        print("🚀 Starting Telegram Polling Orchestrator...", flush=True)
        subprocess.Popen(["python3", "-u", "telegram_launcher.py"])
    
    # Start the web server. Render provides PORT automatically.
    port = int(os.environ.get("PORT", 7860))
    print(f"🌐 Starting Web Server on port {port}...", flush=True)
    app.run(host='0.0.0.0', port=port, threaded=True)
