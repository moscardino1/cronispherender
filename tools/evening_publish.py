"""Validated uploads and durable, non-duplicating publication of evening Reels."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from tools import story_claims
from tools.prepublish_qa import QARejected
from tools.evening_sources import TZ, validate_source
from tools.evening_script import VERSION, validate_draft
from tools.evening_render import digest, build_caption
from tools.publishing_window import NEWS_SLOTS, slot_for
from tools.tech_history_state import HistoryLedger, find_published

ARTIFACT_VERSION = 7  # Publisher validates motion openings.
FILES = {"video": ("evening-briefing.mp4", 80_000_000), "cover": ("reel_cover.jpg", 5_000_000),
         "follow_card": ("series_end_card.png", 5_000_000), "credits_card": ("source_end_card.png", 5_000_000),
         "script": ("script.json", 150_000), "quality": ("video_quality.json", 150_000),
         "caption": ("caption.txt", 20_000)}
MAX_UPLOAD = sum(limit for _, limit in FILES.values()) + 1_000_000
APPROVED_PILOT_DAY = "2026-09-29"


class EveningLedger(HistoryLedger):
    @staticmethod
    def _path(day):
        return "/contents/evening-briefing/" + date.fromisoformat(day).isoformat() + ".json"

    def recent_assets(self, day):
        records = []
        for ago in range(1, 9):
            record, _ = self.read((date.fromisoformat(day) - timedelta(days=ago)).isoformat())
            if record:
                records.extend(record.get("visual_assets", []))
        return records


class TechFilesLedger(EveningLedger):
    @staticmethod
    def _path(day):
        return "/contents/tech-files/" + date.fromisoformat(day).isoformat() + ".json"


class HotLedger(EveningLedger):
    @staticmethod
    def _path(day):
        return "/contents/hot-news/" + date.fromisoformat(day).isoformat() + ".json"


class FreshRunLedger(HotLedger):
    def __init__(self, token, run_id):
        super().__init__(token)
        self.run_id = run_id

    def read(self, day):
        import base64
        response = self._request("GET", self._path(day), allowed=(200, 404), params={"ref": self.branch})
        if response.status_code == 404:
            return None, None
        data = response.json()
        record = json.loads(base64.b64decode(data["content"]))
        if (record.get("one_button_run_id") != self.run_id
                or record.get("state") not in {"publishing", "published", "deferred", "not_published"}):
            raise RuntimeError("Invalid Fresh Hot receipt owner")
        date.fromisoformat(record["date"])
        return (record, data["sha"]) if record["date"] == day else (None, None)

    def write(self, record, sha=None):
        if record.get("one_button_run_id") != self.run_id:
            raise RuntimeError("Fresh Hot receipt belongs to another run")
        return super().write(record, sha)

    def _path(self, day):
        from tools.fresh_hot_send import RunSend
        date.fromisoformat(day)
        return RunSend.receipt_path(self.run_id)


class TechBackupLedger(EveningLedger):
    @staticmethod
    def _path(day):
        # A fallback fills the Origins slot, not an additional fourth post.
        return HistoryLedger._path(day)


def ledger_for(edition, token, *, slot="news"):
    from tools.reel_formats import EDITIONS
    if edition not in EDITIONS:
        raise ValueError("Unknown reel edition")
    if slot_for(edition, slot) == "hot":
        from tools.fresh_hot_send import active_run
        run = active_run()
        return FreshRunLedger(token, run) if run else HotLedger(token)
    if edition == "tech_backup":
        return TechBackupLedger(token)
    return TechFilesLedger(token) if edition == "tech_files" else EveningLedger(token)


def require_incident_preflight(token, candidate, *, fresh_hot=False):
    """Translate a policy hold into the sender's stable, no-send result."""
    from tools.dec23_unknown_fence import FenceBlocked, require_preflight
    from tools.manual_reel import Held

    try:
        # Fresh Hot keeps the incident's story ban without inheriting the
        # old sender's broader reservation hold.
        if fresh_hot:
            return require_preflight(token, candidate=candidate, active=False)
        return require_preflight(token, candidate=candidate)
    except FenceBlocked as exc:
        raise Held(str(exc).split(":", 1)[0]) from None


def publication_guard(day, pilot=False, *, now=None, edition="after_close", replay=False, queue_record=None,
                      forced=False, slot="news", manual=False):
    from tools.reel_formats import EDITIONS
    if edition not in EDITIONS:
        raise ValueError("Unknown reel edition")
    slot = slot_for(edition, slot)
    now = now or datetime.now(TZ)
    if manual:
        from tools.manual_reel import require_date
        if pilot or replay or queue_record or slot not in {"hot", "news", "tech_files"}:
            raise ValueError("Manual Reels require a current standard edition")
        return require_date(day, edition, now)
    if queue_record:
        from tools.reel_delivery_policy import DeliveryExpired, stale_news
        if stale_news(queue_record, now):
            raise DeliveryExpired("stale_news " + queue_record.get("id", day))
        if queue_record.get("date") == day and queue_record.get("slot") == slot and queue_record.get("state") == "queued":
            return  # Window/pacing remain enforced at the actual publication boundary.
    if replay:
        age = (now.astimezone(TZ).date() - date.fromisoformat(day)).days
        if pilot or not (1 <= age <= 2 or queue_record and queue_record.get("date") == day and age >= 1):
            raise ValueError("Explicit catch-ups require an original date from the previous two days")
        return
    if pilot:
        if day != APPROVED_PILOT_DAY:
            raise ValueError("Only the explicitly approved September 29 pilot may use an archived session")
        return
    from tools.publishing_window import START, slot_time
    if slot not in NEWS_SLOTS:
        earliest = slot_time(slot)
    else:
        earliest = START if forced else slot_time(slot) if slot == "hot" else time(16)
    if date.fromisoformat(day) != now.astimezone(TZ).date() or now.astimezone(TZ).time() < earliest:
        raise ValueError("Live briefings require today's completed Eastern session")


