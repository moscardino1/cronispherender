"""CI orchestration: collect, review, render, validate on Render, publish once."""
import json
import os
import re
import time
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
import shutil

import requests

from tools import story_claims
from tools.evening_sources import TZ, collect_reports
from tools.evening_script import VERSION, build_script, has_immediate_time_wording
from tools.evening_render import cache_narration, dump, render
from tools.evening_publish import ARTIFACT_VERSION, FILES, EveningLedger, publication_guard, validate_artifact
from tools.publishing_window import NEWS_SLOTS, slot_for, slot_time
from tools.reel_credits import require_white_follow_capability


def resume_script(folder, day, edition, *, replay=False, original_sources=None, queued=None, excluded_urls=(), slot=None):
    from tools.evening_script import validate_draft
    from tools.evening_sources import validate_source
    try:
        script = json.loads((folder / "script.json").read_text())
        if not queued and any(source.get("single_source") is True or source.get("forced") is True
                              for source in script["sources"]):
            return None
        if set(excluded_urls).intersection(source.get("url") for source in script["sources"]):
            return None
        if original_sources is not None and script.get("sources") != original_sources:
            return None
        if replay and original_sources is not None and script.get("replay", False) is False:
            # An explicitly selected, checksummed archive can retain its
            # approved speech. Only date-neutral copy is reusable as a catch-up;
            # the dated cover, caption and export are rendered/validated again.
            wording = " ".join(str(script.get(k, "")) for k in ("title", "narration", "caption", "question"))
            if has_immediate_time_wording(wording):
                return None
            script = {**script, "replay": True}
        saved = script.get("edition", "after_close")
        if (script.get("date") != day or script.get("version") != VERSION or script.get("replay", False) is not replay
                or (saved != edition and {saved, edition} != {"after_close", "daily_news"})):
            return None
        review = script.get("fact_review", {})
        if not all(review.get(k) is True for k in ("supported", "natural_spoken", "coherent", "visuals_relevant")) or review.get("issues") or review.get("narration_issues"):
            return None
        for source in script["sources"]:
            if replay:
                from tools.reel_replay import validate_replay_source
                validate_replay_source(source, day)
            else:
                from tools.evening_publish import validate_queued_source
                bound = queued if isinstance(queued, dict) and queued.get('date') == day and isinstance(queued.get('script'), dict) and queued['script'].get('sources') == script.get('sources') else None
                if bound:
                    validate_queued_source(source, day, bound)
                else:
                    validate_source(source, day)
        validated = validate_draft(script, script["sources"], day, slot=slot)
        if validated["narration"] != script["narration"]:
            return None
        return script
    except (OSError, ValueError, KeyError, TypeError):
        return None


def resume_reports(folder, day, edition, *, excluded_urls=()):
    """A packaging failure must not silently switch the story on the next run."""
    from tools.evening_sources import validate_source
    from tools.reel_formats import edition_for
    try:
        sources = json.loads((folder / "sources.json").read_text())
        if not isinstance(sources, list) or len(sources) < 2:
            return None
        if any(source.get("forced") is True for source in sources):
            return None
        saved = edition_for(sources)
        if saved != edition and {saved, edition} != {"after_close", "daily_news"}:
            return None
        if set(excluded_urls).intersection(source["url"] for source in sources):
            return None
        for source in sources:
            validate_source(source, day)
        if saved != "after_close":
            from tools.daily_news_sources import select_reports
            select_reports(sources)  # Revalidate the saved pair under current topic rules.
        return sources
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return None


def render_with_visual_recovery(script, folder, *, pilot=False, recent_assets=(), slot=None):
    """Revise an unfilmable plan once; provider outages retain the approved edit."""
    from tools.footage_diagnostics import CONCRETE_QUERY_RULE, revision_diagnostics
    from tools.tech_video_editor import digest
    from tools.tech_video_review import VisualPlanRejected
    source_digest = digest(script["sources"])
    marker = folder / "visual_revision.json"
    try:
        revision = json.loads(marker.read_text())
        if (not isinstance(revision, dict) or revision.get("date") != script["date"]
                or revision.get("sources_sha256") != source_digest):
            revision = None
    except (OSError, ValueError, TypeError):
        revision = None

    def revise(record):
        if script.get("delivery_queue_id"):
            raise RuntimeError("Queued narration is immutable; its footage plan cannot be replaced with a different story")
        print("Footage plan exhausted; making one source-grounded, reviewed revision.", flush=True)
        revised = build_script(script["sources"], script["date"], folder / "writing" / "visual-revision",
            replay=script.get("replay", False), slot=slot, correction=(
                "The previous real-video plan failed after alternate searches. Revise the explanation to use "
                "filmable physical subjects supported by these SAME reports. Keep uncertainty and attribution. "
                "Leave out the failed scene's unfilmable detail and use other supported material from the reports. "
                "Omit a detail if showing it requires an unavailable product/accessory, a private event or an "
                "unreleased feature. Never replace its footage with an unrelated object, a still or animation. "
                "Choose a concrete useful angle, not filler or a list of headlines. All evidence and factual "
                "review requirements still apply. " + CONCRETE_QUERY_RULE
                + " Give the failed scenes new concrete physical-noun queries. Previous plan and failure: "
                + json.dumps(record["failed_plan"])))
        for field in ("replay_source_run", "delivery_queue_id", "slot", "presentation"):
            if field in script:
                revised[field] = script[field]
        dump(folder / "script.json", revised)
        dump(marker, {**record, "state": "revised"})
        return render(revised, folder, pilot=pilot, recent_assets=recent_assets)

    if revision and revision.get("state") == "pending":
        return revise(revision)
    try:
        return render(script, folder, pilot=pilot, recent_assets=recent_assets)
    except VisualPlanRejected as exc:
        if revision:
            raise  # One editorial repair for these sources, including later runs.
        revision = {"date": script["date"], "state": "pending", "sources_sha256": source_digest,
                    "failed_plan": {"reason": str(exc)[:500], "scenes": script["scenes"],
                                    "footage_diagnostics": revision_diagnostics(folder, exc)}}
        dump(marker, revision)
        return revise(revision)



