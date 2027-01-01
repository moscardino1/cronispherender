"""One GitHub dispatch builds and delivers one Hot News Reel through Render."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory, TemporaryFile
from threading import Lock
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

import requests

from tools import hot_photo_opener, manual_reel, nautico_music, one_reel_pilot, render_reel_preview, story_claims, white_story_meme
from tools.manual_reel_stage import binding, require_run_id, write_archive
from tools.publishing_window import TZ
from tools.reel_cadence import PILOT

ROUTE = "/api/one-button-hot"
AUDIENCE = "cronisphere-render-one-button-hot"
CHECK_AUDIENCE = "cronisphere-render-one-button-hot-check"
WORKFLOW = render_reel_preview.WORKFLOW_REF
FRESH_WORKFLOW = "moscardino1/cronispherender/.github/workflows/fresh-hot-reel.yml@refs/heads/main"
FRESH_ROUTE = "/api/fresh-hot-reel"
FRESH_AUDIENCE = "cronisphere-render-fresh-hot-reel"
FRESH_CHECK_AUDIENCE = "cronisphere-render-fresh-hot-reel-check"
ENVIRONMENT = "cronisphere-one-button-hot"
ACCOUNT = "cronispherenews"
OWNER_ACTOR_ID = "9267948"  # GitHub moscardino1, one-post pilot only.
KIT_LIMIT = 50_000_000
KIT_NAME = "nautico-excerpts-v2.zip"
KIT_BYTES = render_reel_preview.MUSIC_BYTES
KIT_SHA = render_reel_preview.MUSIC_SHA256
EPHEMERAL_KIT = Path("/tmp/cronisphere-approved-music") / KIT_NAME
MUSIC_CACHE_LOCK = Lock()
ROUTE_ID = "one-button-hot-v1"


class ScriptReviewHeld(manual_reel.Held):
    def __init__(self, error):
        from tools.openrouter_client import ProvidersUnavailable, ReviewBudgetExhausted

        reason = ("hot_script_review_budget_exhausted" if isinstance(error, ReviewBudgetExhausted)
                  else "hot_script_provider_unavailable")
        due = None
        reset = error.reset_at
        if type(reset) in (int, float) and reset > now().timestamp():
            try:
                due = datetime.fromtimestamp(reset, TZ)
            except (ValueError, OverflowError, OSError):
                pass
        states = error.statuses if isinstance(error, ProvidersUnavailable) else {error.provider: error.status}
        self.provider_fields = []
        for provider in ("openrouter", "groq"):
            if provider not in states:
                continue
            status = states[provider]
            if isinstance(status, str) and re.fullmatch(
                    r"HTTP [1-5][0-9]{2}(?: daily_quota)?|cooldown|Timeout|ConnectionError|RuntimeError", status):
                self.provider_fields.append(f"{provider}={status.replace(' ', '_')}")
            else:
                self.provider_fields.append(f"provider={provider}")
        super().__init__(reason, due)


def now():
    return datetime.now(TZ)


def enabled(at=None):
    try:
        require_enabled(at)
    except manual_reel.Held:
        return False
    return True


def require_enabled(at=None):
    from flask import g, has_request_context

    run_id = getattr(g, "one_button_hot_run_id", None) if has_request_context() else None
    if os.getenv("CRONISPHERE_ONE_BUTTON_HOT") != "1" and not run_id:
        raise manual_reel.Held("one_button_hot_off")
    if run_id:
        return
    at = at or now()
    if at.tzinfo is None:
        raise manual_reel.Held("one_button_hot_invalid_grant_window")
    try:
        day = os.getenv("CRONISPHERE_ONE_BUTTON_HOT_DAY", "")
        start = datetime.fromisoformat(os.getenv("CRONISPHERE_ONE_BUTTON_HOT_START", ""))
        expires = datetime.fromisoformat(os.getenv("CRONISPHERE_ONE_BUTTON_HOT_EXPIRES", ""))
        if start.tzinfo is None or expires.tzinfo is None:
            raise ValueError
        start, expires, at = (stamp.astimezone(TZ) for stamp in (start, expires, at))
        if (day != at.date().isoformat() or start.date() != at.date() or expires.date() != at.date()
                or not timedelta(0) < expires - start <= timedelta(hours=1)
                or not start <= at < expires):
            raise ValueError
    except (TypeError, ValueError):
        raise manual_reel.Held("one_button_hot_grant_expired_or_invalid") from None


def state_token():
    value = os.getenv("GITHUB_CONTENT_LOG_TOKEN", "").strip()
    if not value:
        raise manual_reel.Held("durable_state_unavailable")
    return value


def populate_default_music_cache(path):
    # Only the fixed, already-approved release can populate an empty cache.
    with MUSIC_CACHE_LOCK:
        if path.exists() or path.is_symlink():
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if path.parent.is_symlink() or path.parent.stat().st_mode & 0o077:
                raise OSError("Approved music cache is not private")
            payload = render_reel_preview.RenderReels("https://cronisphere-news-bot.onrender.com").music_kit()
            if len(payload) != KIT_BYTES or sha256(payload).hexdigest() != KIT_SHA:
                raise ValueError("Approved music cache bytes differ from the release pin")
            with NamedTemporaryFile(dir=path.parent) as pending:
                pending.write(payload)
                pending.flush()
                try:
                    os.link(pending.name, path)  # Install atomically without replacing any existing file.
                except FileExistsError:
                    pass  # music_file still verifies whichever file won the race.
        except (OSError, RuntimeError, ValueError):
            raise manual_reel.Held("approved_nautico_release_fetch_failed") from None


def music_file(*, fresh_hot=False):
    if fresh_hot:
        try:
            return nautico_music.single_source()
        except (OSError, ValueError):
            raise manual_reel.Held("fresh_hot_single_music_unavailable") from None
    mount = os.getenv("CRONISPHERE_NAUTICO_KIT_PATH")
    path = Path(mount) if mount else EPHEMERAL_KIT
    if not path.is_absolute() or path.is_symlink() or path.resolve().is_relative_to(Path("output").resolve()):
        raise manual_reel.Held("approved_nautico_kit_unavailable")
    if not mount and not path.exists():
        populate_default_music_cache(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= KIT_LIMIT:
        raise manual_reel.Held("approved_nautico_kit_unavailable")
    if sha256(path.read_bytes()).hexdigest() != KIT_SHA:
        raise manual_reel.Held("approved_nautico_kit_digest_unverified")
    return path


def verify_music(folder, artifact):
    pick = artifact["script"]["nautico_music"]
    single = artifact["script"].get("fresh_hot_music") == nautico_music.SINGLE_VERSION
    if single:
        config = nautico_music.single_manifest()
        music_file(fresh_hot=True)
        windows = {row["name"]: row for row in config["tracks"]}
        if pick.get("version") != nautico_music.SINGLE_VERSION or pick.get("track") not in windows:
            raise manual_reel.Held("nautico_pick_differs_from_approved_kit")
        window = windows[pick["track"]]
        source_sha = config["sha256"]
    else:
        with ZipFile(music_file()) as kit:
            windows = json.loads(kit.read("nautico.json"))["tracks"]
            window = windows[pick["track"]]
        source_sha = window["sha256"]
    from tools import hot_editorial
    duration = artifact["quality"]["source_end_card"]["narration_duration"]
    if artifact["script"].get("fresh_hot_engine") == "v3":
        from tools.fresh_hot_v3 import TAIL_SECONDS

        duration += TAIL_SECONDS
    elif hot_editorial.new_ending(artifact["script"]):
        from tools.white_spoken import FPS
        duration = round(duration * FPS) / FPS + hot_editorial.ENDING_SECONDS * 2
    if (pick["source_sha256"] != source_sha or pick["offset"] < window["start"]
            or pick["offset"] + duration > window["end"] + .001):
        raise manual_reel.Held("nautico_pick_differs_from_approved_kit")
    render_reel_preview.RenderReels.verify_music(folder, artifact)


def first_marker(token):
    ledger = one_reel_pilot.FirstSend(token)
    response = ledger._request("GET", one_reel_pilot.STATE_PATH, allowed=(200, 404), params={"ref": ledger.branch})
    return ledger, response.status_code != 404


def check_send_entry(token, at, *, fresh_hot=False):
    if fresh_hot:
        from tools.fresh_hot_send import RunSend, day_for, require_live

        require_live(at)
        RunSend(token).check(day_for(at))
    elif first_marker(token)[1]:
        raise manual_reel.Held("one_post_marker_exists")


def overlap(sources, known):
    story = story_claims.development(sources)
    return any(story_claims.same_development(story, existing) for existing in known)


def incident_preflight(token, candidate, *, fresh_hot=False):
    from tools.dec23_unknown_fence import FenceBlocked, require_preflight

    try:
        if fresh_hot:
            return require_preflight(token, candidate=candidate, active=False)
        return require_preflight(token, candidate=candidate)
    except FenceBlocked as exc:
        # Render's route exposes a stable hold reason, never provider/history
        # diagnostics, and must not turn a policy hold into a generic failure.
        raise manual_reel.Held(str(exc).split(":", 1)[0]) from None


def account_stories(media):
    return [story_claims.development(title=row["caption"].strip().splitlines()[0], narration=row["caption"],
                urls=direct_urls(row["caption"]), caption_only=True) for row in media if row.get("caption", "").strip()]


def reel_receipts(media):
    return [row for row in media if row["media_product_type"] == "REELS"]


@contextmanager
def read_check(name):
    from tools.instagram_graph import InstagramReceiptError

    try:
        yield
    except manual_reel.Held:
        raise
    except InstagramReceiptError as exc:
        raise manual_reel.Held(f"{name}_{exc.reason}") from None
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        # Keep raw provider replies and state values out of the Actions log.
        print(f"ONE_BUTTON_HOT check={name} error_type={type(exc).__name__}", flush=True)
        raise manual_reel.Held(f"{name}_unverified") from None


def direct_urls(caption):
    # Only links that identify the underlying article. Link-in-bio references
    # and platform profile links don't identify a story.
    from tools.evening_sources import HOSTS

    links = []
    for match in re.findall(r"https://[^\s<>]+", caption):
        url = match.rstrip(".,);")
        try:
            parts = urlsplit(url)
            if parts.hostname in HOSTS and parts.path.strip("/") and not (parts.username or parts.password):
                links.append(url)
        except ValueError:
            continue
    return links


def shared_stories(token, at, *, fresh_hot=False):
    claims = story_claims.GitHubClaims(token)
    document, _ = claims.read_claims()
    rows = story_claims.checked_rows(document) if document else claims.legacy(at)
    earliest = (at.date() - timedelta(days=story_claims.HISTORY_DAYS)).isoformat()
    from tools.fresh_hot_send import LEGACY_DAY

    return [row["story"] for row in rows.values()
            if row["state"] != "retired" and (row["day"] >= earliest or (
                fresh_hot and row["day"] == LEGACY_DAY and row["slot"] == "hot"
                and row["state"] == "published"))]


def inspect_legacy_dispatch(record, day, lane):
    """Check Instagram and keep an absent old send quarantined in story history."""
    from tools.tech_history_state import find_published

    if not record or record.get("state") != "publishing":
        return False
    marker = record.get("marker")
    digest = record.get("caption_digest")
    if not marker or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return False
    with read_check("legacy_instagram_receipt"):
        media_id = find_published(marker, caption_digest=digest)
    if media_id:
        raise manual_reel.Held(f"legacy_instagram_receipt_matched_{day}-{lane}")
    print(f"ONE_BUTTON_HOT legacy_instagram_receipt=absent story_quarantined={day}-{lane}", flush=True)
    return True


def account_snapshot(token, at, *, preflight_only=False, fresh_hot=False):
    from tools import evening_publish, instagram_graph, reel_pacing
    from tools.delivery_queue import DeliveryQueue
    from tools.tech_drawn_state import TechDrawnLedger

    if not preflight_only:
        require_enabled(at)
    account_id = os.getenv("IG_GRAPH_USER_ID", "").strip()
    if not re.fullmatch("[0-9]+", account_id):
        raise manual_reel.Held("instagram_account_unconfigured")
    with read_check("instagram_account"):
        identity = instagram_graph._receipt_request(account_id, {"fields": "id,username"})
    if identity.get("id") != account_id or identity.get("username") != ACCOUNT:
        raise manual_reel.Held("wrong_instagram_account")
    day = at.date().isoformat()
    with read_check("legacy_publication_history"):
        own, _ = evening_publish.ledger_for("daily_news", token, slot="hot").read(day)
        if own and (not fresh_hot or not preflight_only or own.get("state") != "published"):
            raise manual_reel.Held("hot_has_existing_intent_or_receipt")
        receipts = (manual_reel.ledger_preflight(token, day, "hot", fresh_hot=True) if fresh_hot else
                    manual_reel.ledger_preflight(token, day, "hot", inspect_dispatch=inspect_legacy_dispatch))
        for stamp in (day, (at.date() - timedelta(days=1)).isoformat()):
            drawn, _ = TechDrawnLedger(token).read(stamp)
            queued, _ = DeliveryQueue(token).read(f"{stamp}-tech_drawn")
            if ((drawn or {}).get("state") == "publishing" or ((queued or {}).get("state") == "queued"
                    and (queued.get("dispatches") or queued.get("lease_until")))):
                raise manual_reel.Held("legacy_drawn_delivery_needs_reconciliation")
            if stamp == day and (drawn or {}).get("state") == "published":
                receipts.append(drawn)
    if fresh_hot:
        from tools.fresh_hot_send import recent_run_receipts
        with read_check("fresh_hot_run_history"):
            receipts.extend(recent_run_receipts(token, day))
    with read_check("instagram_media_history"):
        media = instagram_graph.recent_reel_receipts(at - timedelta(days=7), include_feed=True)
        manual_reel.check_account(at, {"sources": []}, durable=receipts, media=reel_receipts(media),
                                  enforce_time=False, enforce_cap=not fresh_hot)
    return media, receipts


def context(token, at, *, verify_only=False, fresh_hot=False):
    from tools.dec23_unknown_fence import require_preflight

    # Story selection and rendering are preparatory. The candidate-aware live
    # decision runs after the same-run export is verified in submit().
    if not fresh_hot:
        require_preflight(token, mode="private")
    from tools.reel_cover_colors import plan
    from tools.run_evening_briefing_job import recent_story_context

    if not verify_only:
        require_enabled(at)
    with read_check("one_post_marker"):
        if not (fresh_hot and verify_only):
            check_send_entry(token, at, fresh_hot=fresh_hot)
    with read_check("approved_music"):
        music_file(fresh_hot=fresh_hot)
    options = {"fresh_hot": True} if fresh_hot else {}
    media, receipts = account_snapshot(token, at, preflight_only=verify_only, **options)
    day = at.date().isoformat()
    if fresh_hot and not verify_only:
        from tools.reel_pacing import fresh_hot_ready_at

        with read_check("shared_publication_clock"):
            if due := fresh_hot_ready_at(token, now=now(), day=day, candidate={}):
                raise manual_reel.Held("minimum_publish_gap", due)
    with read_check("cover_history"):
        color = plan(token, f"{day}-hot", **options)
        if not color:
            raise manual_reel.Held("cover_rotation_unavailable")
    with read_check("shared_story_history"):
        known = shared_stories(token, at, **options) + account_stories(media)
        # The Dec 23 attempt remains permanently excluded as a story lineage,
        # even after its delivery reservation is retired. This is local,
        # non-authoritative selection context; send eligibility is checked
        # independently against the current incident record in submit().
        from tools.dec23_unknown_fence import DEVELOPMENT_MATCHING

        prior = DEVELOPMENT_MATCHING["legacy_normalized_story"]
        prior_urls = [item["url"] for item in DEVELOPMENT_MATCHING["queue_source_titles"]]
        known.append(story_claims.development(
            urls=prior_urls,
            title=prior["title"], narration=prior["narration"]))
    stories = recent_story_context(token, day, "daily_news", slot="hot")
    if fresh_hot:
        stories.extend(receipts)
    prior_story = {"title": prior["title"], "narration": prior["narration"],
                   "editorial_sources": [{"url": url} for url in prior_urls]}
    own_recent = sorted([*stories, *receipts], key=lambda row: row.get("published_at") or row.get("created_at", ""),
                        reverse=True)
    return {"date": day, "cover": color, "known": known,
            "previous": [prior_story, *[{"title": row.get("title", ""), "narration": row.get("narration", ""),
                          "editorial_sources": row.get("editorial_sources", [])} for row in stories]],
            "last_track": next((row["nautico_music"]["track"] for row in own_recent
                                if isinstance(row.get("nautico_music"), dict)), None),
            "previous_meme_art": sorted({row["white_meme_art"] for row in receipts
                                         if row.get("date") == day and row.get("white_meme_art")})}


def receipt(token, run_id, day, *, fresh_hot=False):
    from tools.evening_publish import ledger_for, reconcile
    from tools.fresh_hot_send import run_scope
    from contextlib import nullcontext

    with run_scope(run_id) if fresh_hot else nullcontext():
        row, _ = ledger_for("daily_news", token, slot="hot").read(day)
        if not row or row.get("one_button_run_id") != run_id:
            raise manual_reel.Held("same_run_receipt_unavailable")
        if fresh_hot and row.get("state") == "not_published" and row.get("qa_reason"):
            raise manual_reel.Held(row["qa_reason"])
        if row["state"] == "published" and row.get("instagram_reel_permalink"):
            return confirmed(row)
        return confirmed(reconcile(day, token, edition="daily_news", slot="hot") or {})


def confirmed(row):
    link = row.get("instagram_reel_permalink", "")
    if (not row.get("instagram_reel_media_id") or not re.fullmatch(
            r"https://www\.instagram\.com/(?:cronispherenews/)?(?:p|reel)/[A-Za-z0-9_-]+/?", link)):
        raise manual_reel.Held("instagram_permalink_unconfirmed")
    return {"published": True, "instagram_reel_media_id": row["instagram_reel_media_id"],
            "instagram_reel_permalink": link}


def hot_archive_limits(folder):
    optional = {hot_photo_opener.FILENAME: hot_photo_opener.LIMIT} if (folder / hot_photo_opener.FILENAME).exists() else {}
    from tools.source_explainer_card import archive_limits
    from tools.fresh_hot_v3 import ARCHIVE_LIMITS

    v3 = ARCHIVE_LIMITS if (folder / "fresh_hot_v3.html").is_file() else {}
    return {**render_reel_preview.LIMITS, **optional, **archive_limits(folder), **v3}


def hot_archive_optional_limits(pack):
    from tools.source_explainer_card import archive_limits_from_zip
    from tools.fresh_hot_v3 import ARCHIVE_LIMITS

    pack.seek(0)
    cards = archive_limits_from_zip(pack)
    pack.seek(0)
    return {hot_photo_opener.FILENAME: hot_photo_opener.LIMIT, **cards, **ARCHIVE_LIMITS}


def unpack_hot_archive(pack, folder, run_id, day):
    """Validate and extract the exact declared Hot export and source-card sidecars."""
    optional = hot_archive_optional_limits(pack)
    max_total = render_reel_preview.MAX_UPLOAD + hot_photo_opener.LIMIT
    from tools.source_explainer_card import MAX_TOTAL_BYTES

    max_total += MAX_TOTAL_BYTES
    from tools.fresh_hot_v3 import ARCHIVE_LIMITS
    max_total += sum(ARCHIVE_LIMITS.values())
    pack.seek(0)
    manifest = render_reel_preview.archive_manifest(
        pack, run_id, optional=optional,
        required_optional={name for name in optional if name.startswith("source_explainer_")},
        max_total_bytes=max_total)
    if manifest.get("date") != day or manifest.get("slot") != "hot":
        raise manual_reel.Held("archive_is_not_this_run")
    pack.seek(0)
    with ZipFile(pack) as archive:
        for name in manifest["files"]:
            if Path(name).name != name:
                raise manual_reel.Held("invalid_same_run_archive")
            with archive.open(name) as source, (Path(folder) / name).open("xb") as target:
                shutil.copyfileobj(source, target, length=256 * 1024)
    return manifest


def check_binding(folder, manifest, day, run_id):
    if (manifest.get("run_id"), manifest.get("date"), manifest.get("slot")) != (run_id, day, "hot"):
        raise manual_reel.Held("archive_is_not_this_run")
    if binding(folder, day, "hot", run_id, limits=hot_archive_limits(folder)) != manifest:
        raise manual_reel.Held("same_run_export_bytes_changed")


def check_export(folder, day, run_id):
    from tools import evening_publish, white_story

    artifact = evening_publish.validate_artifact(folder, day, edition="daily_news", slot="hot")
    script, quality = artifact["script"], artifact["quality"]
    if (script.get("one_button_hot") != white_story.HOT_MEME or script.get("locked_preview")
            or quality.get("render_run_id") != run_id or script.get("replay")):
        raise manual_reel.Held("expected_current_same_run_white_meme")
    manual_reel.require_format(artifact, publish=True)
    verify_music(folder, artifact)
    return artifact


from tools.fresh_hot_send import scoped_submit


@scoped_submit
def submit(folder, manifest, token, run_id, *, caller_check, fresh_hot=False):
    from tools import evening_publish, instagram_graph
    from tools import fresh_hot_send, reel_pacing

    at = now()
    require_enabled(at)
    day = fresh_hot_send.day_for(at)

    def exact():
        caller_check()
        current = now()
        require_enabled(current)
        if fresh_hot:
            fresh_hot_send.require_live(current, day)
        check_binding(folder, manifest, day, run_id)

    exact()
    if fresh_hot:
        daily = fresh_hot_send.RunSend(token)
        daily.check(day)
    options = {"fresh_hot": True} if fresh_hot else {}
    media, durable = account_snapshot(token, at, **options)
    artifact = check_export(folder, day, run_id)
    script = artifact["script"]
    from tools.reel_formats import marker_for
    candidate = {
        "script": script,
        "marker": marker_for(day, "daily_news", slot="hot"),
        "caption_digest": sha256(artifact["caption"].strip().encode()).hexdigest(),
        "video_sha256": artifact["quality"].get("sha256"),
        "cover_sha256": artifact["quality"].get("cover_sha256"),
    }
    incident_preflight(token, candidate, **options)
    if overlap(script["sources"], shared_stories(token, at, **options) + account_stories(media)):
        raise manual_reel.Held("development_already_published")
    manual_reel.check_account(at, script, durable=durable, media=reel_receipts(media),
                              enforce_time=False, enforce_cap=not fresh_hot)
    exact()
    if fresh_hot:
        manifest_sha = one_reel_pilot.manifest_digest(manifest)
        # Serialize different runs before consuming a run marker, so a losing
        # clock race cannot leave a phantom unresolved provider attempt.
        if due := reel_pacing.fresh_hot_ready_at(token, now=now(), day=day, candidate=candidate,
                                                 manifest_sha256=manifest_sha):
            raise manual_reel.Held("minimum_publish_gap", due)
        scope = daily.reserve(day, run_id, manifest_sha, now())
    else:
        ledger, already_taken = first_marker(token)
        if already_taken:
            raise manual_reel.Held("one_post_marker_exists")

    def fence(intent=None):
        exact()
        # A second candidate-aware lookup is required immediately before the
        # one-post marker can be consumed at the provider checkpoint.
        incident_preflight(token, candidate, **options)
        current = now()
        recent = instagram_graph.recent_reel_receipts(current - timedelta(days=7), include_feed=True)
        if overlap(script["sources"], account_stories(recent)):
            raise manual_reel.Held("development_already_published")
        manual_reel.check_account(now(), script, durable=durable, media=reel_receipts(recent),
                                  enforce_time=False, enforce_cap=not fresh_hot)
        exact()
        if fresh_hot:
            daily.check(day, owned=scope, intent=intent)
            reel_pacing.require_reservation(token, fresh_hot_send.episode_key(day), now=now(), fresh_owner=manifest_sha)
            exact()
            return
        ledger.consume({"route": ROUTE_ID,
                                "run_id": run_id, "slot": "hot", "date": day,
                                "manifest_sha256": one_reel_pilot.manifest_digest(manifest)}, run_id, run_id)
        # Revalidate the exact caller and immutable export after consuming the
        # one-post marker, immediately before evening_publish reaches Meta.
        exact()

    try:
        publish_options = {**options, "fresh_hot_manifest_sha256": manifest_sha} if fresh_hot else options
        result = evening_publish.publish(folder, day, token, manual=True, slot="hot",
                                         one_button_before_provider=fence, **publish_options)
        return confirmed(result)
    except Exception as exc:
        if fresh_hot and isinstance(exc, manual_reel.Held):
            if exc.reason == "development_already_published":
                raise manual_reel.Held("fresh_hot_reserved_story_now_duplicate") from None
            raise
        # Read back the exact media receipt. Never submit the archive or call
        # media_publish a second time, including on an ambiguous transport failure.
        try:
            return receipt(token, run_id, day, **({"fresh_hot": True} if fresh_hot else {}))
        except Exception:
            raise manual_reel.Held("send_not_confirmed_reconcile_before_any_new_send") from None


def register(app, publish_lock, *, fresh_hot=False):
    from flask import Blueprint, jsonify, request, send_file

    receiver = Blueprint("fresh_hot_reel", __name__) if fresh_hot else app
    route = FRESH_ROUTE if fresh_hot else ROUTE
    live_audience = FRESH_AUDIENCE if fresh_hot else AUDIENCE
    check_audience = FRESH_CHECK_AUDIENCE if fresh_hot else CHECK_AUDIENCE
    workflow = FRESH_WORKFLOW if fresh_hot else WORKFLOW
    options = {"fresh_hot": True} if fresh_hot else {}

    def authorized(run_id, *, audience=live_audience):
        try:
            require_run_id(run_id)
        except ValueError:
            return False
        scheme, _, bearer = request.headers.get("Authorization", "").partition(" ")
        valid = (not request.args and scheme.lower() == "bearer"
                 and render_reel_preview.authorized_action(
                     bearer, run_id, os.getenv("RENDER_GIT_COMMIT"), audience=audience,
                     workflow=workflow, environment=ENVIRONMENT, actor_id=OWNER_ACTOR_ID))
        if valid and audience == live_audience:
            from flask import g
            g.one_button_hot_run_id = run_id
            if fresh_hot:
                g.fresh_hot_run_id = run_id
        return valid

    def held(exc):
        return jsonify({"held": True, "reason": exc.reason, "not_before": exc.not_before}), 409

    def failure():
        return jsonify({"held": True, "reason": "receiver_could_not_verify_safe_delivery"}), 503

    @receiver.get(route + "/status")
    def status():
        return jsonify({"enabled": enabled(), "commit": os.getenv("RENDER_GIT_COMMIT")})

    @receiver.put(route + "/approved-music")
    def load_approved_music():
        secret = os.getenv("DASHBOARD_SECRET", "").encode()
        supplied = request.headers.get("X-Dashboard-Secret", "").encode()
        if not secret or not compare_digest(secret, supplied):
            return jsonify({"ok": False}), 404
        if request.mimetype != "application/zip" or request.content_length != KIT_BYTES:
            return jsonify({"ok": False}), 400
        folder = EPHEMERAL_KIT.parent
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=folder) as pending:
            shutil.copyfileobj(request.stream, pending, length=256 * 1024)
            pending.seek(0)
            if sha256(pending.read()).hexdigest() != KIT_SHA:
                return jsonify({"ok": False}), 400
            # No readable path until an entire approved file has been checked.
            ready = Path(pending.name).with_suffix(".ready")
            os.link(pending.name, ready)
            ready.replace(EPHEMERAL_KIT)
        return jsonify({"stored": True, "sha256": KIT_SHA})

    @receiver.get(route + "/<run_id>/no-send")
    def preflight_no_send(run_id):
        if not authorized(run_id, audience=check_audience):
            return jsonify({"ok": False}), 404
        try:
            policy = context(state_token(), now(), verify_only=True, **options)
            response = jsonify({**policy, "account": ACCOUNT, "send_attempted": False,
                                "commit": os.getenv("RENDER_GIT_COMMIT")})
            response.headers["Cache-Control"] = "private, no-store"
            return response
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()

    @receiver.get(route + "/<run_id>/no-send/music")
    def check_music(run_id):
        if not authorized(run_id, audience=check_audience):
            return jsonify({"ok": False}), 404
        try:
            response = send_file(music_file(fresh_hot=fresh_hot), conditional=False, etag=False)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()

    @contextmanager
    def checked_archive(run_id, *, parent=None):
        length = request.content_length
        from tools.source_explainer_card import MAX_TOTAL_BYTES
        from tools.fresh_hot_v3 import ARCHIVE_LIMITS

        limit = render_reel_preview.MAX_UPLOAD + hot_photo_opener.LIMIT + MAX_TOTAL_BYTES + sum(ARCHIVE_LIMITS.values())
        if request.mimetype != "application/zip" or not length or length > limit:
            raise manual_reel.Held("invalid_export_upload_size_or_type")
        with TemporaryFile() as pack:
            shutil.copyfileobj(request.stream, pack, length=256 * 1024)
            if pack.tell() != length:
                raise manual_reel.Held("incomplete_export_upload")
            pack.seek(0)
            with TemporaryDirectory(prefix="one-button-", dir=parent) as temporary:
                folder = Path(temporary)
                try:
                    day = now().date().isoformat()
                    manifest = unpack_hot_archive(pack, folder, run_id, day)
                except (BadZipFile, ValueError):
                    raise manual_reel.Held("invalid_same_run_archive") from None
                yield folder, manifest

    @receiver.post(route + "/<run_id>/no-send/export")
    def inspect_export(run_id):
        if not authorized(run_id, audience=check_audience):
            return jsonify({"ok": False}), 404
        try:
            with read_check("uploaded_white_meme_export"):
                with checked_archive(run_id) as (folder, manifest):
                    day = now().date().isoformat()
                    check_binding(folder, manifest, day, run_id)
                    check_export(folder, day, run_id)
            return jsonify({"checked": True, "send_attempted": False, "run_id": run_id,
                            "manifest_sha256": one_reel_pilot.manifest_digest(manifest),
                            "commit": os.getenv("RENDER_GIT_COMMIT")})
        except manual_reel.Held as exc:
            return held(exc)

    @receiver.get(route + "/<run_id>/context")
    def read_context(run_id):
        if not authorized(run_id):
            return jsonify({"ok": False}), 404
        try:
            require_enabled()
            result = jsonify(context(state_token(), now(), **options))
            result.headers["Cache-Control"] = "private, no-store"
            return result
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()

    @receiver.get(route + "/<run_id>/music")
    def get_music(run_id):
        if not authorized(run_id):
            return jsonify({"ok": False}), 404
        try:
            require_enabled()
            check_send_entry(state_token(), now(), fresh_hot=fresh_hot)
            result = send_file(music_file(fresh_hot=fresh_hot), as_attachment=True, conditional=False, etag=False)
            result.headers["Cache-Control"] = "private, no-store"
            return result
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()

    @receiver.get(route + "/<run_id>/receipt")
    def get_receipt(run_id):
        if not authorized(run_id):
            return jsonify({"ok": False}), 404
        try:
            token, current = state_token(), now()
            try:
                result = receipt(token, run_id, current.date().isoformat(),
                                 **({"fresh_hot": True} if fresh_hot else {}))
            except manual_reel.Held as exc:
                if not fresh_hot or exc.reason != "same_run_receipt_unavailable":
                    raise
                result = receipt(token, run_id, (current.date() - timedelta(days=1)).isoformat(), fresh_hot=True)
            return jsonify(result)
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()

    @receiver.post(route + "/<run_id>/send")
    def send(run_id):
        if not authorized(run_id):
            return jsonify({"ok": False}), 404
        if not publish_lock.acquire(blocking=False):
            return held(manual_reel.Held("publisher_busy"))
        try:
            require_enabled()
            token = state_token()
            check_send_entry(token, now(), fresh_hot=fresh_hot)
            # Only live sends need Instagram's authenticated media route.
            parent = Path("output/evening_briefing")
            parent.mkdir(parents=True, exist_ok=True)
            with checked_archive(run_id, parent=parent) as (folder, manifest):
                def exact_caller():
                    from flask import g
                    if getattr(g, "one_button_hot_run_id", None) != run_id:
                        raise manual_reel.Held("one_button_hot_caller_unverified")
                return jsonify(submit(folder, manifest, token, run_id, caller_check=exact_caller, **options))
        except manual_reel.Held as exc:
            return held(exc)
        except Exception:
            return failure()
        finally:
            publish_lock.release()

    if fresh_hot:
        app.register_blueprint(receiver)


class Worker:
    def __init__(self, run_id, *, verify_only=False):
        require_run_id(run_id)
        self.run_id = run_id
        self.fresh_hot = fresh_hot = os.getenv("GITHUB_WORKFLOW_REF") == FRESH_WORKFLOW
        if fresh_hot:
            self.audience = FRESH_CHECK_AUDIENCE if verify_only else FRESH_AUDIENCE
        else:
            self.audience = CHECK_AUDIENCE if verify_only else AUDIENCE
        base = render_reel_preview.RenderReels(os.environ["REEL_PREVIEW_RENDER_URL"]).base
        self.root = f"{base}{FRESH_ROUTE if fresh_hot else ROUTE}/{run_id}"

    def request(self, method, path, **kwargs):
        with requests.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], params={"audience": self.audience},
                          headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]},
                          allow_redirects=False, timeout=(5, 15)) as token:
            token.raise_for_status()
            bearer = token.json()["value"]
        return requests.request(method, self.root + path, headers={
            "Authorization": "Bearer " + bearer, **kwargs.pop("headers", {}),
        }, allow_redirects=False, timeout=(10, 300), **kwargs)

    def info(self, path):
        with self.request("GET", path) as response:
            return outcome(response)

    def music(self, path="/music"):
        with self.request("GET", path, stream=True) as response:
            if not response.ok:
                outcome(response)
            payload = bytearray()
            for chunk in response.iter_content(256 * 1024):
                payload.extend(chunk)
                if len(payload) > KIT_LIMIT:
                    raise manual_reel.Held("approved_nautico_kit_too_large")
            return bytes(payload)

    def verify_export(self, folder, day):
        limits = hot_archive_limits(folder)
        manifest = binding(folder, day, "hot", self.run_id, limits=limits)
        expected = {"checked": True, "send_attempted": False, "run_id": self.run_id,
                    "commit": os.environ["GITHUB_SHA"], "manifest_sha256": one_reel_pilot.manifest_digest(manifest)}
        with TemporaryFile() as pack:
            write_archive(pack, folder, day, "hot", self.run_id, limits=limits)
            pack.seek(0)
            with self.request("POST", "/no-send/export", data=pack, headers={"Content-Type": "application/zip"}) as response:
                if outcome(response) != expected:
                    raise manual_reel.Held("same_run_export_check_unverified")
        return expected

    def confirm_receipt(self):
        """Read only: allow Render/Graph receipt reconciliation to finish after a send."""
        import time

        if not getattr(self, "fresh_hot", False):
            return confirmed(self.info("/receipt"))
        deadline = time.monotonic() + 450
        retryable = {"same_run_receipt_unavailable", "instagram_permalink_unconfirmed",
                     "receiver_could_not_verify_safe_delivery", "send_not_confirmed_reconcile_before_any_new_send"}
        while True:
            try:
                return confirmed(self.info("/receipt"))
            except manual_reel.Held as exc:
                if exc.reason not in retryable:
                    raise
            except requests.RequestException:
                pass  # A receipt GET can be retried; no POST is repeated.
            if time.monotonic() >= deadline:
                raise manual_reel.Held("send_not_confirmed_reconcile_before_any_new_send") from None
            time.sleep(min(15, max(0, deadline - time.monotonic())))

    def deliver(self, folder, day):
        with TemporaryFile() as pack:
            write_archive(pack, folder, day, "hot", self.run_id, limits=hot_archive_limits(folder))
            pack.seek(0)
            try:
                with self.request("POST", "/send", data=pack, headers={"Content-Type": "application/zip"}) as response:
                    result = outcome(response)
                return confirmed(result)
            except (requests.RequestException, ValueError):
                return self.confirm_receipt()
            except manual_reel.Held as exc:
                if exc.reason in {"send_not_confirmed_reconcile_before_any_new_send",
                                  "receiver_could_not_verify_safe_delivery", "instagram_permalink_unconfirmed"}:
                    return self.confirm_receipt()
                raise


def outcome(response):
    result = response.json()
    if not response.ok:
        raise manual_reel.Held(result.get("reason", "receiver_blocked"),
                               datetime.fromisoformat(result["not_before"]) if result.get("not_before") else None)
    return result


def build(folder, sources, context, kit):
    from tools import evening_publish, evening_render, evening_script, white_story
    from tools.white_opening_preflight import OpeningVisualUnfilmable, prepare_white_opening, prepare_fresh_hot_opening
    from tools.openrouter_client import ReviewUnavailable

    day = context["date"]
    yesterday = manual_reel.previous_day_reporting(sources, day)
    writer = partial(evening_script.build_script, slot="hot", hot_slot=True, word_target=72, correction=(
        "Use both newsrooms and explain the single event they corroborate. Open with a factual sentence "
        "of at most 18 words about who did what. Put the practical consequence in the next sentence. "
        "Write each sentence in your own words and keep quotations in the evidence only. "
        "Describe a physical subject we can actually film. Use at most two useful sourced figures. "
        "For a consumer subscription change, give only the current advertised fee and billing interval. "
        "Leave old prices, price differences and internal cost estimates out of the Reel. For a traded market price, "
        "cite the date or time appearing alongside that figure in the exact evidence quote, or omit the figure. "
        "Publication metadata and the editorial date cannot supply a missing date inside evidence. "
        "Apply that rule to headlines and captions too. Keep technical qualifications."
        + (" These reports were published yesterday in Toronto. Say so when timing matters; do not say the event "
           "happened today, just now, or is breaking." if yesterday else "")))
    try:
        script = writer(sources, day, folder / "writing")
    except ReviewUnavailable as exc:
        raise ScriptReviewHeld(exc) from None
    script.update(slot="hot", manual_reel=manual_reel.VERSION, one_button_hot=white_story.HOT_MEME,
                  presentation=white_story.FORMAT, rotating_photo_card=context["cover"],
                  white_story_meme_hold=white_story.EXTENDED_MEME_HOLD, delivery_queue_id=day + "-hot",
                  previous_meme_art=context["previous_meme_art"],
                  hot_meme_picker=white_story_meme.HOT_PICKER)
    if context.get("forced_urls"):
        script.update(fresh_hot_forced=True, forced_urls=list(context["forced_urls"]))
    if yesterday:
        script["fresh_hot_source_window"] = manual_reel.YESTERDAY_FALLBACK
    from tools import hot_editorial
    if style := os.getenv("CRONISPHERE_HOT_EDITORIAL_STYLE", hot_editorial.CURRENT
                         if os.getenv("GITHUB_WORKFLOW_REF") == FRESH_WORKFLOW else ""):
        script[hot_editorial.FIELD] = style
        hot_editorial.active(script)
        if style == hot_editorial.CURRENT:
            script["fresh_hot_ending"] = hot_editorial.ENDING
    if os.getenv("GITHUB_WORKFLOW_REF") == FRESH_WORKFLOW:
        script["fresh_hot_music"] = nautico_music.SINGLE_VERSION
    v3 = os.getenv("FRESH_HOT_ENGINE") == "v3"
    if v3:
        script["fresh_hot_engine"] = "v3"
    opening_still = None
    if v3:
        script = prepare_fresh_hot_opening(script, folder)
        try:
            opening_still = hot_photo_opener.prepare(script, folder)
        except OpeningVisualUnfilmable:
            print("::warning::Fresh Hot v3 has no licensed opener photo; using vector breaking_hero", flush=True)
        from tools.fresh_hot_v3 import render as render_v3
        render_v3(script, folder, music_kit=kit, last_track=context["last_track"],
                  opening_still=opening_still)
    else:
        try:
            script = prepare_white_opening(script, folder, slot="hot")
        except OpeningVisualUnfilmable:
            opening_still = hot_photo_opener.prepare(script, folder)
        options = {"opening_still": opening_still} if opening_still is not None else {}
        evening_render.render(script, folder, music_kit=kit, last_track=context["last_track"], **options)
    artifact = evening_publish.validate_artifact(folder, day, edition="daily_news", slot="hot")
    manual_reel.require_format(artifact, publish=True)


def run(worker, *, verify_only=False):
    from tools.daily_news_sources import parse_source_urls

    raw_urls = os.getenv("CRONISPHERE_FORCED_STORY_URLS", "").strip()
    single_source = os.getenv("CRONISPHERE_FORCED_SINGLE_SOURCE", "").lower() == "true"
    try:
        forced_urls = parse_source_urls(raw_urls, single_source=single_source) if raw_urls else None
    except ValueError as exc:
        raise manual_reel.Held(str(exc)) from None
    policy = worker.info("/no-send" if verify_only else "/context")
    if verify_only and (policy.get("account") != ACCOUNT or policy.get("send_attempted") is not False
                        or not policy.get("commit") or policy["commit"] != os.getenv("GITHUB_SHA")):
        raise manual_reel.Held("one_button_hot_preflight_unverified")
    kit = worker.music("/no-send/music") if verify_only else worker.music()
    if verify_only:
        print("Verified Instagram account, history and pinned Nautico kit. Starting same-run export check.", flush=True)
    complete = worker.verify_export if verify_only else worker.deliver
    if forced_urls:
        return build_hot_candidate({**policy, "forced_urls": forced_urls}, kit, complete,
                                   attempts=1, forced_urls=forced_urls, single_source=single_source)
    if worker.fresh_hot is True:
        return build_hot_candidate(policy, kit, complete, attempts=4)
    return build_hot_candidate(policy, kit, complete)


def build_hot_candidate(policy, kit, complete, *, attempts=5, forced_urls=None, single_source=False):
    """Select and build; the caller owns completion and any delivery authority."""
    from tools.daily_news_sources import (IneligibleReport, NoEligibleSourcePair, collect_explicit_reports, collect_fresh_reports,
                                          shared_development_words, validate_report)
    from tools.evening_script import EditorialRejected
    from tools.prepublish_qa import QARejected
    from tools.video_briefing import SpeechUnavailable
    from tools.white_footage import FootageMetadataNoMatch

    day = policy["date"]
    known = list(policy["known"])
    attempted_urls = set()
    if forced_urls:
        attempts = 1
    quality_attempt = 0
    selected = 0
    while quality_attempt < attempts:
        try:
            collected_at = now()
            if forced_urls:
                sources = collect_explicit_reports(forced_urls, day, now=collected_at,
                    previous_reel=policy.get("previous_reel", ""), excluded_urls=tuple(sorted(attempted_urls)),
                    recent_stories=policy["previous"], single_source=single_source)
                for source in sources:
                    validate_report(source, day, now=collected_at, allow_previous_day=True)
                if overlap(sources, known):
                    raise manual_reel.Held("development_already_published")
            else:
                sources = collect_fresh_reports(day, "daily_news", recent_stories=policy["previous"],
                    excluded_urls=tuple(sorted(attempted_urls)), now=collected_at,
                    pair_validator=lambda pair: manual_reel.has_today_reporting(pair, day)
                    and not overlap(pair, known)
                    and (len(pair) == 1 or len(shared_development_words(*pair)) >= 3),
                    fallback_pair_validator=lambda pair: manual_reel.previous_day_reporting(pair, day)
                    and not overlap(pair, known)
                    and (len(pair) == 1 or len(shared_development_words(*pair)) >= 3),
                    allow_single_source=True, prefer_corroborated=True)
        except NoEligibleSourcePair as exc:
            reason = str(exc) if forced_urls else (
                "no_alternative_eligible_story" if selected else "no_fresh_eligible_story")
            raise manual_reel.Held(reason) from None
        except (ValueError, RuntimeError) as exc:
            if not forced_urls:
                raise
            raise manual_reel.Held(str(exc)) from None
        known.append(story_claims.development(sources))
        attempted_urls.update(source["url"] for source in sources)
        selected += 1
        if not filmable_story_subject(sources):
            print(f"Hot candidate {selected} skipped: no_filmable_subject", flush=True)
            if forced_urls:
                raise manual_reel.Held("no_filmable_subject")
            continue
        quality_attempt += 1
        try:
            with TemporaryDirectory(prefix="cronisphere-one-button-") as out:
                folder = Path(out)
                build(folder, sources, policy, kit)
                return complete(folder, day)
        except (EditorialRejected, FootageMetadataNoMatch, IneligibleReport, QARejected) as exc:
            detail = " ".join(str(exc).split())[:500]
            if isinstance(exc, FootageMetadataNoMatch):
                detail = f"scene={exc.scene} reason={exc.reason}"
            print(f"Hot candidate {selected} held: {type(exc).__name__} detail={detail}", flush=True)
            if quality_attempt == attempts:
                raise manual_reel.Held("no_checked_story_after_quality_checks") from exc
        except SpeechUnavailable as exc:
            print(f"HOT_VOICE_UNAVAILABLE candidate={selected} detail={type(exc).__name__}", flush=True)
            raise manual_reel.Held("speech_service_unavailable_after_three_attempts") from None
        except manual_reel.Held as exc:
            if quality_attempt == attempts or exc.reason != "development_already_published":
                raise
        except Exception as exc:
            detail = " ".join(str(exc).split())[:500]
            print(f"Hot candidate {selected} crashed: {type(exc).__name__} detail={detail}", flush=True)
            raise


def filmable_story_subject(sources):
    """Cheap source-only check before spending a script generation."""
    from tools.manual_reel_still import evidence_subject_queries
    from tools.white_footage import WHITE_METADATA_METHOD, concrete_subject_plan, grounded_category_queries

    if not all(source.get("text") for source in sources):
        return True  # Incomplete mocked sources still reach the existing hard validation.
    title = " ".join(source.get("title", "") for source in sources)
    evidence = " ".join(source["text"][:400] for source in sources)
    scene = {"narration": title, "visual_query": title, "evidence": [{"quote": evidence}]}
    if concrete_subject_plan(scene, method=WHITE_METADATA_METHOD):
        return True
    queries = evidence_subject_queries(scene)
    queries.extend((query, (noun,)) for noun, query in grounded_category_queries(scene, evidence))
    return any(concrete_subject_plan({**scene, "visual_query": query, "visual_queries": [(query, anchors)]},
                                     method=WHITE_METADATA_METHOD) for query, anchors in queries)


def main():
    from tools.reel_run_result import emit

    try:
        verify_only = os.getenv("CRONISPHERE_ONE_BUTTON_VERIFY_ONLY") == "true"
        if not os.getenv("GROQ_API_KEY", "").strip():
            print("Groq fallback is not configured.", flush=True)
        worker = Worker(os.environ["GITHUB_RUN_ID"], verify_only=verify_only)
        result = run(worker, verify_only=verify_only)
    except manual_reel.Held as exc:
        line = f"HELD {exc.reason}"
        if isinstance(exc, ScriptReviewHeld) and exc.provider_fields:
            line += " " + " ".join(exc.provider_fields)
        if exc.not_before:
            line += f" not_before={exc.not_before}"
        emit(line)
        raise SystemExit(2) from None
    if verify_only:
        emit("VERIFIED same-run White Meme video, JPEG cover, caption and Nautico mix on Render. No send attempted.")
    else:
        emit(f"PUBLISHED {result['instagram_reel_permalink']}")


if __name__ == "__main__":
    main()
