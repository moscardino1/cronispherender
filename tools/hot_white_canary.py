"""Versioned Hot white-card artifacts. The local verifier has no delivery client."""
from __future__ import annotations

import argparse
import hashlib
from copy import deepcopy
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import shutil

from tools.evening_render import build_caption, digest, dump, render_white_card_body, source_credits
from tools.publishing_window import TZ, in_window, slot_time

FORMAT = "hot-white-card-v1"
# An approval pin conveys no authority without shared News enforcement.
RESERVATION_BLOCK = "cross_slot_development_reservation_unavailable"
SIDECARS = {"card_plan": ("card_plan.json", 150_000), "card_assets": ("card_assets.json", 100_000),
            "speech_timing": ("speech_timing.json", 100_000), "manifest": ("hot-candidate.json", 20_000)}
MEDIA = {f"asset_{i}": (f"hot-asset-{i}", 12_000_000) for i in range(5)}


def files():
    from tools.evening_publish import FILES
    return {**FILES, **SIDECARS}


def enabled():
    return os.getenv("HOT_WHITE_CANARY") == "1"


def current_time():
    return datetime.now(TZ)


def clock_day(day, now):
    if (now.utcoffset() is None or date.fromisoformat(day).isoformat() != day
            or now.astimezone(TZ).date().isoformat() != day):
        raise ValueError("Hot white candidate requires the exact current Toronto date")


def check_context(script, day, now):
    clock_day(day, now)
    if (script.get("slot") != "hot" or script.get("edition") != "daily_news" or script.get("date") != day
            or script.get("pilot") is not False
            or any(script.get(key) for key in ("card_preview_only", "brand_v4", "replay", "replay_source_run",
                                                "forced", "single_source", "replace", "delivery_queue_id"))):
        raise ValueError("Hot white candidate requires automatic same-day Hot/daily_news")


class IneligibleHotWhiteSources(ValueError):
    """The reports cannot support one automatic Hot White story."""


def select_sources(sources, day, now):
    from tools.daily_news_sources import shared_development_words
    from tools.evening_sources import validate_source
    from tools.news_card_plan import scope

    if not sources or any(s.get("edition") != "daily_news" or s.get("forced") or s.get("single_source")
                          for s in sources):
        raise IneligibleHotWhiteSources("Hot white requires automatic, multi-source daily_news reporting")
    selected, excluded = scope(sources)
    owners = {"Engadget": "yahoo", "TechCrunch": "regent"}
    for source in selected:
        validate_source(source, day, now=now)
    if (len({owners.get(s["newsroom"], s["newsroom"]) for s in selected}) < 2
            or len({s["url"] for s in selected}) < 2
            or len({s["id"] for s in selected}) != len(selected)
            or not any(shared_development_words(selected[0], peer) for peer in selected[1:])):
        raise IneligibleHotWhiteSources("Hot white needs independent corroboration of one development")
    return list(selected), excluded


def corroborated_pair(pair, *, day, now):
    from tools.daily_news_sources import IneligibleReport

    if len(pair) != 2:
        return False
    try:
        selected, _ = select_sources(pair, day, now)
    except (IneligibleHotWhiteSources, IneligibleReport):
        return False
    return selected == list(pair)


def require_unique(script, history):
    from tools.daily_news_sources import repeated_story, shared_development_words
    from urllib.parse import urlsplit

    if set(history) != {"hot", "news"}:
        raise ValueError("Both News slots need complete duplicate/intent records")
    for slot, entries in history.items():
        if not isinstance(entries, list):
            raise ValueError("Missing News history snapshot")
        for entry in entries:
            state = entry.get("state")
            if state in {"publishing", "leased", "uncertain"} or entry.get("lease_until"):
                raise ValueError("Uncertain or in-flight News intent")
            if state not in {"published", "queued", "rejected"}:
                raise ValueError("Unknown News intent state")
            previous = entry.get("script", entry)
            reports = previous.get("sources", [])
            refs = previous.get("editorial_sources", previous.get("urls", []))
            title = previous.get("title", "")
            if not title and not reports:
                raise ValueError("News history cannot establish development uniqueness")
            if slot == "hot" and state in {"published", "queued"} and entry.get("date") == script["date"]:
                raise ValueError("Today's Hot slot is already occupied")
            for source in script["sources"]:
                url = urlsplit(source["url"])
                peer_urls = [urlsplit(value) for value in [*refs, *(r["url"] for r in reports)]]
                if (any((peer.hostname, peer.path.rstrip("/")) == (url.hostname, url.path.rstrip("/"))
                         for peer in peer_urls)
                        or repeated_story(source, [{**previous, "editorial_sources": refs}])
                        or any(len(shared_development_words(source, r)) >= 3 for r in reports)):
                    raise ValueError("Development already published, queued or rejected in News")