def prepare_white_story_opening(script, folder, *, slot, queued, allow_files_reselection, now,
                                previous_reel="", excluded_urls=(), recent_stories=(), recent_assets=()):
    from tools.white_opening_preflight import prepare_white_opening
    from tools.white_footage import FootageMetadataNoMatch

    def prepare(candidate):
        opened = prepare_white_opening(candidate, folder, slot=slot, queued=queued)
        if not allow_files_reselection or queued:
            return opened, None
        from tools.tech_files_footage import preflight, shorter_cut

        try:
            return opened, preflight(opened, folder, recent_assets=recent_assets)
        except FootageMetadataNoMatch as failure:
            trimmed = shorter_cut(opened, failure, folder, writer=build_script, previous_reel=previous_reel)
            trimmed = prepare_white_opening(trimmed, folder, slot=slot)
            return trimmed, preflight(trimmed, folder, recent_assets=recent_assets)

    try:
        return prepare(script)
    except FootageMetadataNoMatch as first_failure:
        if not allow_files_reselection or queued:
            raise
        from tools.daily_news_sources import collect_fresh_reports, repeated_story
        from tools.reel_editorial_retry import record_rejected_story, rejected_urls, require_story_retries, write_story

        day = script["date"]
        record_rejected_story(folder, day, script["sources"], f"visual: {first_failure}")
        try:
            require_story_retries(folder, day)
        except RuntimeError:
            raise first_failure from None
        # Use the normal source, fact-review and render path for exactly one
        # other development. A recap of the same event is not another story.
        rejected = set(excluded_urls) | rejected_urls(folder, day)
        history = [*recent_stories, {"title": script["title"], "narration": script["narration"],
                                    "editorial_sources": [source["url"] for source in script["sources"]]},
                   *({"title": source["title"]} for source in script["sources"])]
        sources = collect_fresh_reports(day, "tech_files", now=now, previous_reel=previous_reel,
                                         excluded_urls=rejected, recent_stories=history)
        if any(source["url"] in rejected or repeated_story(source, history) for source in sources):
            raise first_failure from None
        print("Tech Files footage plan could not be filmed; trying one different verified story.", flush=True)
        dump(folder / "sources.json", sources)
        candidate = write_story(build_script, sources, day, folder, previous_reel=previous_reel)
        candidate = {**candidate, "presentation": script["presentation"],
                     "delivery_queue_id": script["delivery_queue_id"]}
        if script.get("manual_reel"):
            candidate["manual_reel"] = script["manual_reel"]
        dump(folder / "script.json", candidate)
        try:
            return prepare(candidate)
        except FootageMetadataNoMatch as second_failure:
            record_rejected_story(folder, day, sources, f"visual: {second_failure}")
            raise


def wait_for_publication(base, headers, job_id, ledger, day, folder, *, slot="news"):
    for _ in range(36):
        time.sleep(15)
        try:
            options = {"params": {"slot": slot}} if slot == "hot" else {}
            response = requests.get(base + "/api/evening-briefing-status", headers=headers, timeout=(10, 30), **options)
            response.raise_for_status()
            status = response.json()
        except (requests.RequestException, ValueError):
            continue
        if status.get("job_id") != job_id:
            # Another edition may already occupy the shared status endpoint.
            # Its status cannot invalidate our durable publication receipt.
            confirmed, _ = ledger.read(day)
            if confirmed and confirmed.get("state") == "published" and confirmed.get("instagram_reel_media_id"):
                if headers.get("X-News-Story-Claims") and confirmed.get("story_claim"):
                    from tools.evening_publish import finalize_claimed_receipt
                    finalize_claimed_receipt(ledger, day, slot, headers["X-Content-History-Token"])
                from tools.reel_cover_colors import confirm_automated
                confirm_automated(headers.get("X-Content-History-Token", ""), confirmed)
                dump(folder / "publication.json", confirmed)
                return confirmed
            raise RuntimeError("Publisher restarted; reconcile the durable intent, never republish blindly")
        print("Evening publication: " + str(status.get("state")), flush=True)
        if status.get("state") == "failed":
            raise RuntimeError(status.get("error"))
        if status.get("state") == "completed":
            result = status.get("result") or {}
            if result.get("held"):
                return result
            if result.get("queued"):
                dump(folder / "delivery_queue.json", result)
                return result
            if not result.get("published") or not result.get("instagram_reel_media_id"):
                raise RuntimeError("Publisher completed without an Instagram media ID")
            dump(folder / "publication.json", result)
            return result
    raise RuntimeError("Publisher timed out; durable intent prevents blind retry")


PEER_LANES = (("tech_files", "news"), ("tech_backup", "news"), ("daily_news", "news"), ("daily_news", "hot"))


def published_peer_context(token, day, edition, *, slot="news"):
    """Retries can run out of slot order; exclude every already delivered peer."""
    from tools.evening_publish import ledger_for
    own = ("daily_news" if edition == "after_close" else edition, slot)
    records = [ledger_for(peer, token, **({"slot": peer_slot} if peer_slot == "hot" else {})).read(day)[0]
               for peer, peer_slot in PEER_LANES if (peer, peer_slot) != own]
    published = [r for r in records if r and r.get("state") == "published"]
    return (" ".join(r.get("narration", "") for r in published),
            [url for r in published for url in r.get("editorial_sources", [])])


def recent_story_context(token, day, edition, *, days=7, slot="news"):
    """Read recent durable receipts across the daily slots; history is best-effort."""
    from concurrent.futures import ThreadPoolExecutor
    from tools.evening_publish import ledger_for
    own = ("daily_news" if edition == "after_close" else edition, slot)
    target = date.fromisoformat(day)
    requests_to_make = [(peer, peer_slot, (target - timedelta(days=ago)).isoformat())
                        for ago in range(days + 1)
                        for peer, peer_slot in PEER_LANES
                        if ago or (peer, peer_slot) != own]
    def read(item):
        peer, peer_slot, stamp = item
        try:
            record, _ = ledger_for(peer, token, **({"slot": peer_slot} if peer_slot == "hot" else {})).read(stamp)
            return record if record and record.get("state") == "published" else None
        except (RuntimeError, ValueError, OSError) as exc:
            print(f"::warning::Could not read recent {peer} receipt for {stamp}: {type(exc).__name__}", flush=True)
            return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        return [record for record in pool.map(read, requests_to_make) if record]


def restore_queue_script(folder, queued, *, immutable=False):
    """Keep exact approved export bytes, including its dated catch-up metadata."""
    if immutable:
        # Existing claim binds original bytes. Restore with the media checkpoint,
        # then require the receiver to compare every byte before any send.
        if json.loads((folder / "script.json").read_text()) != queued["script"]:
            raise story_claims.ClaimBlocked("Queued News checkpoint does not match its reviewed script")
        return
    try:
        saved = json.loads((folder / "script.json").read_text())
        if (saved.get("delivery_queue_id") == queued["id"]
                and saved.get("date") == queued["date"]
                and saved.get("narration") == queued["script"].get("narration")
                and saved.get("sources") == queued["script"].get("sources")):
            return  # resume_script and validate_artifact still check every stage.
    except (OSError, ValueError, TypeError):
        pass
    dump(folder / "script.json", {**queued["script"], "delivery_queue_id": queued["id"]})