def save_upload(files, folder, *, fields=None):
    fields = FILES if fields is None else fields
    if set(files) != set(fields) or any(len(files.getlist(k)) != 1 for k in fields):
        raise ValueError("Upload requires exactly one of each fixed artifact field")
    for field, (filename, limit) in fields.items():
        size = 0
        with (folder / filename).open("wb") as output:
            while chunk := files[field].stream.read(262144):
                size += len(chunk)
                if size > limit:
                    raise ValueError("Artifact exceeds size limit")
                output.write(chunk)
        if not size:
            raise ValueError("Empty artifact")


def carried_now(queued, real_now):
    from tools.reel_delivery_policy import NEWS_FRESHNESS_CARRY
    try:
        if not isinstance(queued, dict) or queued.get('state') != 'queued' or queued.get('slot') not in NEWS_SLOTS:
            return real_now
        stamp = datetime.fromisoformat(queued['gated_at'])
        if stamp.utcoffset() is not None and timedelta(0) <= real_now - stamp <= NEWS_FRESHNESS_CARRY:
            return stamp
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return real_now


def validate_queued_source(source, day, queued, *, now=None):
    real_now = now or datetime.now(timezone.utc)
    try:
        published = datetime.fromisoformat(source['published_at'])
        if published.utcoffset() is None or published > real_now:
            raise ValueError('Current report is stale or from the future')
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Current report is stale or from the future') from exc
    return validate_source(source, day, now=carried_now(queued, real_now))


