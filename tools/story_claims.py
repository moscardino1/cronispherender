"""One CAS document for Hot and Daily Brief development and send ownership."""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

from tools.publishing_window import NEWS_SLOTS, TZ
from tools.reel_delivery_policy import stale_news
from tools.tech_history_state import HistoryLedger

CAPABILITY = "news-story-claims-v1"
PATH = "/contents/news-story-claims/v1.json"
CAS_ATTEMPTS = 4
HISTORY_DAYS = 7
MAX_RECORDS = 160
MAX_BYTES = 700_000
STATES = frozenset({"legacy", "reserved", "bound", "sending", "published", "rejected", "retired"})


class ClaimBlocked(RuntimeError):
    """The story, state, or export cannot safely proceed."""


def enabled(slot):
    return slot in NEWS_SLOTS and os.getenv("NEWS_STORY_CLAIMS") == "1"


def current_time():
    return datetime.now(TZ)


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def identity(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or not parts.path or parts.username or parts.password:
        raise ClaimBlocked("Unverifiable News source URL")
    return parts.hostname.lower().removeprefix("www.") + (parts.path.rstrip("/") or "/")


def development(sources=(), *, urls=(), title="", narration="", caption_only=False):
    reports = [{"title": source["title"], "url": source["url"]} for source in sources]
    refs = sorted({identity(url) for url in [*urls, *(source["url"] for source in reports)]})
    if (not refs and not caption_only) or not (reports or title or narration):
        raise ClaimBlocked("News intent lacks identifiable reporting")
    if any(not source["title"].strip() for source in reports):
        raise ClaimBlocked("News source lacks a title")
    return {"reports": reports, "refs": refs, "title": title,
            "narration": re.split(r"[.!?]", narration, maxsplit=1)[0]}


def same_development(left, right):
    from tools.daily_news_sources import repeated_story, shared_development_words

    if set(left["refs"]) & set(right["refs"]):
        return True

    def references(item):
        return [{"title": report["title"]} for report in item["reports"]] + [
            {"title": item["title"], "narration": item["narration"]}]

    return (any(repeated_story({"title": item["title"]}, references(right)) for item in references(left))
            or any(repeated_story({"title": item["title"]}, references(left)) for item in references(right))
            or any(len(shared_development_words(a, b)) >= 3 for a in left["reports"] for b in right["reports"]))


def artifact_binding(folder):
    from tools.evening_publish import FILES

    def file_hash(path):
        digest = sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    fields = FILES
    if (Path(folder) / "hot-candidate.json").is_file():
        from tools.hot_white_canary import MEDIA, files

        fields = {**files(), **{key: field for key, field in MEDIA.items()
                                if (Path(folder) / field[0]).is_file()}}
    return {name: file_hash(Path(folder) / path)
            for name, (path, _) in fields.items()}


def require_eligible(day, slot, now, *, queued=False, replay=False):
    if slot not in NEWS_SLOTS:
        raise ClaimBlocked("Only Hot and Daily Brief share News claims")
    age = (now.astimezone(TZ).date() - date.fromisoformat(day)).days
    if queued:
        eligible = not stale_news({"date": day, "slot": slot}, now)
    else:
        eligible = age in (1, 2) if replay else age == 0
    if not eligible:
        raise ClaimBlocked("News claim is outside its eligible editorial date")


class GitHubClaims(HistoryLedger):
    """Read one snapshot at bootstrap. All subsequent writers use its blob SHA."""

    def __init__(self, token):
        super().__init__(token)
        if self.branch != "cronisphere-history-state":
            raise ClaimBlocked("Shared News claims require cronisphere-history-state")

    def read_claims(self):
        document, blob = self._read_blob(PATH, self.branch)
        if document is None:
            self._request("GET", f"/git/ref/heads/{self.branch}")
        return document, blob

    def _read_blob(self, path, ref):
        response = self._request("GET", path, allowed=(200, 404), params={"ref": ref})
        if response.status_code == 404:
            return None, None
        data = response.json()
        if data["size"] > MAX_BYTES or not data["sha"] or data.get("encoding") != "base64":
            raise ClaimBlocked("Unknown or oversized News state")
        return json.loads(base64.b64decode(data["content"])), data["sha"]

    def write_claims(self, document, blob):
        encoded = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > MAX_BYTES:
            raise ClaimBlocked("News claim document capacity reached")
        payload = {"message": "Update shared News development claims", "branch": self.branch,
                   "content": base64.b64encode(encoded).decode()}
        if blob is not None:
            payload["sha"] = blob
        result = self._request("PUT", PATH, allowed=(200, 201, 409, 422), json=payload)
        return result.status_code in (200, 201)

    def legacy(self, now):
        head = self._request("GET", f"/git/ref/heads/{self.branch}").json()["object"]["sha"]
        oldest = now.astimezone(TZ).date() - timedelta(days=HISTORY_DAYS)
        receipts, queued = {}, {}
        paths = (("evening-briefing", "news"), ("hot-news", "hot"), ("reel-delivery-queue", None))
        for directory, slot in paths:
            response = self._request("GET", "/contents/" + directory, allowed=(200, 404), params={"ref": head})
            if response.status_code == 404:
                continue
            listing = response.json()
            if not isinstance(listing, list) or len(listing) >= 1000:
                raise ClaimBlocked("Legacy News state inventory is incomplete")
            for entry in listing:
                match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:-(news|hot))?\.json", entry["name"])
                if not match or (slot is None) != (match[2] is not None):
                    continue
                key = (match[1], slot or match[2])
                record, _ = self._read_blob(f"/contents/{directory}/{entry['name']}", head)
                if (not isinstance(record, dict) or record.get("date") != key[0] or
                        slot is None and (record.get("slot") != key[1] or record.get("id") != "-".join(key))):
                    raise ClaimBlocked("Legacy News state could not be verified")
                (receipts if slot else queued)[key] = record
        return legacy_records(receipts, queued, now, oldest)


