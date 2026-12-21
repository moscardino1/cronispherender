"""A separate, reviewed, free-only daily tech-history Reel. Never today's news.

Preview: python -m tools.tech_history --date 2026-09-28 --output /tmp/history
Publishing is opt-in; the scheduler calls run_tech_history(publish=True).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from tools.reel_runtime import MAX_WORDS

CATALOG = Path(__file__).resolve().parents[1] / "editorial/tech_history.json"
TZ = ZoneInfo("America/New_York")
VERSION = "tech_history_v2"


class ArchiveTimingError(ValueError):
    """Reviewed speech exceeded a pinned, real archive range."""


class HeadlineEvidenceError(ValueError):
    """The opening needs a source-bound revision before media work."""


def catalog_sha256():
    # Both runner and publisher must agree on the immutable source pool.
    from tools.wikipedia_origins import POOL
    return hashlib.sha256(CATALOG.read_bytes() + POOL.read_bytes()).hexdigest()


def all_episodes(catalog):
    return catalog["episodes"] + catalog.get("weekly_series", {}).get("episodes", [])


def series_name(episode):
    return episode.get("series", "Tech Origins")


def load_catalog(path: Path = CATALOG) -> dict:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    date.fromisoformat(catalog["launch_date"])
    from tools.publishing_window import slot_time
    if catalog.get("timezone") not in {"America/New_York", "America/Toronto"} or catalog.get("publication_time") != slot_time("origins").strftime("%H:%M"):
        raise ValueError("History schedule must agree with the shared Eastern reel schedule")
    weekly = catalog.get("weekly_series")
    if weekly:
        start = date.fromisoformat(weekly["start_date"])
        if start < date.fromisoformat(catalog["launch_date"]) or start.weekday() != 5:
            raise ValueError("Tech Scandals begins in an existing Saturday slot")
        if any(e.get("series") != "Tech Scandals" for e in weekly["episodes"]):
            raise ValueError("Weekly episodes must identify their Tech Scandals series")
        for index in range(len(weekly["episodes"])):
            offset = (start + timedelta(weeks=index) - date.fromisoformat(catalog["launch_date"])).days
            if offset - index > len(catalog["episodes"]):
                raise ValueError("Add Origins episodes to cover the days before the next weekly special")
    ids = set()
    for episode in all_episodes(catalog):
        from tools.tech_history_branding import cover_contract
        cover_contract(episode)
        if not re.fullmatch(r"[a-z0-9-]+", episode["id"]) or episode["id"] in ids:
            raise ValueError("Episode IDs must be unique and stable")
        ids.add(episode["id"])
        date.fromisoformat(episode["reviewed_at"])
        if not episode.get("fact_notes") or not episode["source"]["url"].startswith("https://"):
            raise ValueError("An episode needs an explicit historical source and editorial notes")
        scenes = episode["scenes"]
        narration = " ".join(scene["narration"] for scene in scenes)
        hook = re.split(r"[.!?]", scenes[0]["narration"])[0]
        if len(scenes) != 3 or not 45 <= len(narration.split()) <= MAX_WORDS or len(hook.split()) > 14:
            raise ValueError(f"{episode['id']}: needs three scenes, 45–{MAX_WORDS} words and a hook of at most 14 words")
        if re.search(r"\b(on this day|daily recap|today's briefing|welcome back)\b", narration, re.I):
            raise ValueError("History episodes cannot imply an anniversary or use recap filler")
        for scene in scenes:
            if not scene["narration"].endswith((".", "?", "!")) or len(scene["headline"].split()) > 10:
                raise ValueError("Scenes need complete sentences and short display text")
        if not episode.get("visual_queries") or any(not q or not a for q, a in episode["visual_queries"]):
            raise ValueError("Reviewed visual subjects are required")
        if any(not s.get("visual_queries") or not s.get("visual_note")
               or s.get("visual_kind") != "video"
               or any(not q or not a for q, a in s["visual_queries"]) for s in scenes):
            raise ValueError("Every scene requires reviewed video queries and a visual purpose")
    return catalog


class CatalogExhausted(RuntimeError):
    """No historical episode is assigned to this slot."""


def select_episode(day: date, catalog: dict, token=None) -> tuple[dict, int]:
    index = (day - date.fromisoformat(catalog["launch_date"])).days
    if index < 0:
        raise ValueError("Tech history has not launched yet")
    weekly = catalog.get("weekly_series", {})
    specials = weekly.get("episodes", [])
    inserted = 0
    if specials:
        start = date.fromisoformat(weekly["start_date"])
        dates = [start + timedelta(weeks=i) for i in range(len(specials))]
        inserted = sum(stamp <= day for stamp in dates)
        if day in dates:
            return specials[dates.index(day)], len(catalog["episodes"]) + len(specials) - index - 1
    index -= inserted
    if index >= len(catalog["episodes"]):
        from tools.wikipedia_origins import seed_at, seed_for
        from tools.origins_substitution import read
        candidate = seed_for(day)
        if candidate is not None:
            stamp = day.isoformat()
            substitution = read(stamp, token)
            if (substitution and substitution["date"] == stamp
                    and substitution["skipped_id"] == candidate[0]["id"]):
                replacement = seed_at(substitution["replacement_index"])
                if replacement and replacement[0]["id"] == substitution["replacement_id"]:
                    return replacement
            return candidate
        raise CatalogExhausted("Origins catalog and Wikipedia story pool exhausted; no automatic repeats")
    return catalog["episodes"][index], len(catalog["episodes"]) - index - 1 + len(specials) - inserted


def marker_for(day, episode):
    return f"[{series_name(episode)}: {day} / {episode['id']}]"


def synthesize_episode(episode: dict, folder: Path, *, stem: str = "narration"):
    from tools.video_briefing import synthesize
    from tools.narration_pacing import punctuated_words, apply_syntax_pauses, trim_opening
    narration = " ".join(scene["narration"] for scene in episode["scenes"])
    from tools.reel_speech import load, save
    from tools.brand import reel_voice
    voice = reel_voice()
    provider = os.getenv("REEL_VOICE_PROVIDER", "edge").lower()
    if provider != "edge":
        raise ValueError("Unsupported free voice provider")
    voice_key = f"{provider}/{voice['id']}/{voice['rate']}/{voice['pitch']}"
    cached = load(folder, narration, voice_key, stem=stem)
    if cached:
        return trim_opening(*cached, shutil.which("ffmpeg"))
    source = folder / f"{stem}.mp3"
    audio = folder / f"{stem}.wav"
    words = asyncio.run(synthesize(narration, source, voice=voice["id"], rate=voice["rate"], pitch=voice["pitch"]))
    words = punctuated_words(narration, words, episode["scenes"])
    words = apply_syntax_pauses(source, words, audio, shutil.which("ffmpeg"))
    save(folder, narration, voice_key, audio, words, stem=stem)
    return trim_opening(audio, words, shutil.which("ffmpeg"))


def check_queue_audio(folder: Path) -> list[dict]:
    """Free speech-only editorial QA: every reviewed script must fit, uncut."""
    from tools.video_briefing import align_scenes, assert_audible
    from tools.youtube_daily import _media_duration
    folder.mkdir(parents=True, exist_ok=True)
    reports = []
    for episode in all_episodes(load_catalog()):
        narration = " ".join(s["narration"] for s in episode["scenes"])
        report = {"id": episode["id"], "duration": None, "passed": False,
                  "script_sha256": hashlib.sha256(narration.encode()).hexdigest()}
        try:
            audio, words = synthesize_episode(episode, folder, stem=episode["id"])
            duration = _media_duration(audio, shutil.which("ffprobe"))
            align_scenes({**episode, "narration": narration}, words, duration)
            assert_audible(audio, shutil.which("ffmpeg"))
            report.update(duration=duration, passed=math.isfinite(duration) and 40 <= duration <= 90)
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
        reports.append(report)
        print(json.dumps(report), flush=True)
    (folder / "audio_quality.json").write_text(json.dumps(reports, indent=2))
    if not all(r["passed"] for r in reports):
        raise RuntimeError("Some reviewed scripts need length edits; see audio_quality.json")
    return reports


def build_caption(episode, day, *, credits=(), layout=None):
    if layout:
        from tools.brand_current import caption as current_caption
        return current_caption(layout, layout["story"]["headline"], episode.get("share_reason"),
                               attributed_to=[episode["source"]["name"]], credits=credits, marker=marker_for(day, episode))
    from tools.post_contract import caption
    from tools.brand import first_sentence
    return caption(first_sentence(episode["scenes"][0]["narration"]),
        [scene["narration"] for scene in episode["scenes"]], episode.get("share_reason") or first_sentence(episode["scenes"][-1]["narration"]),
        episode["question"], [episode["source"]["name"]], marker=marker_for(day, episode), credits=credits)


def render_episode(episode, day: str, folder: Path, *, token=None, white=False, archive_plan=None) -> dict:
    from tools.openrouter_client import review_request_budget
    from tools.tech_video_editor import prepare_episode
    from tools.tech_video_review import FinalSceneRejected
    if archive_plan is not None:
        from tools.origins_archive_preview import PILOT_DAY
        if (white or token or day != PILOT_DAY or os.getenv("GITHUB_TOKEN") or any(
                os.getenv(name, "").lower() not in {"", "false", "0"} for name in
                ("PUBLISH_HISTORY", "DELIVERY_QUEUE_ID", "RECOVER_HISTORY", "REUSE_HISTORY_ARTIFACT", "RESTORE_REEL_RUN"))):
            raise ValueError("Archive pilot cannot enter a live, recovery or reuse render")
        archive_plan.require_bound(episode, folder)
    elif "archive_preview" in episode:
        raise ValueError("Archive episode requires the isolated preview command")
    if archive_plan is None and (folder / "video_quality.json").exists():
        try:
            from tools.brand import CURRENT_THING
            from tools.brand_current import preview_requested
            from tools.tech_history_artifact import validate_artifact
            from tools.white_story import FORMAT
            ready = validate_artifact(folder, day, token=token)
            tokens = ready["quality"].get("brand", {}).get("caption_tokens", {})
            if ((not white or ready["quality"].get("body_layout") == FORMAT)
                    and (not preview_requested("PUBLISH_HISTORY") or tokens.get("version") == CURRENT_THING)):
                return ready
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            pass
    for stale in ('video_quality.json', 'prepublish_qa.json'):
        (folder / stale).unlink(missing_ok=True)
    with review_request_budget():
        correction = ""
        reusable_parts = {}
        retried_archive_timing = False
        options = {"white": True} if white else {}
        if archive_plan is not None:
            options["archive_plan"] = archive_plan
        for attempt in range(3):
            editorial_options = {}
            if archive_plan is not None:
                _archive_stage(folder, "editorial_preparation")
                editorial_options["archive_beats"] = archive_plan.editorial_beats()
                editorial_options["archive_stage"] = lambda stage: _archive_stage(folder, stage)
            prepared, editorial = prepare_episode(episode, folder, correction=correction, **editorial_options)
            while True:
                try:
                    return _render_episode(prepared, day, folder, editorial, reusable_parts=reusable_parts,
                                           **options)
                except ArchiveTimingError as exc:
                    if archive_plan is None or retried_archive_timing or attempt >= 2:
                        raise
                    retried_archive_timing = True
                    correction = (f"Measured timing did not fit an archival range: {exc}. "
                                  "Shorten the affected beat; keep the minimum total script length, "
                                  "fixed historical footage subjects and all existing editorial rules.")
                    break
                except FinalSceneRejected as exc:
                    if archive_plan is not None:
                        raise  # No stock fallback or mutable scene-attempt ledger in the private pilot.
                    from tools.tech_video_attempts import SceneAttempts
                    from tools.tech_video_editor import digest
                    scene = exc.scene_data
                    if (digest(scene) != exc.scene_sha256 or
                            exc.candidate.get('visual_review', {}).get('scene_sha256') != exc.scene_sha256):
                        raise ValueError('Final rejection does not match the selected reviewed scene') from exc
                    ledger = SceneAttempts(folder, scene, exc.scene, scene['end'] - scene['start'], metadata=True)
                    ledger.reject_finished(exc.candidate, exc.candidate['visual_review']['media_sha256'],
                        review_media_sha256=exc.media_sha256, reason=exc.reason, evidence=exc.evidence)
                    reusable_parts = exc.reusable_parts
                    reusable_parts.pop(exc.scene, None)
                    for stale in ('video_quality.json', 'prepublish_qa.json'):
                        (folder / stale).unlink(missing_ok=True)
                    if ledger.approved_count() >= 3:
                        ledger.exhausted('three_finished_candidates_rejected')
                        from tools.white_footage import FootageMetadataNoMatch
                        raise FootageMetadataNoMatch(exc.scene) from exc
                except HeadlineEvidenceError:
                    if attempt >= 2:
                        raise
                    correction = ("The opening headline could not be bound to the supplied source excerpt. "
                                  "Rewrite cover_title as a short, complete factual statement directly supported "
                                  "by those facts. Do not introduce a device, person or claim absent from the "
                                  "excerpt. Preserve the spoken hook and rest where possible.")
                    break


def _archive_stage(folder, stage):
    # Only interpreter-controlled stage names, never prompts or provider responses.
    (folder / "archive_stage.json").write_text(json.dumps({"stage": stage, "published": False}) + "\n")
    print(f"ARCHIVE_PREVIEW stage={stage} published=false", flush=True)


def _render_episode(episode, day: str, folder: Path, editorial: dict, *, reusable_parts=None, white=False,
                    archive_plan=None) -> dict:
    from tools.youtube_daily import (DailyStory, _media_duration,
        _render_daily_stock_segment)
    from tools.video_briefing import align_scenes, write_captions, verify_media
    from tools.tech_video_review import select_reviewed_clip, review_final_cut, subject_bounds
    from tools.reel_credits import apply_end_card
    from tools import brand, brand_current as current
    from tools import white_spoken, white_story
    use_current = archive_plan is None and not white and current.requested("PUBLISH_HISTORY")
    from tools.tech_history_branding import (cover_contract, require_video_sequence, require_cover_sequence,
                                             BODY_LAYOUT, render_reel_cover)
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required")
    folder.mkdir(parents=True, exist_ok=True)
    narration = " ".join(scene["narration"] for scene in episode["scenes"])
    script = {**episode, "version": VERSION, "date": day, "narration": narration}
    from tools.post_evidence import bind_headline
    from tools.brand import first_sentence
    if archive_plan is not None:
        _archive_stage(folder, "headline_evidence")
    from tools import landsat_fixed_headline
    if archive_plan is not None and landsat_fixed_headline.tracked_episode(archive_plan.episode):
        # Do not send this already reviewed fixed title to the provider again.
        # Missing exact primary-source evidence fails closed before any speech.
        try:
            claim = landsat_fixed_headline.bind(cover_contract(episode)["title"], archive_plan.episode)
        except ValueError as exc:
            raise HeadlineEvidenceError("Fixed Landsat title lost its exact primary-source support") from exc
        script["headline_claim"] = claim
        (folder / "headline_evidence.json").write_text(json.dumps(claim, indent=2))
    else:
        evidence_path = folder / "source_evidence.json"
        if episode.get("source_basis") == "wikipedia_snapshot_v1":
            snapshot = episode["source_snapshot"]
            source_record = {"publisher": "Wikipedia contributors", "url": snapshot["url"], "text": snapshot["text"]}
            evidence_path.write_text(json.dumps(source_record))
        elif evidence_path.exists():
            source_record = json.loads(evidence_path.read_text())
        else:
            from tools.post_evidence import historical_source
            source_record = historical_source(episode["source"])
            evidence_path.write_text(json.dumps(source_record))
        try:
            script["headline_claim"] = bind_headline(cover_contract(episode)["title"], [source_record], folder)
        except ValueError as exc:
            raise HeadlineEvidenceError("Opening headline did not pass source evidence verification") from exc
    if archive_plan is not None:
        _archive_stage(folder, "voice_and_timing")
    audio, words = synthesize_episode(episode, folder)
    script["speech_start_seconds"] = words[0]["start"]
    duration = _media_duration(audio, ffprobe)
    if not math.isfinite(duration) or not 0 < duration:
        raise ValueError("Narration has no measurable duration")
    if white:
        script.update(presentation=white_story.FORMAT, white_spoken=white_spoken.VERSION)
        script["white_story_meme"] = white_story.plan_meme(script, duration)
    scenes = align_scenes(script, words, duration)
    script["scene_timing"] = [{"start": s["start"], "end": s["end"]} for s in scenes]
    (folder / "speech_timing.json").write_text(json.dumps(words, indent=2))
    (folder / "script.json").write_text(json.dumps(script, indent=2, ensure_ascii=False))
    cover_spec = cover_contract(episode)
    used_clips, sources, parts, photos = set(), [], [], []
    cover_photo = folder / "cover_footage_frame.jpg"
    stock = folder / "stock"
    if archive_plan is None:
        stock.mkdir(exist_ok=True)
    reusable_parts = reusable_parts or {}
    stories = [DailyStory("tech_history", f"{episode['title']} / shot {i}", scene['narration'], [], day,
                          visual_queries=scene['visual_queries']) for i, scene in enumerate(scenes)]
    if archive_plan is None:
        from tools.footage_probe import probe_all
        probe_all(stories, scenes, folder, used=used_clips, queued=bool(script.get('delivery_queue_id')))
    else:
        for i, scene in enumerate(scenes):
            try:
                archive_plan.check_duration(i, scene["end"] - scene["start"])
            except ValueError as exc:
                raise ArchiveTimingError(str(exc)) from exc
        _archive_stage(folder, "archive_render")
    # Three scene-specific shots; the single original voice track is restored at
    # final mux, so shot boundaries never splice, repeat or truncate a sentence.
    for i, scene in enumerate(scenes):
        seconds = scene["end"] - scene["start"]
        scene_audio = folder / f"voice_{i}.wav"
        subprocess.run([ffmpeg, "-y", "-i", str(audio), "-ss", str(scene["start"]), "-t", str(seconds),
                        "-c:a", "pcm_s16le", str(scene_audio)], check=True, capture_output=True)
        captions = folder / f"captions_{i}.ass"
        scene_words = [{**w, "start": w["start"] - scene["start"], "end": w["end"] - scene["start"]}
                       for w in words if scene["start"] <= w["start"] < scene["end"]]
        caption_options = {"brand_version": brand.CURRENT_THING} if use_current else {}
        if not white:
            write_captions(scene_words, captions, post_style=True, story_layout=True, **caption_options)
        story = stories[i]
        destination = folder / f"scene_{i}.mp4"
        kwargs = dict(ffmpeg=ffmpeg, audio=scene_audio, subtitles=None if white else captions, destination=destination,
                      duration=seconds, label="", headline="",
                      date_label="", story_layout=True)
        # The first footage begins immediately; every spoken second is visible.
        hidden = 0.0
        visible_seconds = seconds
        if visible_seconds <= 0:
            raise RuntimeError("Narrated scene needs visible moving footage")
        if archive_plan is not None:
            kind, media, meta = archive_plan.select(scene, i, visible_seconds)
        else:
            kind, media, meta = select_reviewed_clip(story, scene, folder, stock, i, visible_seconds, used_clips)
        if kind != "video":
            raise RuntimeError("Tech Files requires moving footage for every narrated scene")
        sources.append({**meta, "scene": i, "kind": kind})
        if use_current:
            photo, relevance = current.with_photo(folder, media, meta, i)
            photos.append(photo)
            if i == 0:
                cover_relevance = relevance
        elif i == 0 and archive_plan is None:
            from tools.tech_video_review import extract_reviewed_cover
            cover_relevance = extract_reviewed_cover(media, meta["visual_review"], cover_photo)
        from tools.tech_video_review import file_digest
        binding = {'scene_sha256': meta['visual_review']['scene_sha256'],
                   'media_sha256': meta['visual_review']['media_sha256'],
                   'captions_sha256': None if white else file_digest(captions), 'audio_sha256': file_digest(scene_audio)}
        old = reusable_parts.get(i)
        if not (old and old['binding'] == binding and destination.exists() and
                file_digest(destination) == old['part_sha256']):
            _render_daily_stock_segment(clip=media, source_credit="",
                                        subject_box=None if archive_plan is not None else subject_bounds(meta),
                                        hidden_lead_in=hidden, **kwargs)
        reusable_parts[i] = {'binding': binding, 'part_sha256': file_digest(destination)}
        parts.append(destination)
    cover = folder / "reel_cover.jpg"
    options = {}
    if use_current:
        story = current.make_story(episode["id"], cover_spec["series"], day, cover_spec["title"],
                                   [episode["source"]["name"]], narration)
        layout = current.plan(story, photos)
        current.validate_layout(layout, visuals=sources, photo_proof=cover_relevance)
        script["brand_v4"] = layout
        options["current_layout"] = layout
    elif archive_plan is not None:
        cover_relevance = archive_plan.render_cover(cover_spec["title"], cover)
        cover_photo = archive_plan.follow_photo
    elif not white:
        cover = render_reel_cover(cover_photo, cover_spec["title"], cover, series=cover_spec["series"])
    if archive_plan is not None:
        options["private_archive_credits"] = (archive_plan.credit, archive_plan.photo_credit)
    (folder / "video_sources.json").write_text(json.dumps(sources, indent=2))
    listing = folder / "scenes.txt"
    if "'" in str(folder.resolve()):
        raise ValueError("Video output paths cannot contain an apostrophe")
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    video = folder / "tech-history.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-t", str(duration), "-movflags", "+faststart", str(video)],
                   check=True, capture_output=True)
    if white:
        end_card = white_story.finish(video, folder, script, cover_photo, words, duration, ffmpeg, footage=sources)
    else:
        end_card = apply_end_card(video, folder,
            [f"Historical source: {episode['source']['name']}\n{episode['source']['url']}"], ffmpeg, ffprobe,
            series=series_name(episode), background_photo=cover_photo, opening_cover=cover, **options)
    end_card["scene_visuals"] = sources
    script["visual_credits"] = end_card.get("caption_credits", [])
    (folder / "script.json").write_text(json.dumps(script, indent=2))
    caption = build_caption(episode, day, credits=script["visual_credits"], layout=script.get("brand_v4"))
    (folder / "caption.txt").write_text(caption, encoding="utf-8")
    (folder / "source_end_card.json").write_text(json.dumps(end_card, indent=2))
    if archive_plan is None:
        require_video_sequence(end_card, episode["scenes"])
    else:
        require_video_sequence(end_card, scenes, archive_plan=archive_plan)
    if not white:
        require_cover_sequence(end_card, cover)
    media_options = {"allow_white": True} if white else {}
    if archive_plan is not None:
        media_options["private_archive"] = True
    quality = verify_media(video, ffmpeg, ffprobe, end_card=end_card, **media_options)
    from tools.tech_video_review import FinalSceneRejected
    try:
        final_options = {}
        if use_current:
            from tools.reel_opening import DURATION
            final_options["first_clear_frame"] = DURATION
        if archive_plan is not None:
            _archive_stage(folder, "finished_video_qa")
            final_options["archive_plan"] = archive_plan
        final_reviews = review_final_cut(video, scenes, folder, sources, **final_options)
    except FinalSceneRejected as exc:
        exc.scene_data = scenes[exc.scene]
        exc.reusable_parts = reusable_parts
        raise
    quality.update({"version": VERSION, "episode_id": episode["id"], "caption_timing": "speech_word_boundaries",
                    "body_layout": white_story.FORMAT if white else BODY_LAYOUT,
                    "narration_pacing": "syntax_pauses_v1",
                    "source": episode["source"], "script_sha256": hashlib.sha256(narration.encode()).hexdigest(),
                    "cover_sha256": hashlib.sha256(cover.read_bytes()).hexdigest(),
                    "cover_contract": cover_spec,
                    "caption_sha256": hashlib.sha256(caption.encode()).hexdigest(),
                    "source_end_card": end_card,
                    "editorial_review": episode["reviewed_at"], "human_video_review": "not_performed",
                    "automated_review": {"passed": True, "editorial": editorial,
                        "final_scenes": final_reviews}})
    quality["render_run_id"] = (archive_plan.receipt_run_id if archive_plan is not None else os.getenv("GITHUB_RUN_ID", ""))
    if archive_plan is not None:
        quality["archive_preview"] = archive_plan.marker
    if white:
        quality["white_words"] = words
        quality["brand"] = {"cover": {"sha256": quality["cover_sha256"], "photo": {
            "sha256": cover_relevance["photo_sha256"]}}, "cover_relevance": cover_relevance}
        quality["scene_visuals"] = sources
    else:
        quality["brand"] = {"caption_tokens": brand.current_tokens() if use_current else brand.tokens(),
            "cover": brand.manifest(cover), "end": brand.manifest(folder / "source_end_card.png"),
            "cover_relevance": cover_relevance}
    (folder / "video_quality.json").write_text(json.dumps(quality, indent=2))
    from tools.prepublish_qa import check_reel
    if archive_plan is not None:
        check_reel(folder, archive_plan=archive_plan)
    else:
        check_reel(folder)
    return {"video": str(video), "cover": str(cover), "caption": caption, "quality": quality}


def publication_day_guard(day, today, recovery=False, queued=False):
    # Recovery is explicit and applies only to this reviewed evergreen catalog.
    if day != today and not (recovery and day < today):
        raise ValueError("Only today's Eastern date can be published; past episodes require explicit recovery")


def run_tech_history(date_value=None, *, publish=False, output_dir=None, state_token="", prepared_dir=None, recovery=False) -> dict:
    from tools.tech_history_state import HistoryLedger, find_published
    now = datetime.now(TZ)
    day = date.fromisoformat(date_value) if date_value else now.date()
    from tools.delivery_queue import request as queued_request, defer, acknowledge
    queue_key = ""
    if prepared_dir:
        queue_key = json.loads((Path(prepared_dir) / "script.json").read_text()).get("delivery_queue_id", "")
    queued = queued_request(state_token, queue_key) if queue_key else None
    if queued and (queued["date"] != day.isoformat() or queued["script"].get("id") != json.loads((Path(prepared_dir) / "script.json").read_text()).get("id")):
        raise ValueError("Queued Origins identity/date mismatch")
    if publish:
        publication_day_guard(day, now.date(), recovery, queued=queued is not None)
    catalog = load_catalog()
    stamp = day.isoformat()
    ledger = HistoryLedger(state_token) if publish else None
    previous, sha = ledger.read(stamp) if ledger else (None, None)
    if previous and previous["state"] == "deferred":
        previous = None
    if previous:
        if previous["state"] == "publishing":
            media_id = find_published(previous["marker"])
            if not media_id:
                raise RuntimeError("Previous Instagram attempt is uncertain. Review it before clearing the durable intent; automatic retry blocked")
            previous.update(state="published", instagram_reel_media_id=media_id)
            ledger.write(previous, sha)
        result = {"ok": True, "skipped": True, "skip_reason": "already_published", **previous}
        if previous.get("story_state") == "publishing":
            result["warning"] = "Reel already published; Story outcome is unconfirmed. Review before retrying the Story."
        return result
    episode, remaining = select_episode(day, catalog, token=state_token)
    if publish and recovery:
        existing = find_published(marker_for(stamp, episode))
        if existing:
            return {"ok": True, "skipped": True, "skip_reason": "already_published",
                    "date": stamp, "episode_id": episode["id"], "instagram_reel_media_id": existing}
    if publish and (not os.getenv("IG_GRAPH_ACCESS_TOKEN") or not os.getenv("IG_GRAPH_USER_ID")):
        raise RuntimeError("Instagram credentials are missing")
    folder = Path(prepared_dir or output_dir) if prepared_dir or output_dir else Path("output/tech_history") / stamp
    if prepared_dir:
        from tools.tech_history_artifact import require_queued_export, validate_artifact
        rendered = validate_artifact(folder, stamp, token=state_token)
        if queued:
            require_queued_export(folder, queued, rendered["quality"])
    else:
        rendered = render_episode(episode, stamp, folder, token=state_token)
    result = {"ok": True, "date": stamp, "episode_id": episode["id"], "published": False,
              "video": rendered["video"], "cover": rendered["cover"], "quality": rendered["quality"],
              "remaining_episodes": remaining}
    if remaining <= 3:
        result["warning"] = f"Only {remaining} reviewed episodes remain after this one. Add more before the queue runs out."
    if publish:
        from tools.brand import CURRENT_THING
        from tools.brand_current import require_approved_for_publish
        tokens = rendered["quality"].get("brand", {}).get("caption_tokens", {})
        require_approved_for_publish(tokens.get("version") == CURRENT_THING)
        deferred = defer(folder, "origins", stamp, state_token, reserve=True)
        if deferred:
            return deferred
        publication_day_guard(day, datetime.now(TZ).date(), recovery, queued=queued is not None)
        from tools.instagram_graph import publish_reel
        intent = {"date": stamp, "episode_id": episode["id"], "state": "publishing", "marker": marker_for(stamp, episode),
                  "created_at": datetime.now(TZ).isoformat(), "video_sha256": rendered["quality"]["sha256"]}
        sha = ledger.write(intent, sha)  # Atomic create/replace of this known-unpublished deferred intent.
        from tools.publishing_window import WindowClosedBeforePublish
        try:
            posted = publish_reel(rendered["video"], rendered["caption"], str(folder), cover_path=rendered["cover"])
        except WindowClosedBeforePublish:
            deferred = defer(folder, "origins", stamp, state_token)
            ledger.write({**intent, "state": "deferred", "queue_id": deferred["queue_id"]}, sha)
            return deferred
        if not posted.get("instagram_reel_media_id"):
            raise RuntimeError("Instagram returned no media ID; durable intent retained for reconciliation")
        record = {**intent, **posted, "state": "published", "published_at": datetime.now(TZ).isoformat()}
        sha = ledger.write(record, sha)
        from tools.reel_pacing import confirm
        confirm(state_token, f"{stamp}-origins", posted["instagram_reel_media_id"])
        result.update(posted, published=True)
        acknowledge(state_token, queue_key, posted["instagram_reel_media_id"])
        # A separate durable intent prevents a Story error from retrying the Reel
        # or blindly repeating a Story whose publish response was lost.
        from tools.instagram_graph import publish_video_story
        try:
            story_intent = {**record, "story_state": "publishing"}
            sha = ledger.write(story_intent, sha)
            story = publish_video_story(rendered["video"], str(folder))
            if not story.get("instagram_video_story_media_id"):
                raise RuntimeError("Instagram returned no Story media ID")
            result.update(story)
            ledger.write({**story_intent, **story, "story_state": "published"}, sha)
            result["story_state"] = "published"
        except Exception as exc:
            result.setdefault("video_story_posted", False)
            result.update(story_state="unconfirmed", story_error=str(exc))
            warning = "Reel published, but Story sharing is unconfirmed. Review before retrying the Story."
            result["warning"] = " ".join(filter(None, [result.get("warning"), warning]))
    (folder / "run.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    from dotenv import load_dotenv
    load_dotenv(Path.cwd() / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--check-audio", action="store_true", help="Measure every queued script without rendering or publishing")
    args = parser.parse_args()
    if args.check_audio:
        if args.publish:
            parser.error("Audio checks cannot publish")
        check_queue_audio(args.output or Path("output/tech_history/audio-review"))
        return
    print(json.dumps(run_tech_history(args.date, publish=args.publish, output_dir=args.output), indent=2))


if __name__ == "__main__":
    main()