def headline_review_binding(script, claim):
    """Bind the existing review verdict to the Hot headline, speech and reports."""
    payload = {key: script[key] for key in ("date", "narration", "scenes", "sources", "fact_review")}
    payload["claim"] = claim
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class UnusableShortHeadline(ValueError):
    """The optional display copy can fall back to the verified spoken opening."""


def prepare_headline(script, day, now):
    from tools.news_card_render import _header
    from tools.post_contract import news_headline

    if script.get("cover_headline_version") != "reviewed_short_v1":
        return checked_script(script, day, now)
    proposed = news_headline(script)
    if (script.get("headline_claim", proposed) != proposed
            or script.get("hot_headline_review_sha256") != headline_review_binding(script, proposed)):
        raise ValueError("Hot headline differs from the reviewed script")
    try:
        claim = checked_script(script, day, now)
        try:
            _header({"kind": "headline", "text": claim["text"]}, "", "HOT NEWS", illustrated=True)
        except ValueError as exc:
            raise UnusableShortHeadline("reviewed short title does not fit") from exc
        return claim
    except UnusableShortHeadline:
        script.pop("cover_headline_version")
        script.pop("headline_claim", None)
        script.pop("hot_headline_review_sha256")
        claim = checked_script(script, day, now)
        _header({"kind": "headline", "text": claim["text"]}, "", "HOT NEWS", illustrated=True)
        print("WHITE_HOT_HEADLINE using the unchanged reviewed spoken opening", flush=True)
        return claim


def checked_headline(script):
    from tools.attribution_check import attribution_defects
    from tools.post_contract import news_headline, require_headline
    from tools.spoken_text import complete_sentences

    if script.get("cover_headline_version") not in (None, "reviewed_short_v1"):
        raise ValueError("Unknown Hot headline version")
    claim = require_headline(news_headline(script))
    if script.get("headline_claim", claim) != claim:
        raise ValueError("Hot headline metadata differs from its recomputed claim")
    separate_headline = claim["text"] != complete_sentences(script["narration"])[0]
    review_pin = script.get("hot_headline_review_sha256")
    if ((review_pin is not None or separate_headline)
            and review_pin != headline_review_binding(script, claim)):
        raise ValueError("Hot headline differs from the reviewed script")
    if separate_headline:
        # An offline receiver can verify extractive support independently of
        # the verdict. Paraphrases need a separate reviewed format.
        def comparison(text):
            return " ".join(text.split()).rstrip(".").casefold()

        urls = {ref["url"] for ref in claim["evidence"]}
        passages = [ref["passage"] for ref in claim["evidence"]]
        titles = [report["title"] for report in script["sources"] if report["url"] in urls]
        if (comparison(claim["text"]) not in {comparison(text) for text in [*titles, *passages]}
                or attribution_defects(claim["text"], script["sources"])):
            raise UnusableShortHeadline("Hot short headline lacks direct support in the bound source title or passage")
    return claim


def checked_script(script, day, now):
    from tools.evening_script import VERSION, draft_errors, validate_draft
    from tools.news_card_plan import require_one_story

    check_context(script, day, now)
    selected, excluded = select_sources(script["sources"], day, now)
    require_one_story(script["scenes"], selected, excluded)
    if selected != script["sources"] or script.get("version") != VERSION:
        raise ValueError("Hot reviewed script is not bound to its selected development/version")
    review = script.get("fact_review", {})
    if (not all(review.get(key) is True for key in ("supported", "natural_spoken", "coherent", "visuals_relevant"))
            or review.get("issues") or review.get("narration_issues")):
        raise ValueError("Hot candidate lacks independent factual review")
    validated = validate_draft(deepcopy(script), selected, day)
    if validated["narration"] != script["narration"] or draft_errors(script, selected):
        raise ValueError("Hot candidate failed existing editorial checks")
    return checked_headline(script)