def upload_artifact(base, headers, params, ledger, folder, *, transport=None):
    """Wait cheaply for the shared publisher; reconcile ambiguous HTTP outcomes."""
    day, publish = params["date"], params["publish"] == "true"
    slot_options = {"slot": params["slot"]} if params.get("slot") == "hot" else {}
    cover_transport, meme_hold = None, None
    if transport is None and (folder / "script.json").exists():
        from tools.scheduled_photo_card import PHOTO_FIELD, planned as planned_photo_card
        saved = json.loads((folder / "script.json").read_text())
        meme_hold = saved.get("white_story_meme_hold")
        if planned_photo_card(saved):
            from tools.reel_cover_colors import VERSION as COVER_VERSION
            headers = {**headers, "X-Rotating-Photo-Card": COVER_VERSION}
            cover_transport = {**FILES, **PHOTO_FIELD}
    last_error = "Publisher busy"
    uploads = 0
    for attempt in range(24):
        if attempt:
            time.sleep(15)
        # A lost HTTP response is not proof that Instagram did not publish.
        previous = ledger.read(day)[0] if publish else None
        if previous and previous.get("state") == "published" and previous.get("instagram_reel_media_id"):
            if headers.get("X-News-Story-Claims") and previous.get("story_claim"):
                from tools.evening_publish import finalize_claimed_receipt
                finalize_claimed_receipt(ledger, day, params.get("slot", "news"), headers["X-Content-History-Token"])
            from tools.reel_cover_colors import confirm_automated
            confirm_automated(headers.get("X-Content-History-Token", ""), previous)
            dump(folder / "publication.json", previous)
            return previous
        try:
            options = {"params": {"slot": params["slot"]}} if transport is not None else {}
            capacity = requests.get(base + "/api/evening-briefing-capabilities", headers=headers,
                                    timeout=(10, 30), **options)
            capacity.raise_for_status()
            capabilities = capacity.json()
            busy = capabilities.get("publisher_busy")
            if cover_transport and capabilities.get("rotating_photo_card") != headers["X-Rotating-Photo-Card"]:
                raise RuntimeError("Receiver cannot validate separate rotating photo-card exports")
            if meme_hold and capabilities.get("white_story_meme_hold") != meme_hold:
                last_error = "Waiting for the receiver to support the extended meme hold"
                print(last_error + "; the exact export is retained.", flush=True)
                continue
            if transport is not None:
                if params["slot"] == "tech_files":
                    from tools.files_white import require_capability
                else:
                    from tools.hot_white_canary import require_capability
                require_capability(capabilities)
                quality = json.loads((folder / "video_quality.json").read_text())
                if (quality.get("source_end_card") or {}).get("white_follow"):
                    require_white_follow_capability(capabilities)
                from tools.white_spoken import require_capability as require_spoken
                saved = json.loads((folder / "script.json").read_text())
                if saved.get("white_spoken"):
                    require_spoken(capabilities, saved)
                from tools.white_motion import require_capability as require_motion
                require_motion(capabilities, saved)
            if headers.get("X-News-Story-Claims") and capabilities.get("news_story_claims") != story_claims.CAPABILITY:
                raise story_claims.ClaimBlocked("Receiver lacks the News story claim protocol")
            if busy is not False:
                # Missing capability also fails closed during a rolling deployment.
                last_error = "Publisher busy or availability not yet known"
                print(last_error + "; retaining the approved export.", flush=True)
                continue
            if (previous and previous.get("state") != "deferred"
                    and not (headers.get("X-News-Story-Claims") and
                             story_claims.unarmed_intent(headers["X-Content-History-Token"], previous, day, params.get("slot", "news")))):
                response = requests.post(base + "/api/evening-briefing-reconcile", headers=headers,
                    params={"date": day, "edition": params["edition"], **slot_options}, timeout=(10, 90))
                if response.status_code == 200 and response.json().get("instagram_reel_media_id"):
                    result = response.json()
                    dump(folder / "publication.json", result)
                    return result
                raise RuntimeError("Previous publication intent is uncertain; no artifact resubmitted")
            if uploads >= 3:
                break
            with ExitStack() as stack:
                files = {key: (name, stack.enter_context((folder / name).open("rb"))) for key, (name, _) in (transport or cover_transport or FILES).items()}
                uploads += 1
                response = requests.post(base + "/api/evening-briefing-artifact", headers=headers,
                    params=params, files=files, timeout=(10, 180))
        except (requests.RequestException, ValueError) as exc:
            last_error = type(exc).__name__
            print("Temporary publisher transport error; checking durable delivery state before retry.", flush=True)
            continue
        if response.status_code == 200 and not publish and response.json().get("ok"):
            return {"ok": True, "published": False}
        if response.status_code == 202:
            return wait_for_publication(base, headers, response.json()["job_id"], ledger, day, folder, **slot_options)
        if response.status_code in {408, 429, 500, 502, 503, 504} or (
                response.status_code == 409 and response.json().get("state") == "busy"):
            last_error = f"Publisher HTTP {response.status_code}"
            print(last_error + "; checking durable delivery state before retry.", flush=True)
            continue
        raise RuntimeError(f"Artifact upload HTTP {response.status_code}: {response.text[:600]}")
    raise RuntimeError(last_error + "; approved export retained in the workflow checkpoint")


def wait_for_deployment(base, headers, *, replay=False, slot="news"):
    from tools.white_story_meme import VERSION as meme_version

    for _ in range(20):
        try:
            response = requests.get(base + "/api/evening-briefing-capabilities", headers=headers, timeout=(10, 30))
            if (response.status_code == 200 and response.json().get("artifact_upload") == ARTIFACT_VERSION
                    and response.json().get("script_version") == VERSION
                    and "publisher_busy" in response.json()
                    and (not headers.get("X-News-Story-Claims")
                         or response.json().get("news_story_claims") == story_claims.CAPABILITY)
                    and (not headers.get("X-White-Story")
                         or (response.json().get("white_story") == headers["X-White-Story"]
                             and response.json().get("white_story_meme") == meme_version))
                    and (slot != "hot" or slot in response.json().get("slots", []))
                    and (not replay or response.json().get("archived_replay") == 1)):
                break
        except (requests.RequestException, ValueError):
            pass
        print("Waiting for the evening publisher deployment...", flush=True)
        time.sleep(20)
    else:
        raise RuntimeError("Evening publisher is not deployed; nothing published")


def forced_news_preflight(day, ledger_record, queue_record, *, replace=False, now=None, slot="news"):
    if ledger_record is not None or (not replace and queue_record is not None):
        raise ValueError("Today's News is already published, queued or in progress; a forced story would collide with it")
    if replace:
        from tools.delivery_queue import replaceable_queued_news
        replaceable_queued_news(queue_record, day, ledger_record, now, slot=slot)


def restore_forced_pacing(token, reservation):
    from tools.reel_pacing import PATH, PublicationClock
    previous = reservation["previous"]
    if previous == reservation["reservation"]:
        return  # An idempotent reservation made no change to roll back.
    restored = False
    try:
        clock = PublicationClock(token)
        current, sha = clock.read()
        if sha and current == reservation["reservation"]:
            if previous is None:
                response = clock._request("DELETE", PATH, allowed=(200, 409, 422), json={
                    "message": "Restore empty forced News publication clock", "branch": clock.branch, "sha": sha,
                })
                restored = response.status_code == 200
            else:
                restored = clock.write(previous, sha)
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        print(f"::warning::Forced pacing restore error ({type(exc).__name__})", flush=True)
    print("FORCED_PACING_RESTORE " + ("ok" if restored else "failed"), flush=True)


def forced_urls_match(folder, urls, *, single_source=False, presentation=None):
    from tools.daily_news_sources import normalize_source_url
    try:
        script = json.loads((folder / "script.json").read_text())
        saved = script["sources"]
        if not isinstance(saved, list) or any(source.get("breaking_window") for source in saved):
            raise ValueError("Expected preview sources within the ordinary freshness window")
        selected = {normalize_source_url(source["url"]) for source in saved}
        requested = {normalize_source_url(url) for url in urls}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("source_urls do not match the reviewed preview") from exc
    marked = [source.get("single_source") is True for source in saved]
    if (single_source and not all(marked)) or (not single_source and any(marked)):
        raise ValueError("single_source flag does not match the reviewed preview")
    if len(selected) < (1 if single_source else 2) or not selected <= requested:
        raise ValueError("source_urls do not match the reviewed preview")
    if presentation is not None and script.get("presentation") != presentation:
        raise ValueError("Forced News requires a White Meme preview; create and review a new preview first")