def validate_artifact(folder, day, *, pilot=False, edition=None, replay=False, queued=None, slot="news",
                      hot_format=None, files_format=None):
    if files_format is not None:
        from tools import files_white
        if (not files_white.receiver_enabled() or files_format != files_white.FORMAT or edition != "tech_files"
                or slot != "news" or pilot or replay or queued is None or hot_format is not None):
            raise ValueError("White Files requires its enabled Tech Files queue route")
        return files_white.validate(folder, day, now=datetime.now(TZ), queued=queued)
    if queued and queued.get("format"):
        raise ValueError("White Files queue requires the exact White export")
    if hot_format is not None:
        from tools import hot_white_canary as hot
        if (not hot.enabled() or hot_format != hot.FORMAT or slot != "hot" or edition != "daily_news"
                or pilot or replay or queued is not None):
            raise ValueError("Hot white artifact validation is disabled or invalid for this request")
        return hot.validate(folder, day, now=hot.current_time())

    from PIL import Image
    from tools.video_briefing import verify_media
    from tools.reel_credits import require_end_card
    for filename, limit in FILES.values():
        path = folder / filename
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Missing/oversized artifact: " + filename)
    script = json.loads((folder / "script.json").read_text())
    if script.get("hot_format") or script.get("files_white_format"):
        raise ValueError("White artifacts require their guarded receiver format")
    if script.get("slot", "news") != slot:
        raise ValueError("Artifact belongs to another daily reel slot")
    slot_for(script.get("edition", "after_close"), slot)
    if script.get("date") != day or script.get("version") != VERSION or script.get("pilot") is not pilot:
        raise ValueError("Script session/version/pilot mismatch")
    if script.get("replay", False) is not replay:
        raise ValueError("Catch-up must be explicitly requested and match the artifact")
    sources = script.get("sources", [])
    corrected = queued.get("corrected_export") if isinstance(queued, dict) else None
    if not (isinstance(queued, dict) and queued.get('date') == day
            and isinstance(queued.get('script'), dict)
            and queued['script'].get('sources') == sources and not pilot):
        queued = None
    from tools import manual_reel
    for source in sources:
        if replay:
            from tools.reel_replay import validate_replay_source
            validate_replay_source(source, day)
        else:
            if queued:
                validate_queued_source(source, day, queued)
            else:
                source_options = {"manual": True} if script.get("manual_reel") else {}
                if (script.get("fresh_hot_source_window") == manual_reel.YESTERDAY_FALLBACK
                        and script.get("one_button_hot") == "white_meme_hot_v1" and slot == "hot"):
                    source_options["allow_previous_day"] = True
                validate_source(source, day, **source_options)
    validated = validate_draft(script, sources, day, slot=slot)
    if edition is not None and validated["edition"] != edition:
        raise ValueError("Artifact belongs to another daily reel slot")
    if validated["narration"] != script.get("narration"):
        raise ValueError("Script narration differs from approved scenes")
    review = script.get("fact_review", {})
    if not all(review.get(k) is True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")) or review.get("issues"):
        raise ValueError("Missing successful editorial review")
    quality = json.loads((folder / "video_quality.json").read_text())
    if script.get("fresh_hot_engine") == "v3":
        from tools.fresh_hot_v3 import validate_export

        return validate_export(folder, script=script, quality=quality)
    from tools.tech_history_branding import BODY_LAYOUT
    from tools import hot_editorial, white_story
    presentation = script.get("presentation")
    white = presentation == white_story.FORMAT
    if white and not script.get("white_story_meme"):
        from tools.white_story_meme import fail
        fail("missing_bound_meme_plan")
    if presentation is not None and (not white or pilot
            or not white_story.eligible(slot_for(script["edition"], slot), script["edition"])
            or script.get("delivery_queue_id") != f'{day}-{slot_for(script["edition"], slot)}'):
        raise ValueError("Artifact carries an invalid scheduled White presentation")
    from tools.scheduled_photo_card import PHOTO_FIELD, planned as planned_photo_card
    photo_card = planned_photo_card(script)
    photo_sidecar = folder / PHOTO_FIELD["cover_photo"][0]
    if photo_card and (not photo_sidecar.is_file() or photo_sidecar.is_symlink()):
        raise ValueError("Rotating photo-card requires its reviewed cover frame")
    if queued and any(queued["script"].get(key) != script.get(key) for key in (
            "presentation", "rotating_photo_card", "white_story_meme_hold")):
        raise ValueError("Queued episode cannot change presentation, cover color or meme timing")
    if queued and white and slot_for(script["edition"], slot) == "origins":
        from tools.tech_history_artifact import require_queued_export
        require_queued_export(folder, queued, quality)
    if quality.get("body_layout") != (white_story.FORMAT if white else BODY_LAYOUT):
        raise ValueError("Artifact must use the shared captions-only Reel layout")
    if replay and quality.get("cover_date") != day:
        raise ValueError("Catch-up cover must display the original editorial date")
    if quality.get("version") != VERSION or quality.get("passed") is not True:
        raise ValueError("Missing successful quality report")
    visuals = quality.get("scene_visuals", [])
    from tools.evening_render import cut_scene_plan, footage_cuts
    from tools.manual_reel_still import KIND
    from tools.source_explainer_card import KIND as EXPLAINER_CARD_KIND
    one_button_hot = script.get("one_button_hot") == white_story.HOT_MEME
    kinds = {"video", KIND} if white and script.get("manual_reel") else {"video"}
    if one_button_hot:
        kinds.add(EXPLAINER_CARD_KIND)
    cuts = footage_cuts(script)
    if not isinstance(visuals, list) or len(visuals) != len(cuts):
        raise ValueError("Every narrated scene requires licensed moving video")
    hot_editorial.require_number_cards(script, visuals)
    from tools.tech_video_review import known_subject_mismatch
    for (index, scene, covered), asset in zip(cuts, visuals):
        if asset.get("scene") != index or asset.get("kind") not in kinds:
            raise ValueError("Every narrated scene requires licensed moving video")
        _, contract = cut_scene_plan(script, index, scene, covered)
        if asset.get("kind") == EXPLAINER_CARD_KIND:
            if not one_button_hot:
                raise ValueError("Source explainer cards are limited to the Hot fallback")
            from tools.source_explainer_card import validate as validate_explainer_card
            validate_explainer_card(contract, sources, asset, index,
                                    path=folder / f"source_explainer_{index}.png")
            continue
        if not all(asset.get(k) for k in ("stock_url", "stock_author", "stock_license", "stock_license_url")):
            raise ValueError("Every narrated scene requires licensed moving video")
        if known_subject_mismatch(contract, asset):
            raise ValueError("Known wrong footage cannot satisfy the narrated subject")
    for field, filename in [("sha256", "evening-briefing.mp4"), ("script_sha256", "script.json"),
                            ("cover_sha256", "reel_cover.jpg"), ("caption_sha256", "caption.txt")]:
        if quality.get(field) != digest(folder / filename):
            raise ValueError("Artifact digest mismatch: " + filename)
    if corrected is not None:
        if not queued or not white or story_claims.artifact_binding(folder) != corrected.get("binding"):
            raise ValueError("Corrected White export differs from its bound queue checkpoint")
    caption = (folder / "caption.txt").read_text()
    if caption != build_caption(script) or len(caption) > 2200:
        raise ValueError("Caption does not match reviewed script")
    video, cover = folder / "evening-briefing.mp4", folder / "reel_cover.jpg"
    require_end_card(video, quality.get("source_end_card"), allow_white=white)
    if any(not any(s["url"] in line for line in quality["source_end_card"]["sources"]) for s in sources):
        raise ValueError("End card missing an editorial source")
    end_card = quality["source_end_card"]
    for filename, expected in [("source_end_card.png", end_card.get("card_sha256")),
                               ("series_end_card.png", end_card["card_sha256"] if white else end_card.get("series_card", {}).get("card_sha256"))]:
        card = folder / filename
        if digest(card) != expected:
            raise ValueError("Artifact card digest mismatch: " + filename)
        with Image.open(card) as image:
            if image.format != "PNG" or image.size != (1080, 1920):
                raise ValueError("Cards must be 1080x1920 PNGs")
            image.verify()
    with Image.open(cover) as image:
        expected_size = (1080, 1350) if script.get("brand_v4") else (1080, 1920)
        if image.format != "JPEG" or image.size != expected_size:
            raise ValueError("Invalid portrait photo cover")
        image.verify()
    from tools.prepublish_qa import check_reel
    qa = check_reel(folder, quality=quality, script=script)
    if white:
        quality["white_caption_verification"] = qa["white_caption_verification"]
        quality["white_story_meme"] = qa["white_story_meme"]
        quality["footage_metadata_reviews"] = qa["footage_metadata_reviews"]
    measured = verify_media(video, shutil.which("ffmpeg"), shutil.which("ffprobe"),
                            end_card=quality.get("source_end_card"), allow_white=white)
    from tools.reel_runtime import require_reel_runtime
    from tools.reel_formats import series_for
    if end_card["white_follow" if white else "series_card"].get("series") != series_for(script):
        raise ValueError("Series ending must match the script lane")
    require_reel_runtime(measured["duration"], measured.get("narration_duration", measured["duration"]))
    return {"video": str(video), "cover": str(cover), "caption": caption, "script": script, "quality": quality}


def reconcile(day, token, *, edition="after_close", slot="news"):
    ledger = ledger_for(edition, token, **({"slot": slot} if slot == "hot" else {}))
    previous, sha = ledger.read(day)
    if not previous:
        return None
    if previous["state"] == "deferred":
        return None
    if previous.get("incident_fence", {}).get("disposition") == "owner_reconciled_no_send":
        from tools.dec23_unknown_fence import read_only_late_receipt_preview

        return read_only_late_receipt_preview(token)
    recovered = previous["state"] == "publishing"
    if recovered:
        # Keep the known Dec 23 attempt out of the legacy caption lookup and
        # independent receipt/cover writes. A positive late receipt needs the
        # separate atomic reconciliation path before this guard can be released.
        from tools.dec23_unknown_fence import (enabled as fence_enabled, read_only_late_receipt_preview,
                                               require_preflight, same_development)

        if fence_enabled() and same_development(previous):
            return read_only_late_receipt_preview(token)

        if previous.get("fresh_hot_delivery") is True:
            require_incident_preflight(token, previous, fresh_hot=True)
        else:
            require_preflight(token, candidate=previous, mode="private",
                              persisted_incident=previous.get("incident_fence"))
    claimed_slot = slot_for(edition, slot)
    # A pilot intent must be reconciled through its shared claim even when
    # the unrelated legacy deployment default is off.
    pilot_intent = (claimed_slot == "hot" and edition == "daily_news"
                    and bool(previous.get("one_button_run_id")))
    claimed = pilot_intent or story_claims.enabled(claimed_slot)
    if claimed:
        # A legacy durable receipt can safely remain read-only. An unresolved
        # legacy intent needs independent reconciliation before cutover.
        if not previous.get("story_claim"):
            if previous["state"] != "published" or not previous.get("instagram_reel_media_id"):
                raise story_claims.ClaimBlocked("Uncertain legacy News publication intent")
        elif previous["state"] == "publishing":
            binding = previous.get("story_artifact")
            if not binding:
                raise story_claims.ClaimBlocked("News intent lacks its artifact binding")
            row = story_claims.store(token).check(previous["story_claim"], day, claimed_slot, binding=binding)
            if row["state"] == "bound":
                return None  # The provider was never authorized for this intent.
            if row["state"] != "sending":
                raise story_claims.ClaimBlocked("News intent has unknown send authority")
    if previous["state"] == "publishing":
        if previous.get("caption_digest"):
            media_id = find_published(previous["marker"], caption_digest=previous["caption_digest"])
        else:
            if slot == "hot" or (slot_for(edition, slot) == "news" and ledger_for("daily_news", token, slot="hot").read(day)[0]):
                raise RuntimeError("News receipt is missing its caption identity; blind retry blocked")
            media_id = find_published(previous["marker"])
        if not media_id:
            raise RuntimeError("Previous publication is uncertain; blind retry blocked. Review Instagram first.")
        previous.update(state="published", instagram_reel_media_id=media_id)
        ledger.write(previous, sha)
    if previous.get("fresh_hot_manifest_sha256") and (recovered or not previous.get("instagram_reel_permalink")):
        confirm_fresh_hot_clock(ledger, day, token, previous)
    from tools.reel_cover_colors import confirm_automated
    confirm_automated(token, previous)
    if claimed and previous.get("story_claim"):
        finalize_claimed_receipt(ledger, day, claimed_slot, token)
    if claimed_slot == "tech_files" and previous.get("files_queue_id"):
        from tools.delivery_queue import acknowledge
        acknowledge(token, previous["files_queue_id"], previous.get("instagram_reel_media_id"))
    if previous.get("nautico_music") and not previous.get("instagram_reel_permalink"):
        from tools.instagram_graph import reel_permalink
        try:
            previous["instagram_reel_permalink"] = reel_permalink(previous["instagram_reel_media_id"])
        except (RuntimeError, ValueError, OSError):
            pass
    return {"ok": True, "skipped": True, "published": True, **previous}


def finalize_claimed_receipt(ledger, day, slot, token):
    """Repair the claim and queue from a reread of the durable receipt."""
    from tools.delivery_queue import acknowledge

    receipt, _ = ledger.read(day)
    if not receipt:
        raise story_claims.ClaimBlocked("Durable News receipt could not be read")
    options = {"fresh_hot": True} if receipt.get("fresh_hot_manifest_sha256") else {}
    story_claims.store(token, **options).finalize(day, slot, receipt, datetime.now(TZ))
    acknowledge(token, receipt.get("claim_queue_id"), receipt["instagram_reel_media_id"])


def confirm_fresh_hot_clock(ledger, day, token, receipt):
    from tools.reel_pacing import confirm

    saved, _ = ledger.read(day)
    if (not saved or saved.get("state") != "published" or saved != receipt
            or not saved.get("instagram_reel_media_id")):
        raise RuntimeError("Fresh Hot clock confirmation needs its durable positive receipt")
    from tools.fresh_hot_send import episode_key
    confirm(token, episode_key(day), saved["instagram_reel_media_id"],
            fresh_owner=saved["fresh_hot_manifest_sha256"])


def retire_fresh_hot_qa_rejection(ledger, sha, intent, token, claim, day, slot, reason):
    """Persist a proven pre-container QA failure before freeing its claim."""
    if not reason or intent.get("state") != "publishing" or not intent.get("fresh_hot_delivery"):
        raise ValueError("Only a Fresh Hot pre-publish QA rejection can be released")
    ledger.write({**intent, "state": "not_published", "qa_reason": reason,
                  "resolved_at": datetime.now(TZ).isoformat()}, sha)
    story_claims.store(token, fresh_hot=True).retire_unpublished(
        claim, day, slot, datetime.now(TZ), reason)


def publish(folder, day, token, *, pilot=False, youtube=False, slot="news", queue_id=None, manual=False,
            reviewed_pilot=None, signed_hot_before_provider=None, one_button_before_provider=None,
            fresh_hot=False, fresh_hot_manifest_sha256=None):
    saved = json.loads((folder / "script.json").read_text())
    from tools.dec23_unknown_fence import enabled as fence_enabled, read_only_late_receipt_preview, same_development

    if fresh_hot and (not callable(one_button_before_provider)
                      or not re.fullmatch(r"[0-9a-f]{64}", fresh_hot_manifest_sha256 or "")):
        raise ValueError("Fresh Hot requires the authenticated same-run sender")
    incident_options = {"fresh_hot": True} if fresh_hot else {}
    if not fresh_hot and fence_enabled() and same_development({"script": saved}):
        return read_only_late_receipt_preview(token)

    require_incident_preflight(token, {"script": saved}, **incident_options)
    from tools import manual_reel
    if reviewed_pilot is not None:
        from tools.one_reel_pilot import require_exact

        if not manual or slot != "hot" or pilot or youtube or queue_id or saved.get("edition") != "daily_news":
            raise ValueError("The one-send pilot only accepts its ordinary Hot preview")
        require_exact(folder, reviewed_pilot)
    signed_hot = signed_hot_before_provider is not None
    if signed_hot and (not callable(signed_hot_before_provider) or reviewed_pilot is not None
            or not manual or slot != "hot" or pilot or youtube or queue_id
            or saved.get("edition") != "daily_news" or saved.get("delivery_queue_id")
            or saved.get("hot_format") or saved.get("files_white_format") or saved.get("replay")):
        raise ValueError("The signed sender only accepts its ordinary Hot preview")
    one_button = one_button_before_provider is not None
    if one_button:
        from tools.white_story import HOT_MEME

        if (not callable(one_button_before_provider) or signed_hot or reviewed_pilot is not None
                or not manual or slot != "hot" or pilot or youtube or queue_id
                or saved.get("edition") != "daily_news" or saved.get("one_button_hot") != HOT_MEME
                or saved.get("hot_format") or saved.get("files_white_format") or saved.get("replay")):
            raise ValueError("Expected the same-run Hot News export")
    if bool(saved.get("one_button_hot")) != one_button:
        raise ValueError("One-button exports require their authenticated receiver")
    if bool(saved.get("manual_reel")) != manual or (manual and not manual_reel.enabled()
            and reviewed_pilot is None and not signed_hot and not one_button):
        raise ValueError("Manual White Story requires its authorized publication route")
    white = saved.get("hot_format")
    files_format = saved.get("files_white_format")
    if files_format is not None:
        from tools import files_white
        if (files_format != files_white.FORMAT or not files_white.receiver_enabled()
                or slot != "news" or saved.get("edition") != "tech_files" or queue_id != f"{day}-tech_files"
                or youtube or pilot or white):
            raise ValueError("White Files delivery requires its explicit enabled queue route")
        files_binding = files_white.verify_binding(folder)
    if white:
        from tools import hot_white_canary as hot

        hot.require_delivery()
        if slot != "hot" or not queue_id or youtube or pilot or not hot.delivery_enabled():
            raise ValueError("Hot white requires its enabled, exact queue delivery route")
    from tools.brand_current import require_approved_for_publish
    require_approved_for_publish(saved.get("brand_v4"))
    edition, replay = saved.get("edition", "after_close"), saved.get("replay", False)
    news_slot = slot
    slot = slot_for(edition, news_slot)
    if saved.get("slot", "news") != news_slot:
        raise ValueError("Artifact belongs to another daily reel slot")
    slot_options = {"slot": news_slot} if news_slot == "hot" else {}
    from tools.delivery_queue import request as queued_request, defer, acknowledge
    claimed = one_button or story_claims.enabled(slot)
    if claimed and queue_id and saved.get("delivery_queue_id") not in (None, queue_id):
        raise story_claims.ClaimBlocked("News upload names two different queue entries")
    queue_key = None if manual else (queue_id if claimed or files_format else None) or saved.get("delivery_queue_id")
    if files_format:
        files_ledger = ledger_for(edition, token)
        prior, _ = files_ledger.read(day)
        if prior and (prior.get("files_binding") != files_binding or prior.get("files_queue_id") != queue_key):
            raise ValueError("Existing Tech Files intent belongs to another export")
        if prior and prior["state"] == "published":
            return reconcile(day, token, edition=edition)
    ledger = ledger_for(edition, token, **slot_options) if claimed else None
    if claimed:
        prior, _ = ledger.read(day)
        if prior and prior.get("story_claim") and (
                prior.get("story_artifact") != story_claims.artifact_binding(folder)
                or (prior.get("claim_queue_id") != queue_key
                    and not (prior["state"] == "deferred" and prior.get("no_send_id") and queue_key is None))):
            raise story_claims.ClaimBlocked("Prior News intent belongs to a different artifact or queue")
        if prior and prior["state"] == "published":
            if reviewed_pilot is not None or signed_hot or one_button:
                raise manual_reel.Held("pilot_legacy_hot_intent_or_receipt_exists")
            return reconcile(day, token, edition=edition, **slot_options)
    queued = queued_request(token, queue_key) if queue_key else None
    if slot == "tech_files" and (queued or {}).get("format") != files_format:
        raise ValueError("Tech Files artifact and queue format differ")
    if queued and (queued["date"] != day or queued["slot"] != slot or queued["script"].get("sources") != saved.get("sources")):
        raise ValueError("Queued episode reporting/date mismatch")
    publication_guard(day, pilot, edition=edition, replay=replay, queue_record=queued, manual=manual, **slot_options)
    existing = reconcile(day, token, edition=edition, **slot_options)
    if existing:
        if reviewed_pilot is not None or signed_hot or one_button:
            raise manual_reel.Held("pilot_legacy_hot_intent_or_receipt_exists")
        return existing
    if not os.getenv("IG_GRAPH_ACCESS_TOKEN") or not os.getenv("IG_GRAPH_USER_ID"):
        raise RuntimeError("Instagram credentials missing")
    gate_now = datetime.now(timezone.utc)
    if white:
        artifact = validate_artifact(folder, day, edition=edition, hot_format=white, **slot_options)
        hot.receiver_approval(folder, artifact, day, hot.current_time(), queued)
    elif files_format:
        artifact = validate_artifact(folder, day, edition=edition, queued=queued, files_format=files_format)
    else:
        artifact = validate_artifact(folder, day, pilot=pilot, replay=replay, queued=queued, **slot_options)
    if manual:
        from tools.reel_pacing import ready_at

        manual_reel.require_format(artifact, publish=True)
        if slot in NEWS_SLOTS and not claimed:
            raise ValueError("Manual News requires shared story claims on the receiver")
        receipts = manual_reel.ledger_preflight(token, day, slot, **incident_options)
        now = datetime.now(TZ)
        # The authenticated Fresh Hot sender follows the owner's individual dispatches.
        # Keep the ordinary/manual pilot cap and all shared duplicate checks.
        manual_reel.check_account(now, saved, durable=receipts, enforce_time=not one_button,
                                  enforce_cap=not fresh_hot)
        if not one_button and (due := ready_at(token, now=now, key=f"{day}-{slot}",
                                                 candidate={"script": artifact["script"]})):
            raise manual_reel.Held("minimum_publish_gap", due)
    from tools.reel_formats import marker_for
    candidate = {
        "script": artifact["script"],
        "marker": marker_for(day, edition, slot=news_slot),
        "caption_digest": hashlib.sha256(artifact["caption"].strip().encode()).hexdigest(),
        "video_sha256": artifact["quality"].get("sha256"),
        "cover_sha256": artifact["quality"].get("cover_sha256"),
    }
    require_incident_preflight(token, candidate, **incident_options)
    if slot in NEWS_SLOTS:
        from tools.daily_news_sources import repeated_story
        peer_slot = "news" if slot == "hot" else "hot"
        peer = ledger_for("daily_news", token, **({"slot": peer_slot} if peer_slot == "hot" else {})).read(day)[0]
        if peer and peer.get("state") in {"publishing", "published"} and any(
                repeated_story(source, [peer]) for source in saved["sources"]):
            raise ValueError("The other News slot already covered this development")
    claim, binding, claim_options = None, None, {}
    if claimed:
        claim_store_options = {"fresh_hot": True} if fresh_hot else {}
        claim, binding = story_claims.prepare_artifact(token, day, slot, folder, artifact["script"],
                                                       datetime.now(TZ), queued=queued, **claim_store_options)
        claim_options["story_claim"] = claim
        if white:
            claim_options["hot_approval"] = queued["hot_approval"]
    if files_format:
        claim_options["files_binding"] = files_binding
    if manual and not one_button:
        if due := ready_at(token, key=f"{day}-{slot}", reserve=True, candidate=candidate):
            raise manual_reel.Held("minimum_publish_gap", due)
    elif not manual:
        deferred = defer(folder, slot, day, token, reserve=True, gated_at=gate_now, **claim_options)
        if deferred:
            return deferred
    publication_guard(day, pilot, edition=edition, replay=replay, queue_record=queued, manual=manual, **slot_options)
    ledger = ledger or ledger_for(edition, token, **slot_options)
    from tools.reel_formats import marker_for
    intent = {"date": day, "edition": edition, "state": "publishing", "marker": marker_for(day, edition, slot=slot if manual else "news"),
              "title": artifact["script"]["title"], "narration": artifact["script"]["narration"],
              "editorial_sources": [source["url"] for source in artifact["script"]["sources"]],
              "pilot": pilot, "replay": replay, "created_at": datetime.now(TZ).isoformat(),
              "replay_source_run": artifact["script"].get("replay_source_run"),
              "creative_experiment": artifact["script"].get("creative_experiment"),
              "video_sha256": artifact["quality"]["sha256"],
              "visual_assets": artifact["quality"].get("visual_assets", [])}
    if files_format:
        intent.update(files_binding=files_binding, files_queue_id=queue_key)
    if reviewed_pilot is not None:
        intent["pilot_preview_run_id"] = reviewed_pilot
    if signed_hot:
        intent["signed_hot_preview_run_id"] = artifact["quality"]["render_run_id"]
    if one_button:
        intent.update(one_button_run_id=artifact["quality"]["render_run_id"],
                      white_meme_art=artifact["script"]["white_story_meme"]["art"])
    if fresh_hot:
        intent["fresh_hot_delivery"] = True
        intent["fresh_hot_manifest_sha256"] = fresh_hot_manifest_sha256
    if manual:
        from tools.manual_reel_stage import binding as review_binding
        from tools.reel_pacing import require_reservation as require_pacing_reservation

        render_run = artifact["quality"].get("render_run_id")
        intent.update(nautico_music=artifact["script"]["nautico_music"],
                      review_files=review_binding(folder, day, slot, render_run)["files"])
    if slot in NEWS_SLOTS or files_format or manual:
        caption_for_receipt = artifact["caption"]
        if (claimed or files_format or manual) and not one_button:
            from tools.instagram_tags import prepare_instagram_caption
            caption_for_receipt = prepare_instagram_caption(caption_for_receipt)[:2200]
        intent["caption_digest"] = hashlib.sha256(caption_for_receipt.strip().encode()).hexdigest()
    prior_intent, prior_sha = ledger.read(day)
    if (signed_hot or one_button) and prior_intent is not None:
        raise manual_reel.Held("pilot_legacy_hot_intent_or_receipt_exists")
    if manual and prior_intent and prior_intent.get("review_files") != intent["review_files"]:
        raise manual_reel.Held("prior_intent_requires_its_exact_export")
    cover_binding = None
    photo_card = artifact["script"].get("rotating_photo_card")
    if (signed_hot or one_button) and photo_card is None:
        raise ValueError("Signed Hot requires its verified separate cover")
    if photo_card is not None:
        from tools.reel_cover_colors import ColorHistory, FreshHotColors, reserve
        if not one_button and os.getenv("IG_VIDEO_UPLOAD_MODE", "url") == "resumable":
            raise ValueError("Rotating photo-card requires separate cover upload")
        from tools.fresh_hot_send import episode_key
        cover_binding = {"key": episode_key(day) if fresh_hot else f"{day}-{slot}", "color": photo_card["color"],
                         "cover_sha256": artifact["quality"]["cover_sha256"]}
        cover_store = FreshHotColors(token) if fresh_hot else ColorHistory(token)
        reserve(cover_store, **cover_binding)
        intent["rotating_cover"] = cover_binding
    if claimed:
        intent.update(story_claim=claim, story_artifact=binding, claim_queue_id=queue_key)
        if prior_intent and prior_intent["state"] == "publishing":
            if any(prior_intent.get(key) != intent.get(key) for key in (
                    "story_claim", "story_artifact", "claim_queue_id", "rotating_cover")):
                raise story_claims.ClaimBlocked("Concurrent News intent belongs to another claim")
            sha = prior_sha  # An exact unarmed intent can survive a lost ledger write acknowledgement.
        else:
            sha = ledger.write(intent, prior_sha if prior_intent and prior_intent["state"] == "deferred" else None)
    else:
        if files_format and prior_intent and (prior_intent["state"] != "deferred"
                or prior_intent.get("files_binding") != files_binding or prior_intent.get("files_queue_id") != queue_key):
            raise ValueError("Tech Files queue cannot inherit an existing delivery intent")
        sha = ledger.write(intent, prior_sha if prior_intent and prior_intent["state"] == "deferred" else None)
    from tools.instagram_graph import publish_reel
    from tools.publishing_window import WindowClosedBeforePublish
    if claimed:
        if queue_key:
            current = queued_request(token, queue_key)
            if current["story_claim"] != claim:
                raise story_claims.ClaimBlocked("News queue changed before provider send")
            if white:
                hot.receiver_approval(folder, artifact, day, hot.current_time(), current)
        if story_claims.artifact_binding(folder) != binding:
            raise story_claims.ClaimBlocked("News artifact changed before provider send")
        send_id = story_claims.store(token, **claim_store_options).begin_send(claim, day, slot, binding, datetime.now(TZ),
                                                       queued=queued is not None, replay=replay)
    try:
        qa = {}
        def verify_incident_fence():
            require_incident_preflight(token, candidate, **incident_options)
            if fresh_hot:
                if story_claims.artifact_binding(folder) != binding:
                    raise story_claims.ClaimBlocked("Fresh Hot artifact changed before provider send")
                row = story_claims.store(token).check(claim, day, slot, binding=binding)
                if row["state"] != "sending" or row.get("send_id") != send_id:
                    raise story_claims.ClaimBlocked("Fresh Hot no longer owns the provider send")
                one_button_before_provider(intent)

        qa["before_provider_send"] = verify_incident_fence
        if white:
            def verify_hot_send():
                now = hot.current_time()
                hot.receiver_approval(folder, artifact, day, now, queued_request(token, queue_key))
                if story_claims.artifact_binding(folder) != binding:
                    raise story_claims.ClaimBlocked("White Hot bytes changed before provider send")
                row = story_claims.store(token).check(claim, day, slot, binding=binding)
                if row["state"] != "sending" or row.get("send_id") != send_id:
                    raise story_claims.ClaimBlocked("White Hot no longer owns the provider send")

            qa = {"qa": "hot_white", "hot_send": verify_hot_send}
        elif files_format:
            def verify_files_send():
                if not files_white.receiver_enabled() or files_white.verify_binding(folder) != files_binding:
                    raise ValueError("White Files bytes changed before provider send")
                files_white.verify_queue(queued_request(token, queue_key), day, datetime.now(TZ),
                                         files_binding, artifact["script"])
                current, current_sha = ledger.read(day)
                if current_sha != sha or current != intent:
                    raise ValueError("White Files no longer owns the publication intent")
                return artifact

            qa = {"qa": "files_white", "files_send": verify_files_send}
        if cover_binding:
            from tools.reel_cover_colors import require_reservation

            def verify_cover_send():
                if manual:
                    if not one_button:
                        from tools.publishing_window import require_window
                        require_window()
                        manual_reel.require_date(day, edition)
                        require_pacing_reservation(token, f"{day}-{slot}")
                    if review_binding(folder, day, slot, render_run)["files"] != intent["review_files"]:
                        raise ValueError("Exact Reel export changed before provider send")
                if reviewed_pilot is not None:
                    require_exact(folder, reviewed_pilot)
                if digest(Path(artifact["cover"])) != cover_binding["cover_sha256"]:
                    raise ValueError("Reviewed rotating cover changed before publish")
                require_reservation(cover_store, **cover_binding)
                if signed_hot:
                    signed_hot_before_provider()
                if one_button and not fresh_hot:
                    # Re-read the authoritative Dec 23 incident at the last
                    # provider boundary. The older queue/history rows scanned
                    # above are not this candidate and cannot supply authority.
                    require_incident_preflight(token, candidate, **incident_options)
                    row = story_claims.store(token).check(claim, day, slot, binding=binding)
                    if row["state"] != "sending" or row.get("send_id") != send_id:
                        raise story_claims.ClaimBlocked("Hot News no longer owns the provider send")
                    one_button_before_provider()

            qa.update(require_separate_cover=True, verify_cover_send=verify_cover_send)
        if one_button:
            qa["exact_caption"] = True
        if fresh_hot:
            from tools import hot_editorial
            qa["allow_outside_window"] = True
            if hot_editorial.active(artifact["script"]):
                # Meta requires self-disclosure for realistic synthetic narration.
                qa["ai_disclosure"] = True
        posted = publish_reel(artifact["video"], artifact["caption"], str(folder), cover_path=artifact["cover"], **qa)
    except QARejected as exc:
        if not fresh_hot:
            raise
        reason = str(exc)
        if not reason:
            raise RuntimeError("Fresh Hot QA rejection lacks a reason") from exc
        # check_reel rejects before publish_reel creates any Meta container.
        # Write the no-send receipt first; an uncertain write leaves the armed
        # claim blocking until the exact outcome is reconciled.
        retire_fresh_hot_qa_rejection(ledger, sha, intent, token, claim, day, slot, reason)
        raise manual_reel.Held(reason) from None
    except WindowClosedBeforePublish:
        if fresh_hot:
            # The scoped record and clock stay consumed. No retries, and
            # deliberately retain all evidence of the stopped attempt.
            from tools.publishing_window import next_window
            raise manual_reel.Held("outside_publishing_window", next_window()) from None
        if cover_binding:
            from tools.reel_cover_colors import release_no_send
            release_no_send(cover_store, **cover_binding)
        if manual:
            from tools.publishing_window import next_window
            record = {**intent, "state": "deferred"}
            if claimed:
                record["no_send_id"] = send_id
            ledger.write(record, sha)
            if claimed:
                story_claims.store(token).no_send(claim, day, slot, send_id, datetime.now(TZ))
            raise manual_reel.Held("outside_publishing_window", next_window()) from None
        if claimed:
            target = f"{day}-{slot}"
            # Persist positive no-send evidence before reopening the claim.
            # A resume can recover the same transition after a lost response.
            ledger.write({**intent, "state": "deferred", "queue_id": target,
                          "claim_queue_id": target, "no_send_id": send_id}, sha)
            story_claims.store(token).no_send(claim, day, slot, send_id, datetime.now(TZ))
            return defer(folder, slot, day, token, gated_at=gate_now, enqueue=True, **claim_options)
        if files_format:
            ledger.write({**intent, "state": "deferred", "queue_id": queue_key}, sha)
            return defer(folder, slot, day, token, gated_at=gate_now, **claim_options)
        deferred = defer(folder, slot, day, token, gated_at=gate_now)
        ledger.write({**intent, "state": "deferred", "queue_id": deferred["queue_id"]}, sha)
        return deferred
    media_id = posted.get("instagram_reel_media_id")
    if not media_id:
        raise RuntimeError("No Instagram media ID returned; durable intent retained")
    result = {**intent, **posted, "state": "published", "ok": True, "published": True,
              "published_at": datetime.now(TZ).isoformat()}
    sha = ledger.write(result, sha)
    if fresh_hot:
        confirm_fresh_hot_clock(ledger, day, token, result)
    from tools.reel_cover_colors import confirm_automated
    confirm_automated(token, result)  # Durable receipt first; reconcile can repair a lost update.
    if not one_button:
        from tools.reel_pacing import confirm
        confirm(token, f"{day}-{slot}", media_id)
    if claimed:
        finalize_claimed_receipt(ledger, day, slot, token)
    else:
        acknowledge(token, queue_key, media_id)
    if manual:
        # Resolve the permalink only after persisting the positive receipt.
        from tools.instagram_graph import reel_permalink
        try:
            result["instagram_reel_permalink"] = reel_permalink(media_id)
        except (RuntimeError, ValueError, OSError):
            pass  # Receipt exists and can be enriched through reconciliation.
        else:
            ledger.write(result, sha)
    if youtube:
        from tools.youtube_daily import youtube_credentials_configured, upload_youtube_video
        if youtube_credentials_configured():
            script = artifact["script"]
            try:
                result.update(upload_youtube_video(Path(artifact["video"]), {**script,
                    "description": artifact["caption"] + "\n\n" + "\n".join(artifact["quality"]["source_end_card"]["entries"]),
                    "tags": ["Cronisphere", "Markets", "Finance", "Shorts"]}))
            except Exception as exc:
                result["youtube_error"] = type(exc).__name__ + ": upload failed; Instagram already published"
        else:
            result["youtube_error"] = "YouTube credentials missing; Instagram already published"
        ledger.write(result, sha)
    return result