def legacy_records(receipts, queued, now, oldest):
    """Import verified receipts and quarantine unresolved legacy queue records."""
    rows = []
    for key, receipt in receipts.items():
        state = receipt.get("state")
        if state == "deferred" and key in queued:
            continue
        if state == "publishing":
            if not (receipt.get("editorial_sources") or receipt.get("title") or receipt.get("narration")):
                raise ClaimBlocked("Uncertain legacy News publication intent lacks identifiable reporting")
            rows.append({"day": key[0], "slot": key[1], "state": "legacy",
                         "story": development(urls=receipt.get("editorial_sources", ()),
                                              title=receipt.get("title", ""), narration=receipt.get("narration", ""))})
            continue
        if state != "published" or not receipt.get("instagram_reel_media_id"):
            raise ClaimBlocked("Uncertain legacy News publication intent")
        if date.fromisoformat(key[0]) >= oldest:
            rows.append({"day": key[0], "slot": key[1], "state": "published",
                         "resolved": key[0],
                         "story": development(urls=receipt.get("editorial_sources", ()),
                                              title=receipt.get("title", ""), narration=receipt.get("narration", ""))})
    for key, record in queued.items():
        state = record.get("state")
        receipt = receipts.get(key, {})
        if state == "queued" and receipt.get("state") == "publishing":
            continue
        if state == "published":
            if (receipt.get("state") != "published"
                    or receipt.get("instagram_reel_media_id") != record.get("instagram_reel_media_id")):
                raise ClaimBlocked("Legacy queue acknowledgement lacks its News receipt")
            sources = record.get("script", {}).get("sources", [])
            if not sources or {identity(s["url"]) for s in sources} != {
                    identity(url) for url in receipt.get("editorial_sources", ())}:
                raise ClaimBlocked("Legacy queue and receipt identify different reporting")
            continue
        if state not in {"queued", "expired"}:
            raise ClaimBlocked("Unknown legacy News queue state")
        if stale_news(record, now) and not (record.get("dispatches") or record.get("lease_until")):
            continue
        script = record.get("script", {})
        story = development(script.get("sources", ()), title=script.get("title", ""),
                            narration=script.get("narration", ""))
        # A receipt proves what was sent only when its reporting matches.
        if receipt.get("state") == "published" and set(story["refs"]) == {
                identity(url) for url in receipt.get("editorial_sources", ())}:
            continue
        rows.append({"day": key[0], "slot": key[1], "state": "legacy", "story": story})
    return {fingerprint(row): row for row in rows}