def check_hot_preview_script(script, day, now):
    """Check the local card exporter's copy contract before spending on footage."""
    from tools import hot_white_canary as hot
    from tools.post_contract import news_headline

    candidate = {**script, "pilot": False}
    claim = news_headline(candidate)
    candidate.setdefault("hot_headline_review_sha256", hot.headline_review_binding(candidate, claim))
    try:
        hot.checked_headline(candidate)
    except hot.UnusableShortHeadline:
        if candidate.get("cover_headline_version") != "reviewed_short_v1":
            raise
        from tools.brand import first_sentence

        candidate["title"] = first_sentence(candidate["scenes"][0]["narration"])
        candidate.pop("cover_headline_version")
        candidate.pop("headline_claim", None)
        claim = news_headline(candidate)
        candidate["hot_headline_review_sha256"] = hot.headline_review_binding(candidate, claim)
    candidate["headline_claim"] = hot.checked_script(candidate, day, now)
    return candidate


def _hot_white_job(now, *, event, day, forced, reuse):
    from tempfile import TemporaryDirectory
    from tools import hot_white_canary as hot
    from tools.delivery_queue import DeliveryQueue, defer, request as queued_request
    from tools.evening_publish import finalize_claimed_receipt, ledger_for
    from tools.hot_white_staging import GitHubStaging, StaleCandidate

    queue_key = os.getenv("DELIVERY_QUEUE_ID")
    if event != ("workflow_dispatch" if queue_key else "schedule") or forced or reuse:
        return None
    if queue_key and queue_key != f"{day}-hot":
        return None  # Ordinary queue carry retains its existing route.
    # A staged candidate may never suppress an ordinary dispatch without
    # the duplicate-protection protocol available on both sides.
    try:
        hot.require_delivery()
    except ValueError as exc:
        print(f"HOT_WHITE_SKIPPED {exc}", flush=True)
        return None
    token = os.environ["GITHUB_TOKEN"]
    queued = None
    if queue_key:
        record, _ = DeliveryQueue(token).read(queue_key)
        if not record or not record.get("hot_approval"):
            return None
        ledger = ledger_for("daily_news", token, slot="hot")
        receipt, _ = ledger.read(day)
        if receipt and receipt.get("state") == "published":
            if (receipt.get("story_claim") != record.get("story_claim")
                    or receipt.get("story_artifact", {}).get("manifest") != record["hot_approval"]["manifest_sha256"]
                    or receipt.get("claim_queue_id") != queue_key):
                raise story_claims.ClaimBlocked("Published receipt belongs to another Hot white export")
            finalize_claimed_receipt(ledger, day, "hot", token)
            return receipt
        queued = queued_request(token, queue_key)
    if now.astimezone(TZ).time() < slot_time("hot"):
        return None
    with TemporaryDirectory(prefix="hot-white-stage-") as temporary:
        folder = Path(temporary) / "candidate"
        staging = GitHubStaging(os.environ["GITHUB_REPOSITORY"], token)
        try:
            artifact = staging.consume(folder, day, now)
        except StaleCandidate:
            if queued:
                raise
            artifact = None
        if artifact is None:
            if queued:
                raise ValueError("Claimed Hot white queue lost its exact staged export")
            print("HOT_WHITE_SKIPPED no same-day candidate staged", flush=True)
            return None
        approval = hot.approval_for(folder, artifact, day)
        hot.approved(folder, artifact, day, now, queued=queued, config=approval)
        base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
        headers = {"X-Scheduled-Post-Secret": os.environ["SCHEDULED_POST_SECRET"],
                   "X-Content-History-Token": token, "X-News-Story-Claims": story_claims.CAPABILITY}
        capacity = requests.get(base + "/api/evening-briefing-capabilities", params={"slot": "hot"},
                                headers=headers, timeout=(10, 30))
        capacity.raise_for_status()
        capabilities = capacity.json()
        hot.require_capability(capabilities)
        if artifact["quality"]["source_end_card"].get("white_follow"):
            require_white_follow_capability(capabilities)
        if not queued or artifact["script"].get("white_spoken"):
            from tools.white_spoken import require_capability as require_spoken
            require_spoken(capabilities, artifact["script"])
        from tools.white_motion import require_capability as require_motion
        require_motion(capabilities, artifact["script"])
        if capabilities.get("hot_white_approval_fingerprint") != story_claims.fingerprint(approval):
            raise story_claims.ClaimBlocked("Receiver has not pinned this exact Hot white approval")
        key, _ = story_claims.prepare_artifact(token, day, "hot", folder, artifact["script"], now,
                                                queued=queued, allow_enqueue=True)
        if not queued:
            return defer(folder, "hot", day, token, enqueue=True, story_claim=key, hot_approval=approval, now=now)
        ledger = ledger_for("daily_news", token, slot="hot")
        params = {"date": day, "edition": "daily_news", "slot": "hot", "publish": "true",
                  "queue_id": queue_key, "format": hot.FORMAT}
        fields = {**hot.files(), **{key: value for key, value in hot.MEDIA.items()
                                   if (folder / value[0]).is_file()}}
        return upload_artifact(base, headers, params, ledger, folder, transport=fields)



def _files_white_job(folder, day, now, queued, base, headers, token, ledger):
    from tools import files_white
    from tools.delivery_queue import DeliveryQueue, defer
    from tools.reel_checkpoint import restore, restore_run, restored_preview

    response = requests.get(base + "/api/evening-briefing-capabilities", headers=headers,
                            params={"slot": "tech_files"}, timeout=(10, 30))
    response.raise_for_status()
    capabilities = response.json()
    files_white.require_capability(capabilities)
    if queued is not None:
        files_white.verify_queue(queued, day, now)
        if not restore_run("tech_files", day, folder, queued["source_run_id"], publish_intent=True):
            raise ValueError("White Files checkpoint unavailable; original queued export held")
        files_white.validate(folder, day, now=now, queued=queued)
        return upload_artifact(base, headers, {
            "date": day, "edition": "tech_files", "slot": "tech_files", "publish": "true",
            "format": files_white.FORMAT, "queue_id": queued["id"],
        }, ledger, folder, transport=files_white.export_fields(folder))
    if DeliveryQueue(token).read(f"{day}-tech_files")[0] is not None:
        raise ValueError("White Files cannot replace an existing Tech Files queue entry")
    source_run = os.getenv("REPLAY_SOURCE_RUN")
    if source_run:
        if not restore_run("tech_files", day, folder, source_run, publish_intent=True):
            raise ValueError("White Files reviewed input checkpoint unavailable")
    else:
        restore("tech_files", day, folder, publish_intent=True)
    if restored_preview(folder) or not (folder / "script.json").is_file():
        raise ValueError("White Files requires a saved publish-intended reviewed script and cleared opening")
    from tools.white_spoken import require_capability as require_spoken
    from tools.white_motion import require_capability as require_motion
    if (folder / files_white.MANIFEST).exists():
        restored = files_white.validate(folder, day, now=now)
        if restored["quality"]["source_end_card"].get("white_follow"):
            require_white_follow_capability(capabilities)
        require_spoken(capabilities, restored["script"])
        require_motion(capabilities, restored["script"])
        binding = restored["binding"]
    else:
        require_white_follow_capability(capabilities)
        require_spoken(capabilities)
        require_motion(capabilities)
        binding = files_white.prepare_checkpoint(folder, now)
    return defer(folder, "tech_files", day, token, enqueue=True, files_binding=binding, gated_at=now)