def manifest_for(folder, script, assets, *, synthetic):
    names = {name for key, (name, _) in files().items() if key != "manifest"}
    names.update(record["file"] for record in assets)
    media = {name for name, _ in MEDIA.values()}
    if not names <= ({name for name, _ in files().values()} | media):
        raise ValueError("Unsupported Hot sidecar name")
    record = {"format": FORMAT, "day": script["date"], "slot": "hot", "edition": "daily_news",
              "synthetic": synthetic, "sha256": {name: digest(folder / name) for name in sorted(names)}}
    if script.get("hot_preview_provenance") is not None:
        record["provenance"] = script["hot_preview_provenance"]
    return record


def transport_fields(upload):
    optional = set(upload) - files().keys()
    if not optional <= MEDIA.keys() or set(upload) != files().keys() | optional:
        raise ValueError("Invalid Hot artifact multipart fields")
    return {**files(), **{key: MEDIA[key] for key in optional}}


def input_fingerprint(saved):
    """Pin the reviewed script and speech as a unit before any media reuse."""
    return {"format": FORMAT, "sha256": {name: digest(saved / name) for name in (
        "script.json", "narration.wav", "narration_cache.json", "hot-history.json")}}


def write_candidate(sources, history, day, folder, *, now):
    """Explicit preparation entry point, separate from the saved/offline renderer."""
    from tools.evening_script import build_script
    from tools.post_contract import news_headline

    if not enabled():
        raise ValueError("Hot candidate writing is disabled")
    clock_day(day, now)
    selected, excluded = select_sources(sources, day, now)
    require_unique({"date": day, "sources": selected}, history)
    script = build_script(selected, day, folder, hot_clock=now, hot_excluded=excluded)
    script.update(slot="hot", pilot=False)
    script["hot_headline_review_sha256"] = headline_review_binding(script, news_headline(script))
    checked_script(script, day, now)
    return script


def prepare(saved, out, now, *, synthetic=False):
    from tools.brand import reel_voice
    from tools.news_card_plan import default_cards, validate_cards
    from tools.reel_credits import apply_end_card, decoded_frame
    from tools.reel_speech import load
    from tools.video_briefing import verify_media
    from tools.white_spoken import VERSION as SPOKEN, clean_cover_frame
    from tools.white_motion import VERSION as MOTION
    from tools.white_story_edit import load_policy, plan_meme

    if any(os.getenv(key) for key in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME")) or os.getenv("PUBLISH_EVENING", "").lower() == "true":
        raise ValueError("Hot candidate preparation is local and has no publishing mode")
    if json.loads((saved / "hot-input.json").read_text()) != input_fingerprint(saved):
        raise ValueError("Saved Hot input differs from its reviewed script/voice fingerprint")
    script = json.loads((saved / "script.json").read_text())
    day = script["date"]
    if (saved / "hot-preview.json").exists():
        from tools.hot_white_staging import preview_record
        from tools.post_contract import news_headline

        script["hot_preview_provenance"] = preview_record(saved, day)
        script["hot_headline_review_sha256"] = headline_review_binding(script, news_headline(script))
    script["headline_claim"] = prepare_headline(script, day, now)
    require_unique(script, json.loads((saved / "hot-history.json").read_text()))
    if script.get("cards") is None:
        script["cards"] = default_cards(script["scenes"])
    script["cards"] = validate_cards(script)
    voice = reel_voice()
    cached = load(saved, script["narration"], f"edge/{voice['id']}/{voice['rate']}/{voice['pitch']}/tail0.2")
    if cached is None:
        raise ValueError("Exact pinned Andrew narration cache required")
    from tools.narration_pacing import trim_opening
    audio, words = cached
    # The normal renderer also trims the cached speech before alignment. Put
    # any derived file in the candidate directory, leaving saved inputs intact.
    script.update(hot_format=FORMAT, hot_synthetic=synthetic, hot_layout="illustrated_v1",
                  hot_white_edit="footage_first_v1",
                  speech_start_seconds=words[0]["start"])
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg and FFprobe required")
    out.mkdir(parents=True, exist_ok=False)
    if words[0]["start"] > .101:
        staged = out / "hot-speech.wav"
        shutil.copyfile(audio, staged)
        audio, words = trim_opening(staged, words, ffmpeg)
        script["speech_start_seconds"] = words[0]["start"]
    script.update(white_spoken=SPOKEN, white_motion=MOTION)
    load_policy(script, saved)
    plan_meme(script)
    video, cover, timings, visuals, frame = render_white_card_body(
        script, audio, words, out, ffmpeg, ffprobe, assets_folder=saved, transport_assets=True,
        hot_claim=script["headline_claim"], require_story_opening=not synthetic)
    assets = [v["asset"] for v in visuals if "asset" in v]
    script["visual_credits"] = list(dict.fromkeys(a["credit"] for a in assets))
    end = apply_end_card(video, out, source_credits(script["sources"]), ffmpeg, ffprobe,
                         white_follow="Daily Brief")
    clean_cover_frame(decoded_frame(video, ffmpeg, frame)).save(cover, "JPEG", quality=96)
    dump(out / "script.json", script)
    dump(out / "speech_timing.json", words)
    dump(out / "card_assets.json", assets)
    (out / "caption.txt").write_text(build_caption(script))
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end, allow_white=True)
    quality.update(hot_format=FORMAT, source_end_card=end, card_cover_time=frame, card_timing=timings,
                   cover_sha256=digest(cover), script_sha256=digest(out / "script.json"),
                   plan_sha256=digest(out / "card_plan.json"), assets_sha256=digest(out / "card_assets.json"),
                   caption_sha256=digest(out / "caption.txt"))
    dump(out / "video_quality.json", quality)
    dump(out / "hot-candidate.json", manifest_for(out, script, assets, synthetic=synthetic))
    return validate(out, day, now=now)