def checked_rows(document):
    if not isinstance(document, dict) or document.get("version") != 1 or not isinstance(document.get("claims"), dict):
        raise ClaimBlocked("Unknown durable News claim schema")
    rows = document["claims"]
    for row in rows.values():
        if (not isinstance(row, dict) or row.get("state") not in STATES or row.get("slot") not in NEWS_SLOTS
                or not isinstance(row.get("day"), str) or not isinstance(row.get("story"), dict)
                or not {"reports", "refs", "title", "narration"} <= row["story"].keys()
                or row["state"] in {"bound", "sending"} and not row.get("artifact")
                or row["state"] == "sending" and not row.get("send_id")):
            raise ClaimBlocked("Unknown durable News claim state")
    return rows


def require_unique_claim(rows, key, story):
    for peer, row in rows.items():
        if peer != key and row["state"] != "retired" and same_development(story, row["story"]):
            raise ClaimBlocked("Another News claim covers this development")


class StoryClaims:
    def __init__(self, backend, *, fresh_hot=False):
        self.backend = backend
        self.fresh_hot = fresh_hot

    def _apply(self, change, now, *, initialize=False):
        initial = None
        for _ in range(CAS_ATTEMPTS):
            document, blob = self.backend.read_claims()
            if document is None or not checked_rows(document):
                if not initialize or self.fresh_hot:
                    raise ClaimBlocked("Missing durable News claim state")
                if initial is None:
                    initial = self.backend.legacy(now)
                document = {"version": 1, "claims": initial}
            oldest = (now.astimezone(TZ).date() - timedelta(days=HISTORY_DAYS)).isoformat()
            rows = {key: row for key, row in checked_rows(document).items()
                    if (self.fresh_hot and row["day"] == "2026-12-24"
                        and row["slot"] == "hot" and row["state"] == "published")
                    or (not (row.get("resolved", oldest) < oldest
                            and row.get("state") in {"published", "rejected", "retired"})
                        and not (row["day"] < oldest and row["state"] == "reserved"))}
            key, updated = change(rows)
            if blob is not None and rows.get(key) == updated:
                return key, updated
            changed = {"version": 1, "claims": {**rows, key: updated}}
            if len(changed["claims"]) > MAX_RECORDS:
                raise ClaimBlocked("News claim document capacity reached")
            try:
                saved = self.backend.write_claims(changed, blob)
            except (RuntimeError, OSError) as exc:
                # A lost acknowledgement can only resolve to this exact transition.
                current, _ = self.backend.read_claims()
                if current and checked_rows(current).get(key) == updated:
                    return key, updated
                raise ClaimBlocked("News claim write is uncertain") from exc
            if saved:
                return key, updated
        raise ClaimBlocked("News claim compare-and-swap attempts exhausted")

    def reserve(self, day, slot, sources, now, *, replay=False, white=False):
        require_eligible(day, slot, now, replay=replay)
        story = development(sources)
        # Include the exact reporting payload, not just the canonical URL.
        proposed = {"day": day, "slot": slot, "story": story, "sources_sha": fingerprint(sources),
                    "state": "reserved"}
        if white:
            if slot != "hot":
                raise ClaimBlocked("White candidates belong to Hot")
            proposed["white"] = True
        key = fingerprint(proposed)

        def change(rows):
            if slot == "hot" and not self.fresh_hot and any(peer != key and row["slot"] == slot and row["day"] == day
                    and row["state"] not in {"retired", "rejected"}
                    and (white or row.get("white")) for peer, row in rows.items()):
                raise ClaimBlocked("The day's Hot slot already has a different owner")
            require_unique_claim(rows, key, story)
            current = rows.get(key, proposed)
            if current["state"] not in {"reserved", "bound"}:
                raise ClaimBlocked("This News development already has a terminal or uncertain claim")
            return key, current

        return self._apply(change, now, initialize=True)[0]

    def _owned(self, rows, key, day, slot, *, sources=None, binding=None):
        row = rows.get(key)
        if (not row or row["day"] != day or row["slot"] != slot
                or sources is not None and row.get("sources_sha") != fingerprint(sources)
                or binding is not None and row.get("artifact") != binding):
            raise ClaimBlocked("News claim owner, reporting or artifact differs")
        return row

    def bind(self, key, day, slot, sources, binding, now, *, queued=False, replay=False, reviewed=None):
        require_eligible(day, slot, now, queued=queued, replay=replay)

        def change(rows):
            row = self._owned(rows, key, day, slot, sources=sources)
            if queued or row["state"] == "bound":
                self._owned(rows, key, day, slot, binding=binding)
            if row["state"] not in {"reserved", "bound"} or (queued and row["state"] != "bound"):
                raise ClaimBlocked("News claim cannot bind or resume this artifact")
            story = row["story"]
            if reviewed is not None:
                story = development(sources, title=reviewed["title"], narration=reviewed["narration"])
                if row["state"] == "bound" and story != row["story"]:
                    raise ClaimBlocked("Reviewed News development changed after binding")
                require_unique_claim(rows, key, story)
            return key, {**row, "story": story, "state": "bound", "artifact": binding}

        self._apply(change, now)

    def check(self, key, day, slot, *, sources=None, binding=None):
        document, _ = self.backend.read_claims()
        return self._owned(checked_rows(document), key, day, slot, sources=sources, binding=binding)

    def reject(self, key, day, slot, now):
        def change(rows):
            row = self._owned(rows, key, day, slot)
            if row["state"] == "rejected":
                return key, row
            if row["state"] != "reserved":
                raise ClaimBlocked("An armed News claim cannot be retired as an editorial rejection")
            return key, {**row, "state": "rejected", "resolved": now.astimezone(TZ).date().isoformat()}

        self._apply(change, now)

    def retire_replaced(self, key, day, slot, now):
        """The original undispatched queue was atomically replaced."""
        def change(rows):
            row = self._owned(rows, key, day, slot)
            if row["state"] != "bound":
                return key, row  # An already armed send must remain blocking.
            return key, {**row, "state": "retired", "resolved": now.astimezone(TZ).date().isoformat()}

        self._apply(change, now)

    def retire_unpublished(self, key, day, slot, now, reason):
        """Retire only a Fresh Hot claim with positive pre-provider no-send proof."""
        if not self.fresh_hot or not isinstance(reason, str) or not reason.strip():
            raise ClaimBlocked("Fresh Hot no-send proof is required")

        def change(rows):
            row = self._owned(rows, key, day, slot)
            if row["state"] != "sending":
                raise ClaimBlocked("Only a sending Fresh Hot claim can be retired unpublished")
            return key, {**row, "state": "retired", "resolved": now.astimezone(TZ).date().isoformat(),
                         "no_send_reason": reason}

        return self._apply(change, now)

    def begin_send(self, key, day, slot, binding, now, *, queued=False, replay=False):
        require_eligible(day, slot, now, queued=queued, replay=replay)
        send_id = uuid4().hex

        def change(rows):
            row = self._owned(rows, key, day, slot, binding=binding)
            if row["state"] != "bound":
                raise ClaimBlocked("News provider send already authorized; reconcile instead")
            return key, {**row, "state": "sending", "send_id": send_id}

        self._apply(change, now)
        return send_id

    def no_send(self, key, day, slot, send_id, now):
        """Only the owner with positive pre-publish proof can return to bound."""
        def change(rows):
            row = self._owned(rows, key, day, slot)
            if row["state"] != "sending" or row.get("send_id") != send_id:
                raise ClaimBlocked("Cannot prove News was never sent")
            return key, {**row, "state": "bound", "send_id": None}

        self._apply(change, now)

    def finalize(self, day, slot, receipt, now):
        key, binding, media = receipt.get("story_claim"), receipt.get("story_artifact"), receipt.get("instagram_reel_media_id")
        if (receipt.get("date") != day or receipt.get("state") != "published" or not key or not binding
                or not media or receipt.get("video_sha256") != binding.get("video")):
            raise ClaimBlocked("A matching durable Instagram receipt is required")

        def change(rows):
            row = self._owned(rows, key, day, slot, binding=binding)
            if row["state"] == "published" and row.get("media_id") == media:
                return key, row
            if row["state"] != "sending":
                raise ClaimBlocked("Receipt does not belong to the armed News claim")
            return key, {**row, "state": "published", "media_id": media,
                         "resolved": now.astimezone(TZ).date().isoformat()}

        self._apply(change, now)


