"""Route a single authorized Actions start through the normal Reel pipeline."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import os
import tempfile

import requests

from tools import manual_reel as manual
from tools.evening_publish import ARTIFACT_VERSION
from tools.evening_script import VERSION as SCRIPT_VERSION
from tools.manual_reel_stage import FIELDS, PrivateReels, require_run_id
from tools.publishing_window import TZ
from tools.reel_run_result import emit


class ManualRun:
    after_close = staticmethod(manual.use_after_close)

    def __init__(self, mode, run_id, reviewed):
        self.publish = mode == "publish"
        self.run_id = run_id
        self.reviewed = reviewed
        from tools.render_reel_preview import RenderReels

        render_store = os.getenv("REEL_PREVIEW_RENDER_URL")
        self.stage = RenderReels(render_store) if render_store and not self.publish else PrivateReels()
        self.last_track = None
        self.saved_review_id = None
        self.phase = "source_and_render"
        self.locked_draft = None

    def restore(self, folder, day, slot):
        self.phase = "restore_exact_review"
        self.stage.restore(folder, day, slot, self.reviewed)
        self.saved_review_id = self.reviewed

    def music_kit(self):
        return self.stage.music_kit()

    def check_queue(self, token, day, slot):
        manual.ledger_preflight(token, day, slot)

    def prepare_format(self, script, token, day, slot):
        from tools.reel_cover_colors import plan
        from tools.run_evening_briefing_job import recent_story_context

        script["manual_reel"] = manual.VERSION
        cover = plan(token, f"{day}-{slot}")
        if cover is None:
            raise manual.Held("cover_rotation_unavailable")
        script["rotating_photo_card"] = cover
        peer_slot = "hot" if slot == "hot" else "news"
        records = recent_story_context(token, day, script["edition"], slot=peer_slot)
        self.last_track = next((row["nautico_music"]["track"] for row in sorted(
            records, key=lambda row: row.get("published_at") or row.get("created_at", ""), reverse=True)
            if isinstance(row.get("nautico_music"), dict)), None)

    def complete(self, folder, artifact, day, slot, ledger, base, headers, *, reuse):
        from tools.reel_cover_colors import VERSION as COVER_VERSION
        from tools.white_story import EXTENDED_MEME_HOLD, FORMAT
        from tools.white_story_meme import VERSION as MEME_VERSION

        manual.require_format(artifact)
        from tools.render_reel_preview import RenderReels

        encoded_peak = None
        if isinstance(self.stage, RenderReels):
            self.phase = "encoded_music_verification"
            encoded_peak = self.stage.verify_music(folder, artifact)
        if not reuse:
            self.phase = "private_review_staging"
            self.stage.save(folder, day, slot, self.run_id)
            self.saved_review_id = self.run_id
        if not self.publish:
            return {"preview": self.saved_review_id, "date": day, "music": artifact["script"]["nautico_music"],
                    "encoded_music_peak": encoded_peak}
        self.phase = "publish_preflight"
        manual.require_format(artifact, publish=True)
        script = artifact["script"]
        manual.require_date(day, script["edition"])
        headers = {**headers, manual.HEADER: manual.VERSION,
                   manual.AUTH: os.environ["MANUAL_REEL_RECEIVER_SECRET"], "X-Rotating-Photo-Card": COVER_VERSION}
        response = requests.get(base + "/api/evening-briefing-capabilities", headers=headers, timeout=(5, 30))
        response.raise_for_status()
        capabilities = response.json()
        required = {"manual_reel": manual.VERSION, "artifact_upload": ARTIFACT_VERSION,
                    "script_version": SCRIPT_VERSION, "rotating_photo_card": COVER_VERSION,
                    "white_story": FORMAT, "white_story_meme": MEME_VERSION,
                    "white_story_meme_hold": EXTENDED_MEME_HOLD}
        if any(capabilities.get(key) != value for key, value in required.items()):
            raise manual.Held("manual_White_receiver_or_cover_transport_unavailable")
        if capabilities.get("publisher_busy") is not False:
            raise manual.Held("receiver_busy_or_uncertain")
        self.phase = "receiver_delivery"
        return self.send(base, headers, ledger, folder, day, script["edition"], slot)

    def existing_receipt(self, base, headers, previous, day, edition, *, slot="news"):
        self.phase = "receipt_reconciliation"
        if previous["state"] == "published" and previous.get("instagram_reel_permalink"):
            return {**previous, "skipped": True, "reason": "already_published"}
        response = requests.post(base + "/api/evening-briefing-reconcile", headers=headers,
                                 params={"date": day, "edition": edition, "slot": slot}, timeout=(5, 50))
        if response.status_code != 200 or not response.json().get("instagram_reel_media_id"):
            raise manual.Held("publication_uncertain_reconcile_before_new_start")
        return {**response.json(), "skipped": True, "reason": "already_published"}

    @staticmethod
    def send(base, headers, ledger, folder, day, edition, slot):
        from contextlib import ExitStack
        from tools.run_evening_briefing_job import wait_for_publication

        news_slot = "hot" if slot == "hot" else "news"
        try:
            with ExitStack() as stack:
                files = {field: (name, stack.enter_context((folder / name).open("rb")))
                         for field, (name, _) in FIELDS.items()}
                response = requests.post(base + "/api/evening-briefing-artifact", headers=headers, files=files,
                                         params={"date": day, "edition": edition, "slot": news_slot,
                                                 "publish": "true"}, timeout=(10, 180))
        except (requests.RequestException, ValueError):
            raise manual.Held("receiver_acceptance_uncertain_reconcile_before_new_start") from None
        if response.status_code == 202:
            try:
                return wait_for_publication(base, headers, response.json()["job_id"], ledger, day, folder, slot=news_slot)
            except (RuntimeError, requests.RequestException, KeyError, ValueError):
                receipt, _ = ledger.read(day)
                if receipt and receipt.get("state") == "published" and receipt.get("instagram_reel_media_id"):
                    return receipt
                if receipt and receipt.get("state") == "publishing":
                    raise manual.Held("publication_uncertain_reconcile_before_new_start") from None
                raise
        if response.status_code in {409, 429, 503}:
            result = response.json()
            return {"held": True, "reason": result.get("reason", "receiver_busy_or_uncertain"),
                    "not_before": result.get("not_before")}
        response.raise_for_status()
        raise RuntimeError("Receiver did not accept the exact Reel")


def run(main):
    series = os.environ.get("CRONISPHERE_REEL_SERIES", "")
    mode = os.environ["CRONISPHERE_REEL_MODE"]
    if series not in manual.SERIES or mode not in {"preview", "publish"}:
        raise ValueError("Choose one Reel series and preview or publish")
    if mode == "publish" and not manual.PUBLISH_ENABLED:
        raise ValueError("The new Reel workflow is preview-only during rollout")
    if (os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.getenv("GITHUB_REF") != "refs/heads/main"
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"
            or os.getenv("GITHUB_WORKFLOW_REF") != f'{os.getenv("GITHUB_REPOSITORY")}/{manual.WORKFLOW}@refs/heads/main'):
        raise ValueError("The Reel requires a fresh manual start of the main workflow")
    if any(os.getenv(key) for key in ("DELIVERY_QUEUE_ID", "EDITORIAL_DATE", "REPLAY_SOURCE_RUN",
            "REPLAY_EVENING", "EVENING_PILOT", "HOT_WHITE_TRIAL_DATE", "HOT_WHITE_CANARY",
            "HOT_WHITE_REVIEW_INPUT", "TECH_FILES_WHITE", "UPLOAD_YOUTUBE", "NEWS_REPLACE_QUEUED")):
        raise ValueError("Legacy scheduling, replay and override inputs are unavailable for this workflow")
    slot, edition = manual.SERIES[series]
    reviewed = os.getenv("REVIEWED_REEL_RUN_ID", "").strip()
    if reviewed:
        require_run_id(reviewed)
        if mode != "publish":
            raise ValueError("The reviewed run ID is for an explicit publish or resume")
    if edition == "tech_files" and os.getenv("NEWS_SOURCE_URLS", "").strip():
        raise ValueError("Explicit newsroom URLs are available for Hot News and Daily Brief")
    if mode == "publish":
        state_token = os.getenv("REEL_STATE_TOKEN")
        if not state_token or not os.getenv("MANUAL_REEL_RECEIVER_SECRET"):
            raise ValueError("The protected Reel publishing environment is unavailable")
        os.environ["GITHUB_TOKEN"] = state_token
    run_id = os.environ["GITHUB_RUN_ID"]
    require_run_id(run_id)
    day = datetime.now(TZ).date().isoformat()
    episode = f"{day}-{slot}"
    os.environ.update(REEL_SLOT="hot" if slot == "hot" else "news", REEL_EDITION=edition,
                      PUBLISH_EVENING=str(mode == "publish").lower(),
                      REUSE_EVENING_ARTIFACT=str(bool(reviewed)).lower())
    job = None
    try:
        job = ManualRun(mode, run_id, reviewed)
        locked = os.getenv("CRONISPHERE_LOCKED_PREVIEW", "false") == "true"
        protected_draft = os.environ.pop("CRONISPHERE_LOCKED_DRAFT", "")
        if locked:
            if (mode != "preview" or slot != "hot" or reviewed or not os.getenv("REEL_PREVIEW_RENDER_URL")
                    or os.getenv("NEWS_SINGLE_SOURCE", "false").lower() == "true"):
                raise manual.Held("locked_preview_requires_fresh_private_hot_run")
            from tools.daily_news_sources import parse_source_urls
            from tools.locked_reel_preview import draft_from_secret

            urls = parse_source_urls(os.getenv("NEWS_SOURCE_URLS", ""))
            job.locked_draft = draft_from_secret(protected_draft, day=day, urls=urls)
        del protected_draft
        if locked:
            # The repository and run logs are public. Do not echo private script
            # or reviewer output from the legacy diagnostic path.
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as diagnostics:
                with redirect_stdout(diagnostics), redirect_stderr(diagnostics):
                    result = main(manual_run=job)
        else:
            result = main(manual_run=job)
    except manual.Held as exc:
        result = {"held": True, "reason": exc.reason, "not_before": exc.not_before}
    except Exception as exc:
        from tools.openrouter_client import ReviewUnavailable
        if isinstance(exc, ReviewUnavailable):
            reset = getattr(exc, "reset_at", None)
            due = datetime.fromtimestamp(reset, TZ).isoformat() if reset else None
            emit(f"HELD {episode} reason={type(exc).__name__} not_before={due or 'unknown'} next=manual_review")
            return
        phase = job.phase if job else "private_worker_setup"
        emit(f"FAILED {episode} stage={phase} error={type(exc).__name__}")
        if job and job.locked_draft is not None:
            raise RuntimeError("Locked private preview failed") from None
        raise
    if result.get("preview"):
        music = result["music"]
        proof = ""
        if result.get("encoded_music_peak") is not None:
            proof = f" track={music['track']} decoded_audio=true true_peak_dbtp={result['encoded_music_peak']:.2f}"
        emit(f"PREVIEW {episode} reviewed_run_id={result['preview']} "
             f"music={music if isinstance(music, str) else music['version']}{proof} next=review_private_export")
    elif result.get("held") or result.get("queued"):
        checkpoint = job.saved_review_id if job else None
        next_step = ("reviewed_run_id=" + checkpoint + " next=resolve_hold_before_explicit_resume"
                     if checkpoint else "next=manual_review_required")
        emit(f"HELD {episode} reason={result.get('reason', 'delivery_held')} "
             f"not_before={result.get('not_before') or 'unknown'} {next_step}")
    elif result.get("skipped"):
        emit(f"SKIPPED {episode} reason={result.get('reason', 'already_handled')} "
             f"media_id={result.get('instagram_reel_media_id', '')} permalink={result.get('instagram_reel_permalink', '')}")
    elif result.get("instagram_reel_media_id"):
        emit(f"PUBLISHED {episode} media_id={result['instagram_reel_media_id']} "
             f"permalink={result.get('instagram_reel_permalink') or 'pending_receipt_lookup'}")
    else:
        raise RuntimeError("Run returned without a recognized Reel outcome")
    return result