def validate(folder, day, *, now):
    from tools.news_card_plan import card_boundaries
    from tools.prepublish_qa import check_white_card_body
    from tools.reel_credits import verify_card_frame
    from tools.video_briefing import verify_media, align_scenes

    for name, limit in files().values():
        path = folder / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError(f"Missing or oversized Hot artifact: {name}")
    def read(name):
        return json.loads((folder / name).read_text())

    script, quality, assets = read("script.json"), read("video_quality.json"), read("card_assets.json")
    record = read("hot-candidate.json")
    if (script.get("hot_format") != FORMAT or quality.get("hot_format") != FORMAT
            or script.get("hot_layout") not in (None, "illustrated_v1")
            or script.get("hot_white_edit") not in (None, "footage_first_v1")
            or quality.get("card_preview_only") or quality.get("visual_reference")
            or type(record.get("synthetic")) is not bool or script.get("hot_synthetic") is not record["synthetic"]):
        raise ValueError("Invalid version or local preview cannot become a Hot candidate")
    media_limits = {name: limit for name, limit in MEDIA.values()}
    if {name for name in media_limits if (folder / name).exists()} != {asset["file"] for asset in assets}:
        raise ValueError("Hot media fields differ from the hashed asset manifest")
    for asset in assets:
        path = folder / asset["file"]
        if (asset["file"] not in media_limits or path.is_symlink() or not path.is_file()
                or not 0 < path.stat().st_size <= media_limits[asset["file"]]):
            raise ValueError("Unsupported Hot media field")
    if record != manifest_for(folder, script, assets, synthetic=record["synthetic"]):
        raise ValueError("Hot artifact digest mismatch")
    claim = checked_script(script, day, now)
    if script.get("headline_claim") != claim:
        raise ValueError("Hot artifact is missing its recomputed headline claim")
    if script.get("visual_credits") != list(dict.fromkeys(a["credit"] for a in assets)):
        raise ValueError("Hot caption credits differ from cleared assets")
    caption = (folder / "caption.txt").read_text()
    if caption != build_caption(script) or len(caption) > 2200:
        raise ValueError("Hot caption differs from canonical English caption")
    video, cover = folder / "evening-briefing.mp4", folder / "reel_cover.jpg"
    end = quality["source_end_card"]
    if (end.get("series_card") or end.get("opening_cover") or end.get("sources") != source_credits(script["sources"])
            or (end.get("white_follow") or end.get("outro", {})).get("series") != "Daily Brief"):
        raise ValueError("Invalid Hot source/follow receipts")
    if bool(end.get("white_follow")) != (script.get("hot_white_edit") == "footage_first_v1"):
        raise ValueError("Hot follow card does not match its bound edit")
    ffmpeg = shutil.which("ffmpeg")
    measured = verify_media(video, ffmpeg, shutil.which("ffprobe"), end_card=end, allow_white=True)
    if any(quality.get(key) != measured[key] for key in ("sha256", "narration_duration", "duration", "width", "height")):
        raise ValueError("Hot media measurement mismatch")
    words = read("speech_timing.json")
    body_duration = measured["narration_duration"]
    align_scenes(script, words, body_duration)
    bounds = card_boundaries(script, words, quality["card_timing"][-1]["end"])
    if (script["speech_start_seconds"] != words[0]["start"]
            or quality["card_timing"] != [{"start": a, "end": b} for a, b in zip(bounds, bounds[1:])]):
        raise ValueError("Hot timing differs from pinned speech")
    if end.get("white_follow"):
        from tools.reel_credits import require_white_follow
        require_white_follow(video, end, "Daily Brief", ffmpeg)
    else:
        for name, receipt in (("source_end_card.png", end), ("series_end_card.png", end["outro"])):
            path = folder / name
            if receipt["card_sha256"] != digest(path):
                raise ValueError("Hot receipt digest mismatch")
            verify_card_frame(video, path, ffmpeg, at_seconds=receipt["start_seconds"] + receipt["duration_seconds"] / 2,
                              filename=f"verified-{name}")
    qa = check_white_card_body(folder, script, quality, hot_claim=claim)
    plan = read("card_plan.json")[0]
    if not record["synthetic"] or plan["visual"]["kind"] == "cleared_subject_footage":
        from tools.news_card_plan import hot_opening_card
        from tools.white_story_opening import require_opening

        require_opening(folder, video, cover, hot_opening_card(script, claim), plan, quality, ffmpeg,
                        lane="HOT NEWS", illustrated=script.get("hot_layout") == "illustrated_v1",
                        large=script.get("hot_white_edit") == "footage_first_v1",
                        white=bool(script.get("white_spoken")))
    qa["kind"] = FORMAT
    dump(folder / "prepublish_qa.json", qa)
    return {"script": script, "quality": quality, "manifest": record, "qa": qa,
            "video": str(video), "cover": str(cover), "caption": caption}