def store(token, *, fresh_hot=False):
    return StoryClaims(GitHubClaims(token), fresh_hot=fresh_hot)


def verify_queue(record, now, *, sending=False):
    if not record or record.get("state") != "queued" or not record.get("story_claim"):
        raise ClaimBlocked("News queue lacks an authorized claim")
    require_eligible(record["date"], record["slot"], now, queued=True)
    if datetime.fromisoformat(record["not_before"]) > now:
        raise ClaimBlocked("Claimed News queue is not due")
    # The watchdog writes dispatch and lease together. A former lease never
    # proves that a provider request is safe to repeat.
    if sending and (not record.get("dispatches") or not record.get("lease_until")
                    or datetime.fromisoformat(record["lease_until"]) <= now):
        raise ClaimBlocked("Claimed News delivery requires a live queue lease")


def prepare_artifact(token, day, slot, folder, script, now, *, queued=None, replace=False, allow_enqueue=False,
                     fresh_hot=False):
    """Bind the bytes before queue admission or receiver dispatch."""
    from tools.delivery_queue import DeliveryQueue
    from tools.evening_publish import ledger_for

    claims = store(token, fresh_hot=True) if fresh_hot else store(token)
    current, _ = DeliveryQueue(token).read(f"{day}-{slot}")
    binding = artifact_binding(folder)
    prior, _ = ledger_for("daily_news", token, slot=slot).read(day)
    white = script.get("hot_format") is not None
    if white and prior and (prior["state"] == "published" or not prior.get("story_claim")):
        raise ClaimBlocked("The day's Hot slot already has a durable receipt or intent")
    if prior and prior["state"] == "deferred" and prior.get("no_send_id"):
        if prior.get("story_artifact") != binding:
            raise ClaimBlocked("Deferred News proof belongs to a different artifact")
        row = claims.check(prior["story_claim"], day, slot, sources=script["sources"], binding=binding)
        if row["state"] == "sending":
            claims.no_send(prior["story_claim"], day, slot, prior["no_send_id"], now)
    if queued is not None:
        verify_queue(current, now, sending=True)
        if queued["id"] != current["id"] or queued["story_claim"] != current["story_claim"]:
            raise ClaimBlocked("News queue owner changed")
        key = current["story_claim"]
    else:
        if current and not replace:
            if not allow_enqueue or current["state"] != "queued" or not current.get("story_claim"):
                raise ClaimBlocked("Existing News queue must resume through its claimed delivery route")
            row = claims.check(current["story_claim"], day, slot, sources=script["sources"], binding=binding)
            if row["state"] != "bound":
                raise ClaimBlocked("News queue is already sending or acknowledged")
            require_eligible(day, slot, now, queued=True)
            return current["story_claim"], binding
        if replace and current and current.get("story_claim"):
            owner = claims.check(current["story_claim"], day, slot, sources=current["script"]["sources"])
            if owner["state"] != "bound":
                raise ClaimBlocked("News queue has already entered delivery")
        key = claims.reserve(day, slot, script["sources"], now, replay=script.get("replay", False), white=white)
    claims.bind(key, day, slot, script["sources"], binding, now, queued=queued is not None,
                replay=script.get("replay", False), reviewed=script)
    return key, binding


def unarmed_intent(token, record, day, slot):
    key, binding = record.get("story_claim"), record.get("story_artifact")
    if not key or not binding:
        return False
    return store(token).check(key, day, slot, binding=binding)["state"] == "bound"