def main(*, manual_run=None):
    now = datetime.now(TZ)
    edition = os.getenv("REEL_EDITION", "after_close")
    news_slot = os.getenv("REEL_SLOT", "news")
    slot = slot_for(edition, news_slot)
    slot_options = {"slot": news_slot} if news_slot == "hot" else {}
    if slot == "hot":
        edition = "daily_news"
    forced_raw = os.getenv("NEWS_SOURCE_URLS", "").strip()
    forced = bool(forced_raw)
    single = os.getenv("NEWS_SINGLE_SOURCE", "").strip().lower() == "true"
    replace = os.getenv("NEWS_REPLACE_QUEUED", "").strip().lower() == "true"
    if single and not forced:
        raise ValueError("single_source requires source_urls")
    if replace and not forced:
        raise ValueError("replace_queued_news requires source_urls")
    event = os.getenv("GITHUB_EVENT_NAME")
    publish = os.getenv("PUBLISH_EVENING", "false").lower() == "true"
    pilot = os.getenv("EVENING_PILOT", "false").lower() == "true"
    replay = os.getenv("REPLAY_EVENING", "false").lower() == "true"
    reuse = os.getenv("REUSE_EVENING_ARTIFACT", "false").lower() == "true"
    day_today = now.date().isoformat()
    automatic_preview = (not manual_run and slot == "hot" and event == "workflow_dispatch"
                         and not any((publish, replay, pilot, forced, reuse, os.getenv("REPLAY_SOURCE_RUN"),
                                      os.getenv("DELIVERY_QUEUE_ID")))
                         and os.getenv("GITHUB_RUN_ID") and os.getenv("EDITORIAL_DATE") in (None, "", day_today))
    white_preview = os.getenv("HOT_WHITE_REVIEW_INPUT", "").lower() == "true"
    if white_preview and not automatic_preview:
        raise ValueError("White-card review input requires an automatic same-day Hot preview")
    # The hosted runner supplies the approved Toronto date. An unset repo
    # variable arrives as an empty string and leaves ordinary scheduling in place.
    trial_day = os.getenv("HOT_WHITE_TRIAL_DATE")
    white_requested = trial_day == day_today if trial_day is not None else os.getenv("HOT_WHITE_CANARY") == "1"
    if (slot == "hot" and publish and white_requested
            and not any((forced, single, replace, replay, pilot, reuse, os.getenv("REPLAY_SOURCE_RUN")))
            and os.getenv("UPLOAD_YOUTUBE", "false").lower() != "true"
            and os.getenv("EDITORIAL_DATE") in (None, "", day_today)):
        white = _hot_white_job(now, event=event, day=day_today, forced=forced, reuse=reuse)
        if white is not None:
            return white
        if trial_day == day_today and event == "schedule" and not os.getenv("DELIVERY_QUEUE_ID"):
            return {"date": day_today, "skipped": True, "reason": "no_authorized_white_hot_candidate"}
    if forced:
        if (event != "workflow_dispatch" or os.getenv("DELIVERY_QUEUE_ID") or replay or pilot
                or edition not in {"after_close", "daily_news"}):
            raise ValueError("source_urls cannot be combined with queue_id, replay, pilot or other editions")
        from tools.daily_news_sources import parse_source_urls
        urls = parse_source_urls(forced_raw, single_source=single)
        edition = "daily_news"
        if publish and not reuse:
            raise ValueError("Forced News must be previewed first, then published with reuse_run_id")
    if edition == "after_close" and (now.weekday() >= 5 or manual_run and not manual_run.after_close(now)):
        edition = "daily_news"
    earliest = slot_time(slot)
    if event == "schedule" and now.time() < earliest:
        print("Scheduled trigger arrived outside a completed weekday session; skipping stale news.", flush=True)
        return {"skipped": True, "reason": "before_slot"}
    if automatic_preview or (manual_run and not publish):
        base = secret = ""
        token = os.environ["GITHUB_TOKEN"]
    else:
        base = os.environ["CRONISPHERE_PUBLIC_URL"].rstrip("/")
        secret, token = os.environ["SCHEDULED_POST_SECRET"], os.environ["GITHUB_TOKEN"]
        if not base.startswith("https://") or not secret or not token:
            raise RuntimeError("Missing Render URL, scheduled secret or GitHub state token")
    from tools.delivery_queue import DeliveryQueue, request as queued_request
    claimed = not manual_run and publish and story_claims.enabled(slot)
    if not publish and story_claims.enabled(slot) and os.getenv("DELIVERY_QUEUE_ID"):
        raise story_claims.ClaimBlocked("A News preview cannot acquire or mutate a delivery queue")
    if claimed and (queue_key := os.getenv("DELIVERY_QUEUE_ID")):
        if queue_key.rsplit("-", 1)[-1] != slot:
            raise story_claims.ClaimBlocked("Queued episode belongs to another daily reel slot")
        queued_day = queue_key.rsplit("-", 1)[0]
        from tools.evening_publish import finalize_claimed_receipt, ledger_for
        claimed_ledger = ledger_for(edition, token, **slot_options)
        finished, _ = claimed_ledger.read(queued_day)
        if finished and finished.get("state") == "published" and finished.get("story_claim"):
            if finished.get("claim_queue_id") != queue_key:
                raise story_claims.ClaimBlocked("Published receipt belongs to another News queue")
            finalize_claimed_receipt(claimed_ledger, queued_day, slot, token)
            return {"ok": True, "skipped": True, "published": True, **finished}
    if publish and slot == "tech_files" and (files_key := os.getenv("DELIVERY_QUEUE_ID")):
        from tools.evening_publish import ledger_for
        if files_key.endswith("-tech_files"):
            files_day = files_key.removesuffix("-tech_files")
            finished, _ = ledger_for("tech_files", token).read(files_day)
            if (finished and finished.get("state") == "published" and finished.get("files_queue_id") == files_key):
                from tools.delivery_queue import acknowledge
                acknowledge(token, files_key, finished["instagram_reel_media_id"])
                return {"ok": True, "skipped": True, **finished}
    queued = None if forced else queued_request(token)
    day = queued["date"] if queued else os.getenv("EDITORIAL_DATE") or now.date().isoformat()
    if forced and day != now.date().isoformat():
        raise ValueError("Forced News requires today's Eastern date")
    if queued:
        if queued["slot"] != slot:
            raise ValueError("Queued episode belongs to another daily reel slot")
        edition = queued["script"].get("edition", edition)
        if queued.get("format") and (slot != "tech_files" or edition != "tech_files"):
            raise ValueError("White Files queue does not match the effective Tech Files lane")
    if claimed and queued:
        replay = queued["script"].get("replay", False)
    else:
        replay = (queued is not None and day != now.date().isoformat()) or replay
    youtube = os.getenv("UPLOAD_YOUTUBE", "false").lower() == "true"
    if publish:
        publication_guard(day, pilot, edition=edition, replay=replay, queue_record=queued, forced=forced,
                          manual=bool(manual_run), **slot_options)
    headers = {"X-Scheduled-Post-Secret": secret, "X-Content-History-Token": token}
    if claimed:
        headers["X-News-Story-Claims"] = story_claims.CAPABILITY
    from tools.evening_publish import ledger_for
    ledger = ledger_for(edition, token, **slot_options)
    previous, _ = ledger.read(day)
    if manual_run:
        if publish and previous and previous.get("state") in {"published", "publishing"}:
            return manual_run.existing_receipt(base, headers, previous, day, edition, **slot_options)
        if publish:
            manual_run.check_queue(token, day, slot)
        previous = None  # Preview never reconciles or updates the live ledger.
    if forced and not manual_run:
        forced_news_preflight(day, previous, DeliveryQueue(token).read(f"{day}-{slot}")[0],
                              replace=replace, now=now, **slot_options)
    if slot == "hot" and event == "schedule" and not queued and not previous:
        if DeliveryQueue(token).read(f"{day}-{slot}")[0] is not None:
            return {"date": day, "skipped": True, "reason": "already_queued"}
    if previous and previous["state"] == "deferred":
        previous = None
    if previous and previous["state"] == "published":
        from tools.reel_cover_colors import confirm_automated
        confirm_automated(token, previous)
        if slot == "tech_files" and previous.get("files_queue_id"):
            from tools.delivery_queue import acknowledge
            acknowledge(token, previous["files_queue_id"], previous["instagram_reel_media_id"])
        if claimed and previous.get("story_claim"):
            from tools.evening_publish import finalize_claimed_receipt
            finalize_claimed_receipt(ledger, day, slot, token)
        print("Already published; skipping before source/model/media requests.", flush=True)
        return {"date": day, "skipped": True, "reason": "already_published"}
    if previous and automatic_preview:
        return {"ok": True, "published": False, "skipped": True, "reason": "existing_publication_intent"}
    if previous and not (claimed and story_claims.unarmed_intent(token, previous, day, slot)):
        wait_for_deployment(base, headers, replay=replay, **slot_options)
        response = requests.post(base + "/api/evening-briefing-reconcile", headers=headers,
                                 params={"date": day, "edition": edition, **slot_options}, timeout=(10, 90))
        if response.status_code != 200 or not response.json().get("published"):
            raise RuntimeError("Previous intent is uncertain; inspect Instagram, no blind retry")
        print(json.dumps(response.json()), flush=True)
        return response.json()
    from tools import white_story
    # A hand-picked News preview and its reuse must agree on the same format.
    # The scheduled-format flag still controls only the ordinary schedule.
    forced_white_news = forced and slot == "news"
    presentation = queued["script"].get("presentation") if queued else None
    source_run = os.getenv("REPLAY_SOURCE_RUN", "")
    # The watchdog uses source_run_id to restore a failed same-day Hot job;
    # that is not a dated replay or a human-selected source export.
    hot_watchdog_resume = (slot == "hot" and event == "workflow_dispatch"
                           and os.getenv("GITHUB_ACTOR") == "github-actions[bot]"
                           and os.getenv("GITHUB_REF") == "refs/heads/main"
                           and not os.getenv("EDITORIAL_DATE") and source_run.isascii() and source_run.isdecimal())
    if manual_run or forced_white_news or (not queued and white_story.scheduled(slot, edition, publish=publish,
            override=any((pilot, forced, replay, reuse, white_preview, source_run and not hot_watchdog_resume,
                          day != day_today)))):
        presentation = white_story.FORMAT
    folder = Path("output/" + edition if edition in {"tech_files", "tech_backup"} else "output/evening_briefing")
    folder.mkdir(parents=True, exist_ok=True)
    if manual_run and reuse:
        manual_run.restore(folder, day, slot)
    if forced and reuse:
        forced_urls_match(folder, urls, single_source=single,
                          presentation=white_story.FORMAT if (manual_run or forced_white_news) else None)
    if presentation == white_story.FORMAT and not manual_run:
        headers["X-White-Story"] = presentation
        wait_for_deployment(base, headers, replay=replay, **slot_options)
    from tools import files_white
    if queued and queued.get("format") and not publish:
        raise ValueError("White Files queue requires publish-intended resume")
    if not manual_run and files_white.selected(slot, edition, publish, queued):
        if any((pilot, forced, reuse, youtube)) or (replay and not queued) or (queued and os.getenv("REPLAY_SOURCE_RUN")):
            raise ValueError("White Files requires ordinary Files delivery and its own checkpoint")
        return _files_white_job(folder, day, now, queued, base, headers, token, ledger)
    original_sources = queued["script"]["sources"] if queued else None
    from tools.reel_checkpoint import restore, restore_run
    checkpoint_kind = "tech_backup" if edition == "tech_backup" else slot
    if queued:
        source_run = os.getenv("REPLAY_SOURCE_RUN") or queued.get("source_run_id")
        if source_run:
            restore_run(checkpoint_kind, day, folder, source_run, publish_intent=publish)
        if claimed:
            restore_queue_script(folder, queued, immutable=True)
        else:
            restore_queue_script(folder, queued)
    elif manual_run or forced or reuse:
        pass  # Explicit sources and reviewed exports take precedence over checkpoints.
    elif replay and os.getenv("REPLAY_SOURCE_RUN"):
        from tools.reel_replay import archived_sources
        original_sources = archived_sources(os.environ["REPLAY_SOURCE_RUN"], checkpoint_kind,
                                            day, token, os.environ.get("GITHUB_REPOSITORY", ""), restore_folder=folder, publish_intent=publish)
    elif os.getenv("REPLAY_SOURCE_RUN"):
        restore_run(checkpoint_kind, day, folder, os.environ["REPLAY_SOURCE_RUN"], publish_intent=publish)
    else:
        restore(checkpoint_kind, day, folder, publish_intent=publish)
    from tools.reel_editorial_retry import (STORY_RETRY_EDITIONS, record_rejected_story,
                                           rejected_urls, require_story_retries, write_story)
    can_skip_story = not (replay or queued or forced or reuse)
    rejected = rejected_urls(folder, day) if can_skip_story else set()
    script = None if forced or manual_run else resume_script(folder, day, edition, replay=replay, original_sources=original_sources,
                                                queued=queued, excluded_urls=rejected, slot=slot)
    recent_stories = [] if queued or replay or reuse else recent_story_context(token, day, edition, **slot_options)
    if script and white_preview:
        try:
            script = check_hot_preview_script(script, day, now)
        except ValueError as exc:
            # This exclusion belongs to this preview only. Ordinary Hot can
            # still use its original reviewed reporting and headline.
            urls = [source["url"] for source in script["sources"]]
            rejected = rejected | set(urls)
            recent_stories = [*recent_stories, {"state": "rejected", "title": script["title"],
                "sources": script["sources"], "narration": script["narration"], "editorial_sources": urls}]
            print(f"Hot white preview needs different reporting: {exc}", flush=True)
            script = None
    if script and recent_stories:
        from tools.daily_news_sources import repeated_story
        if any(repeated_story(source, recent_stories) for source in script.get("sources", [])):
            print("Previously selected reporting matches a newer published story; selecting a different event.", flush=True)
            script = None
    if queued and not script:
        raise RuntimeError("Queued story failed revalidation; retained unchanged without generating a replacement")
    if script:
        edition = script.get("edition", "after_close")
        if replay and not queued:
            script["replay_source_run"] = os.getenv("REPLAY_SOURCE_RUN", "")
            dump(folder / "script.json", script)
    from tools.brand_current import preview_requested, require_approved_for_publish
    preview_v4 = preview_requested("PUBLISH_EVENING")
    if (not white_preview and not reuse and script and (folder / "video_quality.json").exists()
            and (not presentation or (script.get("presentation") == presentation
                                      and script.get("delivery_queue_id") == f"{day}-{slot}"))
            and (not preview_v4 or script.get("brand_v4"))):
        try:
            validate_artifact(folder, day, pilot=pilot, edition=edition, replay=replay, queued=queued, **slot_options)
            reuse = True
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            pass
    active_claim = None
    if queued and queued.get("corrected_export") and not reuse:
        raise ValueError("Repaired White Story requires the exact restored export")
    if claimed and queued and not reuse:
        raise story_claims.ClaimBlocked("Queued News requires the original validated export")
    if not reuse:
        selected_fresh = script is None
        if script:
            if claimed:
                active_claim = story_claims.store(token).reserve(day, slot, script["sources"], now, replay=replay)
            print("Resuming the approved script; source/model work is already complete.", flush=True)
        else:
            previous_reel, excluded_urls = published_peer_context(token, day, edition, **slot_options)
            from tools.daily_news_sources import repeated_story
            pair_validator = None
            if white_preview:
                from tools.hot_white_canary import corroborated_pair
                pair_validator = partial(corroborated_pair, day=day, now=now)
            elif manual_run and slot in NEWS_SLOTS:
                from tools.manual_reel import has_today_reporting
                pair_validator = partial(has_today_reporting, day=day)
            if recent_stories:
                excluded_urls = set(excluded_urls) | {url for record in recent_stories
                                                       for url in record.get("editorial_sources", [])}
            if can_skip_story and edition in STORY_RETRY_EDITIONS:
                require_story_retries(folder, day)
            if not replay:
                excluded_urls = set(excluded_urls) | (rejected if can_skip_story else rejected_urls(folder, day, include_visual=False))
            if replay:
                from tools.reel_replay import archived_sources
                from tools.reel_formats import edition_for
                sources = original_sources or archived_sources(os.getenv("REPLAY_SOURCE_RUN", ""),
                    checkpoint_kind, day, token,
                    os.environ.get("GITHUB_REPOSITORY", ""))
                if any(source.get("single_source") is True for source in sources):
                    raise ValueError("Single-source News cannot be used as an archived replay")
                edition = edition_for(sources)
            elif forced:
                from tools.daily_news_sources import collect_explicit_reports
                sources = collect_explicit_reports(urls, day, previous_reel=previous_reel,
                                                   excluded_urls=excluded_urls, recent_stories=recent_stories,
                                                   single_source=single)
            elif ((retained := resume_reports(folder, day, edition, excluded_urls=excluded_urls))
                  and not any(repeated_story(s, recent_stories) for s in retained)
                  and (pair_validator is None or pair_validator(retained))):
                from tools.reel_formats import edition_for
                sources, edition = retained, edition_for(retained)
                print("Resuming verified original reporting from the failed run; source selection is complete.", flush=True)
            elif edition == "after_close":
                try:
                    sources = collect_reports(day, **({"now": now, "manual": True} if manual_run else {}))
                    if any(repeated_story(s, recent_stories) for s in sources):
                        raise RuntimeError("Closing report repeats a recently published development")
                except RuntimeError as exc:
                    print(f"Closing sources unavailable ({type(exc).__name__}); collecting current daily news.", flush=True)
                    edition = "daily_news"
                    if can_skip_story:
                        require_story_retries(folder, day)
                    from tools.daily_news_sources import collect_fresh_reports
                    selection = ({"now": now, "pair_validator": pair_validator} if manual_run else
                                 {"now": now, "allow_single_source": True} if can_skip_story else {})
                    sources = collect_fresh_reports(day, edition, previous_reel=previous_reel, excluded_urls=excluded_urls,
                                                    recent_stories=recent_stories, **selection)
            else:
                from tools.daily_news_sources import NoEligibleSourcePair, collect_fresh_reports
                selection = ({"now": now, "pair_validator": pair_validator} if white_preview or manual_run else
                             {"allow_single_source": True} if edition == "daily_news" and can_skip_story else {})
                try:
                    sources = collect_fresh_reports(day, edition, previous_reel=previous_reel,
                                                   excluded_urls=excluded_urls, recent_stories=recent_stories,
                                                   **selection)
                except NoEligibleSourcePair:
                    if manual_run:
                        return {"skipped": True, "date": day, "reason": "no_eligible_current_reporting"}
                    if not white_preview:
                        raise
                    return {"ok": True, "published": False, "skipped": True, "date": day,
                            "reason": "no_corroborated_white_hot_pair"}
            if manual_run and pair_validator and not pair_validator(sources):
                from tools.manual_reel import Held
                raise Held("no_reporting_from_today")
            dump(folder / "sources.json", sources)
            for source in sources:
                print(f"Verified {source['newsroom']}: {source['title']} ({source['published_at']})", flush=True)
            if claimed:
                active_claim = story_claims.store(token).reserve(day, slot, sources, now, replay=replay)
            from tools.evening_script import EditorialRejected
            try:
                writer = partial(build_script, slot=slot, hot_slot=slot == "hot" and not (forced or replay))
                if white_preview:
                    writer = partial(build_script, hot_clock=now, allow_hot_sentence_shape_repair=True, correction=(
                        "Ground the spoken sentences in excerpts from both independent newsrooms. "
                        "Use the first spoken sentence as the cover title, or reproduce an exact short "
                        "source title or passage from the opening scene's evidence. Keep the source's attribution."
                    ))
                locked_draft = getattr(manual_run, "locked_draft", None)
                if locked_draft is not None:
                    from tools.locked_reel_preview import prepare

                    script = prepare(locked_draft, sources, day)
                else:
                    script = write_story(writer, sources, day, folder, previous_reel=previous_reel, replay=replay)
            except EditorialRejected:
                if active_claim:
                    story_claims.store(token).reject(active_claim, day, slot, datetime.now(TZ))
                raise
            if slot == "hot":
                script["slot"] = slot
            if replay:
                script["replay_source_run"] = os.getenv("REPLAY_SOURCE_RUN", "")
            dump(folder / "script.json", script)
        if white_preview:
            from tools.evening_render import build_caption
            from tools.hot_white_staging import save_preview

            script = check_hot_preview_script(script, day, now)
            build_caption(script)
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise RuntimeError("FFmpeg is required for Hot narration preparation")
            cache_narration(script, folder, ffmpeg)
            dump(folder / "script.json", script)
            dump(folder / "sources.json", script["sources"])
            dump(folder / "hot-history.json", {"hot": [], "news": recent_stories})
            return {"ok": True, "published": False, "preview": save_preview(folder, script, os.environ["GITHUB_RUN_ID"])}
        if presentation:
            script["presentation"] = presentation
            script["delivery_queue_id"] = f"{day}-{slot}"
        else:
            script.pop("presentation", None)
        if queued:
            script["delivery_queue_id"] = queued["id"]
        asset_history = ledger.recent_assets(day)
        footage_plan = None
        if presentation == white_story.FORMAT:
            if manual_run:
                from tools.manual_reel import VERSION as MANUAL_VERSION
                script["manual_reel"] = MANUAL_VERSION
            allow_files_reselection = (slot == edition == "tech_files" and day == day_today and can_skip_story
                                       and not (pilot or os.getenv("REPLAY_SOURCE_RUN")))
            if allow_files_reselection:
                if not selected_fresh:
                    previous_reel, excluded_urls = published_peer_context(token, day, edition, **slot_options)
            else:
                previous_reel, excluded_urls = "", ()
            approved, footage_plan = prepare_white_story_opening(script, folder, slot=slot, queued=queued is not None,
                allow_files_reselection=allow_files_reselection, now=now, previous_reel=previous_reel,
                excluded_urls=excluded_urls, recent_stories=recent_stories, recent_assets=asset_history)
            if approved is not script:
                script = approved
                dump(folder / "script.json", script)
            if queued:
                # Resume the original cover and timing; never restyle an exact export.
                for key in ("rotating_photo_card", "white_story_meme_hold"):
                    if key in queued["script"]:
                        script[key] = queued["script"][key]
            elif slot in {"hot", "news", "tech_files"} and not (pilot or replay or reuse):
                script["white_story_meme_hold"] = white_story.EXTENDED_MEME_HOLD
            if manual_run:
                manual_run.prepare_format(script, token, day, slot)
            elif (not queued and publish and slot in {"hot", "news", "tech_files"}
                    and not (pilot or replay or forced or reuse or automatic_preview or white_preview)):
                from tools.reel_cover_colors import plan as plan_cover
                if script.get("rotating_photo_card") is None:
                    cover_plan = plan_cover(token, f"{day}-{slot}")
                    if cover_plan is not None:
                        script["rotating_photo_card"] = cover_plan
        from tools.tech_video_review import VisualPlanRejected
        try:
            if manual_run:
                render(script, folder, recent_assets=asset_history, white_footage_plan=footage_plan,
                       music_kit=manual_run.music_kit(), last_track=manual_run.last_track)
            elif footage_plan is not None:
                render(script, folder, pilot=pilot, recent_assets=asset_history, white_footage_plan=footage_plan)
            else:
                render_with_visual_recovery(script, folder, pilot=pilot, recent_assets=asset_history, slot=slot)
        except VisualPlanRejected as exc:
            if active_claim:
                story_claims.store(token).reject(active_claim, day, slot, datetime.now(TZ))
            if can_skip_story and all(source.get("edition") in STORY_RETRY_EDITIONS for source in script["sources"]):
                record_rejected_story(folder, day, script["sources"], f"visual: {exc}")
                print("::warning::Footage not findable for this story; checkpoint records rejected sources. "
                      "The next bounded retry selects different reporting.", flush=True)
            raise
    gate_now = datetime.now(timezone.utc)
    artifact = validate_artifact(folder, day, pilot=pilot, edition=edition if forced else None, replay=replay,
                                 queued=queued, **slot_options)
    if manual_run and slot_for(artifact["script"]["edition"], news_slot) != slot:
        raise ValueError("Exact export belongs to another Reel lane")
    if reuse and not forced and not queued:
        saved_sources = artifact["script"]["sources"]
        if any(source.get("forced") is True for source in saved_sources):
            raise ValueError("forced preview must be published with source_urls")
        if any(source.get("single_source") is True for source in saved_sources):
            raise ValueError("single_source flag does not match the reviewed preview")
    if manual_run:
        return manual_run.complete(folder, artifact, day, slot, ledger, base, headers, reuse=reuse)
    if automatic_preview:
        from tools.hot_white_staging import save_preview

        saved = artifact["script"]
        dump(folder / "sources.json", saved["sources"])
        dump(folder / "hot-history.json", {"hot": [], "news": recent_stories})
        return {"ok": True, "published": False, "preview": save_preview(folder, saved, os.environ["GITHUB_RUN_ID"])}
    if queued and not claimed:
        from tools.delivery_queue import retain_validated_export
        retain_validated_export(folder, queued["id"], token)
    if publish:
        saved = artifact.get("script", {}) if isinstance(artifact, dict) else {}
        require_approved_for_publish(saved.get("brand_v4"))
        from tools.delivery_queue import defer
        options = {}
        if claimed:
            wait_for_deployment(base, headers, replay=replay, **slot_options)
            claim, _ = story_claims.prepare_artifact(token, day, slot, folder, saved, datetime.now(TZ),
                                                     queued=queued, replace=replace, allow_enqueue=True)
            options["story_claim"] = claim
        reservation = None
        if forced and not queued and slot in NEWS_SLOTS:
            from tools.publishing_window import in_window
            from tools.reel_pacing import reserve_forced
            publish_now = datetime.now(TZ)
            if replace:
                forced_news_preflight(day, ledger.read(day)[0], None, replace=True, now=publish_now, **slot_options)
                options["replace"] = True
            if day == publish_now.date().isoformat() and in_window(publish_now):
                reservation = reserve_forced(token, f"{day}-{slot}", now=publish_now,
                                                 candidate={"script": saved if isinstance(saved, dict) else script})
                previous_clock = reservation["previous"] or {}
                options["pacing_override"] = {"at": publish_now.isoformat(),
                                              "previous_not_before": previous_clock.get("not_before"),
                                              "previous_key": previous_clock.get("key")}
        try:
            if reservation:
                override = options["pacing_override"]
                line = (f"FORCED_PACING_OVERRIDE previous_not_before={override['previous_not_before']} "
                        f"previous_key={override['previous_key']}")
                print(line, flush=True)
                if os.getenv("GITHUB_STEP_SUMMARY"):
                    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
                        stream.write(line + "\n")
            deferred = defer(folder, slot, day, token, enqueue=queued is None, gated_at=gate_now, **options)
        except Exception:
            if reservation:
                restore_forced_pacing(token, reservation)
            raise
        if deferred:
            return deferred
        publication_guard(day, pilot, edition=edition, replay=replay, queue_record=queued, forced=forced, **slot_options)
    if not claimed:
        wait_for_deployment(base, headers, replay=replay, **slot_options)
    result = upload_artifact(base, headers,
        {"date": day, "edition": edition, "publish": str(publish).lower(), "pilot": str(pilot).lower(),
         "replay": str(replay).lower(), "youtube": str(youtube).lower(), "queue_id": queued["id"] if queued else "",
         **slot_options},
        ledger, folder)
    print(json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    if os.getenv("CRONISPHERE_REEL_MODE"):
        from tools.manual_reel_job import run
        run(main)
    else:
        from tools.reel_run_result import report
        edition = os.getenv("REEL_EDITION", "after_close")
        report(main, slot_for(edition, os.getenv("REEL_SLOT", "news")))