def approved(folder, artifact, day, now, *, queued=None, config=None):
    clock_day(day, now)
    if not in_window(now) or now.astimezone(TZ).time() < slot_time("hot"):
        raise ValueError("Hot canary is outside the authorized delivery window")
    expected = approval_for(folder, artifact, day)
    if artifact["manifest"]["synthetic"] or config != expected:
        raise ValueError("Exact dated server approval of this Hot export is required")
    if queued is not None:
        due = datetime.fromisoformat(queued["not_before"])
        if (queued.get("id") != f"{day}-hot" or queued.get("date") != day or queued.get("slot") != "hot"
                or queued.get("state") != "queued"
                or due.utcoffset() is None or due > now
                or queued.get("script") != artifact["script"] or queued.get("hot_approval") != expected):
            raise ValueError("Hot queue resume is expired or differs from the approved export")


def approval_for(folder, artifact, day):
    return {"format": FORMAT, "date": day, "slot": "hot",
            "script_sha256": artifact["quality"]["script_sha256"],
            "video_sha256": artifact["quality"]["sha256"],
            "manifest_sha256": digest(folder / "hot-candidate.json")}


def delivery_enabled():
    return enabled() and os.getenv("HOT_WHITE_DELIVERY") == "1"


def require_capability(payload):
    from tools.story_claims import CAPABILITY

    if (payload.get("hot_white_format") != FORMAT or payload.get("hot_white_delivery") is not True
            or payload.get("news_story_claims") != CAPABILITY):
        raise ValueError("Receiver lacks the Hot white delivery capability")


def require_delivery():
    from tools.story_claims import enabled as claims_enabled

    if not claims_enabled("hot"):
        raise ValueError(RESERVATION_BLOCK)


def receiver_approval(folder, artifact, day, now, queued):
    from tools.hot_white_staging import required_provenance

    require_delivery()
    if not delivery_enabled():
        raise ValueError("Hot white delivery is disabled")
    required_provenance(artifact)
    approved(folder, artifact, day, now, queued=queued,
             config=json.loads(os.getenv("HOT_WHITE_SERVER_APPROVAL", "null")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--fixture-clock", type=datetime.fromisoformat)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if args.fixture_clock and not args.synthetic:
        parser.error("An injected fixture clock requires a synthetic artifact")
    prepare(args.saved, args.out, args.fixture_clock or datetime.now(TZ), synthetic=args.synthetic)


if __name__ == "__main__":
    main()
