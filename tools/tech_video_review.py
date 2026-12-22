"""Frame-based stock selection and final-cut review; unavailable is never pass."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import time

from PIL import Image, ImageChops, ImageDraw, ImageStat
import requests

from tools.tech_video_editor import PROMPTS, digest, policy, policy_digest

PROVIDER_COOLDOWN = {}


def _cooldown_provider(provider, response):
    try:
        seconds = int(response.headers.get('Retry-After', ''))
    except (AttributeError, TypeError, ValueError, OverflowError):
        seconds = 300
    PROVIDER_COOLDOWN[provider] = time.monotonic() + max(60, min(900, seconds))


class VisualPlanRejected(RuntimeError):
    """Available footage cannot show this plan; revise the plan, not the gate."""


class MissingVideoProvenance(ValueError):
    """Tech Files artifact has no reviewed video record for a narrated scene."""


class NegativeFrameVerdict(VisualPlanRejected):
    """The reviewer explicitly rejected the visible subject, not a provider failure."""

    def __init__(self, message, *, report=None, cache_report=None):
        super().__init__(message)
        self.report = report
        self.cache_report = cache_report


class FinalSceneRejected(VisualPlanRejected):
    def __init__(self, scene, candidate, scene_sha256, media_sha256, reason, evidence):
        self.stage, self.scene, self.candidate = 'finished', scene, candidate
        self.scene_sha256, self.media_sha256 = scene_sha256, media_sha256
        self.policy_sha256, self.reason, self.evidence = policy_digest(), reason, evidence
        super().__init__(f'Finished scene {scene} rejected: {reason}')


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def extract_reviewed_cover(video, review, destination):
    """Use a bound frame from the cleared opening footage."""
    from tools.reel_credits import decoded_frame
    if file_digest(video) != review.get("media_sha256"):
        raise ValueError("Opening footage changed after its visual review")
    proof = review["frames"][len(review["frames"]) // 2]
    frame = decoded_frame(video, shutil.which("ffmpeg"), proof["at_seconds"])
    measured = frame.copy()
    measured.thumbnail((640, 640))
    if hashlib.sha256(measured.tobytes()).hexdigest() != proof["frame_sha256"]:
        raise ValueError("Cover frame differs from the reviewed source frame")
    frame.save(destination, "JPEG", quality=96)
    return {"reviewed": True, "photo_sha256": file_digest(destination),
            "media_sha256": review["media_sha256"], **proof}


def sample_sheet(video: Path, times, destination: Path):
    from tools.reel_credits import decoded_frame
    frames, evidence = [], []
    sheet = Image.new("RGB", (360 * len(times), 668), "#181818")
    for index, stamp in enumerate(times):
        frame = decoded_frame(video, shutil.which("ffmpeg"), stamp)
        frame.thumbnail((640, 640))
        destination.parent.mkdir(parents=True, exist_ok=True)
        frame.save(destination.with_name(destination.stem + f"_frame_{index}.jpg"), "JPEG", quality=90)
        display = frame.copy()
        display.thumbnail((360, 640))
        frames.append(frame.resize((96, 96)))
        sheet.paste(display, (index * 360 + (360-display.width)//2, 28 + (640-display.height)//2))
        ImageDraw.Draw(sheet).text((index * 360 + 10, 7), f"{stamp:.3f} seconds", fill="white")
        evidence.append({"at_seconds": stamp, "frame_sha256": hashlib.sha256(frame.tobytes()).hexdigest()})
    differences = [sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)/3
                   for a, b in zip(frames, frames[1:])]
    if not differences or max(differences) < 0.25:
        raise VisualPlanRejected("Sampled scene has no detectable visual change")
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, "JPEG", quality=88)
    return destination.read_bytes(), evidence


def require_frame_verdict(verdict, timestamps, index, *, stage="finished", bar=None):
    rules = policy()
    minimum = rules['min_visual_score'] if bar is None else bar
    if minimum != rules['min_visual_score'] and not (rules.get('below_bar', {}).get('enabled') is True
            and minimum == rules['below_bar']['min_visual_score']):
        raise VisualPlanRejected('Unsupported visual review threshold')
    area_floor = max(rules['min_subject_area'], rules['below_bar']['min_subject_area']) if bar is not None else rules['min_subject_area']
    if not isinstance(verdict, dict):
        raise VisualPlanRejected("Missing frame verdict")
    if (not isinstance(verdict, dict) or verdict.get("scene") != index
            or type(verdict.get("score")) is not int
            or not minimum <= verdict["score"] <= 5
            or verdict.get("subject_visible") is not True
            or verdict.get("contradiction") is not False
            or verdict.get("synthetic_or_still") is not False
            or type(verdict.get("text_readable")) is not bool
            or (stage != "source" and verdict.get("text_readable") is not True)):
        raise VisualPlanRejected("Visible footage rejected: " + str(verdict.get("reason", "incomplete verdict"))[:250])
    evidence = verdict.get("evidence")
    if (not isinstance(evidence, list) or len(evidence) != len(timestamps)
            or any(not isinstance(e, dict) or type(e.get("at_seconds")) not in (int, float)
                   or abs(e["at_seconds"] - t) > 0.02
                   or not isinstance(e.get("observation"), str) or len(e["observation"].strip()) < 12
                   for e, t in zip(evidence, timestamps))):
        raise VisualPlanRejected("Frame review lacks timestamped observations")
    for item in evidence:
        box = item.get("subject_box")
        if (not isinstance(box, list) or len(box) != 4
                or any(type(v) not in (int, float) for v in box)
                or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)
                or (box[2] - box[0]) * (box[3] - box[1]) < area_floor):
            raise VisualPlanRejected("Required subject is missing or only a small background prop")


def normalize_boxes(verdict):
    """Convert explicitly declared 0–1000 coordinates, without guessing units."""
    from copy import deepcopy
    verdict = deepcopy(verdict)
    if not isinstance(verdict, dict) or verdict.get("coordinate_space") not in {"normalized_1000", "normalized_1"}:
        raise VisualPlanRejected("Visual review must declare its coordinate space")
    scale = 1000 if verdict["coordinate_space"] == "normalized_1000" else 1
    evidence = verdict.get("evidence")
    if not isinstance(evidence, list) or not all(isinstance(e, dict) for e in evidence):
        raise VisualPlanRejected("Invalid frame evidence")
    for item in evidence:
        box = item.get("subject_box")
        if not isinstance(box, list) or len(box) != 4 or any(type(v) not in (int, float) for v in box):
            raise VisualPlanRejected("Invalid subject coordinates")
        item["subject_box"] = [v / scale for v in box]
    verdict["coordinate_space"] = "normalized_1"
    return verdict


def require_consistent_observations(scene, verdict):
    """Do not accept a positive verdict when a sampled observation says the subject is absent."""
    anchors = {str(anchor).strip() for plan in scene.get("visual_queries", [])
               if isinstance(plan, (list, tuple)) and len(plan) == 2 and isinstance(plan[1], list)
               for anchor in plan[1] if isinstance(anchor, str) and len(anchor.strip()) >= 3}
    for evidence in verdict.get("evidence", []):
        observation = str(evidence.get("observation", ""))
        for anchor in anchors:
            escaped = re.escape(anchor)
            if (re.search(r"\bno\s+(?:recognizable\s+|visible\s+)?" + escaped + r"\b", observation, re.I)
                    or re.search(r"\b" + escaped + r"\b.{0,35}\b(?:not visible|absent|not present)\b", observation, re.I)):
                raise VisualPlanRejected("Frame observation says the required subject is absent")


def _cached_report(entry, video, scene, index, times, stage, bar):
    if entry.get('kind') not in {'positive', 'negative'}:
        return None
    report = entry.get('report')
    if not isinstance(report, dict) or report.get('stage') != stage or report.get('scene') != index:
        return None
    if report.get('media_sha256') != file_digest(video) or [f.get('at_seconds') for f in report.get('frames', [])] != times:
        return None
    if not report.get('model') or not all(f.get('frame_sha256') for f in report.get('frames', [])):
        return None
    verdict = report.get('verdict')
    if (not isinstance(verdict, dict) or verdict.get('scene') != index or type(verdict.get('score')) is not int
            or any(type(verdict.get(k)) is not bool for k in ('subject_visible', 'contradiction', 'synthetic_or_still', 'text_readable'))
            or not isinstance(verdict.get('evidence'), list) or len(verdict['evidence']) != len(times)
            or any(not isinstance(item, dict) or item.get('at_seconds') != stamp
                   or not isinstance(item.get('observation'), str) or len(item['observation'].strip()) < 12
                   for item, stamp in zip(verdict['evidence'], times))):
        return None
    report = {**report, 'scene_sha256': digest(scene), 'policy_sha256': policy_digest()}
    try:
        require_frame_verdict(report['verdict'], times, index, stage=stage, bar=bar)
        require_consistent_observations(scene, report['verdict'])
    except (VisualPlanRejected, KeyError, TypeError, ValueError) as exc:
        near = policy().get('below_bar', {})
        if stage == 'source' and near.get('enabled'):
            try:
                require_frame_verdict(report['verdict'], times, index, stage=stage, bar=near['min_visual_score'])
                require_consistent_observations(scene, report['verdict'])
            except (VisualPlanRejected, KeyError, TypeError, ValueError):
                pass
            else:
                error = NegativeFrameVerdict(str(exc), report=report)
                error.cache_hit = True
                raise error
        error = NegativeFrameVerdict(str(exc))
        error.cache_hit = True
        raise error
    return report


def review_frames(video, scene, index, times, folder, *, stage, bar=None, candidate=None):
    from tools.review_cache import cache_key, candidate_identity, put
    times = [round(t, 3) for t in times]
    key = cache_key(stage, file_digest(video), scene, index, times) if Path(video).is_file() else None
    try:
        result = _review_frames(video, scene, index, times, folder, stage=stage, bar=bar)
    except NegativeFrameVerdict as exc:
        saved_report = exc.report or exc.cache_report
        if key and saved_report and not getattr(exc, 'cache_hit', False):
            entry = {'kind': 'negative', 'report': saved_report, 'reason': str(exc)[:250],
                     'candidate': candidate_identity(candidate or {})}
            put(key, entry)
            if candidate and stage == 'source':
                put(cache_key(stage, candidate_identity(candidate), scene, index, times), entry)
        raise
    cache_hit = result.pop('_durable_cache_hit', False)
    if key and not cache_hit:
        put(key, {'kind': 'positive', 'report': result, 'candidate': candidate_identity(candidate or {})})
    return result


def _review_frames(video, scene, index, times, folder, *, stage, bar=None):
    from tools.openrouter_client import review_json
    times = [round(t, 3) for t in times]
    cached = folder / f"{stage}_{index}.json"
    if cached.exists():
        try:
            report = json.loads(cached.read_text())
            if (report["stage"] == stage and report["scene"] == index
                    and report["media_sha256"] == file_digest(video)
                    and report["scene_sha256"] == digest(scene)
                    and report["policy_sha256"] == policy_digest()
                    and [f["at_seconds"] for f in report["frames"]] == times
                    and all(f.get("frame_sha256") for f in report["frames"])
                    and isinstance(report["model"], str) and report["model"].strip()):
                require_frame_verdict(report["verdict"], times, index, stage=stage, bar=bar)
                require_consistent_observations(scene, report["verdict"])
                return report
        except (KeyError, TypeError, ValueError, OSError, VisualPlanRejected):
            pass  # Changed bytes/timing/policy or corrupt review requires fresh QA.
    from tools.review_cache import cache_key, get
    entry = get(cache_key(stage, file_digest(video), scene, index, times)) if Path(video).is_file() else None
    if entry:
        try:
            result = _cached_report(entry, video, scene, index, times, stage, bar)
        except (KeyError, TypeError, ValueError, OSError):
            result = None
        if result is not None:
            result['_durable_cache_hit'] = True
            return result
    _, frames = sample_sheet(video, times, folder / f"{stage}_{index}.jpg")
    # Send individual native-aspect images, never a padded portrait canvas.
    # One request covers all three timestamps; missing evidence fails closed.
    images = [(folder / f"{stage}_{index}_frame_{i}.jpg").read_bytes() for i in range(len(times))]
    def negative_report(verdict, model):
        if not Path(video).is_file():
            return None
        return {'stage': stage, 'scene': index, 'media_sha256': file_digest(video),
                'scene_sha256': digest(scene), 'policy_sha256': policy_digest(), 'frames': frames,
                'verdict': verdict, 'model': model, 'frame_models': [model]}
    from tools.openrouter_client import ReviewUnavailable
    excluded = []
    correction = None
    for attempt in range(2):
        response = review_json(system=(PROMPTS / "tech_video_frames.md").read_text(),
            user=json.dumps({"stage": stage,
                "sequence_motion_check": "detectable visual change across three sampled frames",
                "instruction": "Return verdict fields, not a copy of this request. Review all three images.",
                **({"previous_format_error": correction} if correction else {}),
                "scenes": [{"scene": index, "narration": scene["narration"],
                    "headline": scene["headline"], "visual_contract": scene["visual_contract"],
                    "timestamps": times}]}), images=images, max_tokens=2400, exclude_models=excluded)
        (folder / f"{stage}_{index}_raw_{attempt}.json").write_text(json.dumps(response, indent=2))
        values = response.get("scenes")
        try:
            if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], dict):
                raise ValueError("Incomplete visual verdict")
            value = values[0]
            flags = ("subject_visible", "contradiction", "synthetic_or_still", "text_readable")
            if (type(value.get("score")) is not int or not 0 <= value["score"] <= 5
                    or value.get("scene") != index or not response.get("_review_model")
                    or any(type(value.get(k)) is not bool for k in flags)):
                raise ValueError("Missing typed verdict fields")
            minimum = policy()['min_visual_score'] if bar is None else bar
            if value["score"] < minimum or not value["subject_visible"] or value["contradiction"] or value["synthetic_or_still"]:
                evidence = value.get('evidence')
                if (not isinstance(evidence, list) or len(evidence) != len(times)
                        or any(not isinstance(item, dict) or type(item.get('at_seconds')) not in (int, float)
                               or abs(item['at_seconds'] - stamp) > .02
                               or not isinstance(item.get('observation'), str) or len(item['observation'].strip()) < 12
                               for item, stamp in zip(evidence, times))):
                    raise ValueError('Negative visual verdict lacks timestamped observations')
                near = policy().get('below_bar', {})
                if (stage == 'source' and bar is None and near.get('enabled') is True
                        and value['score'] == near.get('min_visual_score') and value['subject_visible']
                        and not value['contradiction'] and not value['synthetic_or_still']):
                    try:
                        near_verdict = normalize_boxes(value)
                        require_frame_verdict(near_verdict, times, index, stage='source', bar=near['min_visual_score'])
                        require_consistent_observations(scene, near_verdict)
                    except (VisualPlanRejected, ValueError, KeyError, TypeError):
                        pass
                    else:
                        report = {'stage': stage, 'scene': index, 'media_sha256': file_digest(video),
                                  'scene_sha256': digest(scene), 'policy_sha256': policy_digest(),
                                  'frames': frames, 'verdict': near_verdict, 'model': response['_review_model'],
                                  'frame_models': [response['_review_model']]}
                        raise NegativeFrameVerdict('Visible footage below normal score threshold', report=report)
                try:
                    negative_verdict = normalize_boxes(value)
                except VisualPlanRejected:
                    negative_verdict = value
                saved_negative = negative_report(negative_verdict, response['_review_model'])
                raise NegativeFrameVerdict("Visible footage rejected: " + str(value.get("reason", "wrong subject"))[:250], cache_report=saved_negative)
            try:
                verdict = normalize_boxes(value)
            except VisualPlanRejected as exc:
                raise ValueError(str(exc)) from exc
            if len(verdict.get("evidence", [])) != len(times):
                raise ValueError("Missing timestamped frames")
            try:
                require_consistent_observations(scene, verdict)
            except VisualPlanRejected as exc:
                raise NegativeFrameVerdict(str(exc), cache_report=negative_report(verdict, response['_review_model'])) from exc
            models = [response.get("_review_model")]
            if not models[0]:
                raise ValueError("Visual review model missing")
            try:
                require_frame_verdict(verdict, times, index, stage=stage, bar=bar)
            except VisualPlanRejected as exc:
                boxes = [item.get('subject_box') for item in verdict.get('evidence', []) if isinstance(item, dict)]
                valid_boxes = (len(boxes) == len(times) and all(isinstance(box, list) and len(box) == 4
                    and all(type(value) in (int, float) for value in box)
                    and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1 for box in boxes))
                too_small = valid_boxes and any((box[2] - box[0]) * (box[3] - box[1]) < policy()['min_subject_area'] for box in boxes)
                if too_small or (stage == 'finished' and verdict.get('text_readable') is False and valid_boxes):
                    raise NegativeFrameVerdict(str(exc), cache_report=negative_report(verdict, response['_review_model'])) from exc
                raise ValueError(str(exc)) from exc
            break
        except ValueError as exc:
            excluded.append(response.get("_review_model", ""))
            if attempt:
                raise ReviewUnavailable("Malformed visual reviews; retain the edit instead of changing its shot plan") from exc
            correction = (f"Previous response could not be validated: {exc}. "
                          "Return a complete independent verdict with one evidence item per supplied timestamp.")

    report = {"stage": stage, "scene": index, "media_sha256": file_digest(video),
              "scene_sha256": digest(scene), "policy_sha256": policy_digest(),
              "frames": frames, "verdict": verdict, "model": ", ".join(dict.fromkeys(models)),
              "frame_models": models}
    (folder / f"{stage}_{index}.json").write_text(json.dumps(report, indent=2))
    require_frame_verdict(verdict, times, index, stage=stage, bar=bar)
    if not report["model"]:
        raise VisualPlanRejected("Visual review model missing")
    return report


def subject_bounds(meta):
    if "metadata_evidence" in meta["visual_review"]:
        return None
    boxes = [e["subject_box"] for e in meta["visual_review"]["verdict"]["evidence"]]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def source_review_bar(meta, index):
    """Only a bound score-3 source review may authorize the alternate bar."""
    marker = meta.get('below_bar')
    if marker is None:
        return None
    rules = policy()
    floor = rules.get('below_bar', {})
    review = meta.get('visual_review', {})
    verdict = review.get('verdict', {})
    if (floor.get('enabled') is not True or not isinstance(marker, dict)
            or marker.get('scene') != index or marker.get('check') != 'min_visual_score'
            or marker.get('required') != rules['min_visual_score']
            or marker.get('observed') != floor.get('min_visual_score')
            or verdict.get('score') != marker['observed']
            or marker.get('candidate_url') != meta.get('stock_url')
            or not meta.get('stock_url')):
        raise VisualPlanRejected('Invalid below-bar source binding')
    return floor['min_visual_score']


def interleave_sources(candidates):
    """Give alternate providers a turn within the existing candidate budget."""
    from itertools import zip_longest
    groups = {}
    for candidate in candidates:
        groups.setdefault(candidate.get("provider", "unknown"), []).append(candidate)
    return [candidate for row in zip_longest(*groups.values()) for candidate in row if candidate is not None]


def known_subject_mismatch(scene, candidate):
    # Inspected 2026-10-18: Pexels 7140937 is a wired multiport switch,
    # incorrectly classified as Wi-Fi by a free reviewer. It is valid network
    # footage, so reject it only for the incompatible wireless-router subject.
    text = scene.get("visual_contract", {}).get("must_show", "").lower()
    description = " ".join(str(candidate.get(key, "")) for key in
                           ("title", "description", "stock_title", "stock_description")).lower()
    verdict = candidate.get("visual_review", {}).get("verdict", {})
    description += " " + " ".join(str(item.get("observation", "")) for item in verdict.get("evidence", []) if isinstance(item, dict)).lower()
    if ((scene.get("metadata_subject") == "desktop_workflow"
             or re.search(r"\b(?:macbook laptop|mac desktop|desktop computer|desktop software)\b", text))
            and re.search(r"\b(?:skydive|skydivers?|skydiving|parachut\w*|aircraft|airplanes?|planes?|aviation|tarmac)\b", description)):
        return True
    if (re.search(r"\b(?:game development|video game|gaming monitor|3d modeling)\b", text)
            and re.search(r"\b(?:3[ -]?d[ -]?print(?:er|ing)?s?|filament|extruder)\b", description)):
        return True
    if (re.search(r"\b(?:financial documents|financial report|business report)\b", text)
            and re.search(r"\b(?:cpu|processors?|microchips?|semiconductor|server racks?)\b", description)):
        return True
    if (re.search(r"\b(?:batter(?:y|ies)|cr2032)\b", text)
            and re.search(r"\b(?:euro|dollar|currency|coins?)\b", description)
            and not re.search(r"\b(?:batter(?:y|ies)|cr2032|coin cell|button cell)\b", description)):
        return True
    return (str(candidate.get("remote_id") or candidate.get("stock_remote_id")) == "7140937"
            and str(candidate.get("provider") or candidate.get("stock_provider")).lower() == "pexels"
            and bool(re.search(r"(?:wi\W*fi|wireless).*router", text)))


def select_reviewed_clip(story, scene, folder, stock, index, seconds, used, *, record_usage=True):
    for attempt in range(2):
        try:
            return _select_reviewed_clip_once(story, scene, folder, stock, index, seconds, used, record_usage=record_usage)
        except VisualPlanRejected:
            if attempt:
                raise
            print(f"Scene {index}: trying a fresh set of footage candidates.", flush=True)


def restore_reviewed_clip(final, meta, report):
    """Small checkpoints may omit video bytes; recover only the exact reviewed file."""
    from tools.youtube_daily import _search_stock_video_candidates, _download_stock_video, _stock_video_memory_key
    url = meta.get("stock_video_url")
    try:
        if not url:
            # Older checkpoints retained provenance but not the download URL.
            candidates = _search_stock_video_candidates(meta.get("stock_query", ""), limit=12)
            match = next((c for c in candidates if _stock_video_memory_key(c) == _stock_video_memory_key(meta)
                          and c.get("source_url") == meta.get("stock_url")), None)
            url = match.get("video_url") if match else None
        if not url:
            return False
        download = final.with_suffix(".restore.mp4")
        try:
            _download_stock_video(url, download)
            if file_digest(download) != report.get("media_sha256"):
                return False  # Changed footage must receive a fresh review.
            download.replace(final)
            return True
        finally:
            download.unlink(missing_ok=True)
    except (requests.RequestException, OSError, RuntimeError, ValueError):
        return False


def _select_reviewed_clip_once(story, scene, folder, stock, index, seconds, used, *, record_usage=True):
    from tools.openrouter_client import ReviewUnavailable
    from tools.footage_diagnostics import log_failure, log_success
    from tools.reel_visuals import subject_queries
    from tools.youtube_daily import (_search_stock_video_candidates, _download_stock_video,
        _media_duration, _stock_video_memory_key, _recent_stock_video_keys, _stock_target_date,
        _record_stock_video_use)
    from tools.tech_video_query_plan import provenance, query_plan
    from tools.tech_video_attempts import SceneAttempts
    from tools.footage_probe import StockSearchErrors, cached_search, eligible_candidates, long_enough
    from tools.white_footage import (FootageMetadataNoMatch, WHITE_METADATA_METHOD,
                                     metadata_decision, require_concrete_subject_plan)

    strict_white = scene.get("metadata_method") == WHITE_METADATA_METHOD
    if strict_white:
        approved_plan = require_concrete_subject_plan(scene, index)
    planned = [] if strict_white and not story.visual_queries else subject_queries(story)
    if [(q, tuple(a)) for q, a in scene.get("visual_queries", [])] != planned:
        raise VisualPlanRejected("Scene and search plans do not match")
    searches_plan = query_plan(approved_plan if strict_white else require_concrete_subject_plan(scene, index))
    ledger = SceneAttempts(folder, scene, index, seconds, metadata=True)
    stock.mkdir(parents=True, exist_ok=True)
    final = stock / f"clip_{index:02d}.mp4"
    sidecar = final.with_suffix(".json")
    cached_review = stock / f"clip_{index:02d}.review.json"
    review_folder = folder / "visual_review" / f"scene_{index}"
    review_folder.mkdir(parents=True, exist_ok=True)
    times = [round(seconds * fraction, 3) for fraction in (.12, .5, .88)]
    attempts, searches = [], []

    def record(candidate, query, proof, reason, *, broadened=False):
        attempt = {"scene": index, "query": query, "broadened": broadened,
                   "source_url": candidate.get("source_url") or candidate.get("stock_url"),
                   **proof, "accepted": reason == "pass", "reason": reason}
        attempts.append(attempt)
        (review_folder / "attempts.json").write_text(json.dumps(attempts, indent=2))
        print("FOOTAGE_METADATA " + json.dumps(attempt, sort_keys=True), flush=True)
        return attempt

    def inspect_media(video, proof, directory):
        if _media_duration(video, shutil.which("ffprobe")) + .05 < seconds:
            raise VisualPlanRejected("Clip is shorter than its spoken scene")
        _, frames = sample_sheet(video, times, directory / "metadata.jpg")
        return {"stage": "source", "scene": index, "scene_sha256": digest(scene),
                "policy_sha256": policy_digest(), "media_sha256": file_digest(video),
                "frames": frames, "metadata_evidence": proof}

    def save(video, meta, query, report):
        if video != final:
            shutil.copyfile(video, final)
        meta["stock_query"] = query
        meta["query_provenance"] = provenance(scene, index, query, report)
        sidecar.write_text(json.dumps(meta, indent=2))
        cached_review.write_text(json.dumps(report, indent=2))
        used.add(_stock_video_memory_key(meta))
        if record_usage:
            _record_stock_video_use(_stock_target_date(stock), meta)
        log_success(index, searches, sum(item["accepted"] for item in attempts))
        return "video", final, {**meta, "visual_review": report}

    if "locked_archive_scene" in scene:
        from tools import locked_reel_preview as lock, manual_reel

        if record_usage or index not in lock.VIDEO or index != scene["locked_archive_scene"]:
            raise manual_reel.Held("locked_archive_scene_not_allowed")
        candidate = lock.video_candidate(index)
        proof, reason = metadata_decision(scene, candidate)
        query = searches_plan[0][0]
        if (reason != "pass" or _stock_video_memory_key(candidate) in used or not ledger.begin(candidate, query, False)):
            raise manual_reel.Held("locked_archive_scene_not_cleared")
        video = review_folder / "locked-archive.mp4"
        video.unlink(missing_ok=True)
        lock.prepare_video(index, video, seconds)
        report = inspect_media(video, proof, review_folder / "locked")
        ledger.finish(candidate, "source_approved", media_sha256=report["media_sha256"])
        meta = {"stock_" + ("url" if key == "source_url" else key): value for key, value in candidate.items()}
        meta["locked_archive"] = lock.PROFILE
        return save(video, meta, query, report)

    if sidecar.exists() and cached_review.exists():
        try:
            previous, review = json.loads(sidecar.read_text()), json.loads(cached_review.read_text())
            query = previous["stock_query"]
            stored_query = next((row for row in searches_plan if row[0] == query), None)
            proof, reason = metadata_decision(scene, previous)
            if (reason == "pass" and not ledger.rejected(previous, review.get("media_sha256", ""))
                    and _stock_video_memory_key(previous) not in used
                    and stored_query is not None and not previous.get("below_bar")
                    and (final.exists() or restore_reviewed_clip(final, previous, review))
                    and file_digest(final) == review.get("media_sha256")):
                report = inspect_media(final, proof, review_folder / "cached")
                entry = ledger.entry(previous)
                if entry and entry["status"] == "source_rejected":
                    raise VisualPlanRejected("Cached footage was already rejected")
                if not entry and (ledger.approved_count() >= 3 or not ledger.begin(previous, query, stored_query[2])):
                    raise VisualPlanRejected("Cached footage exceeds scene budget")
                ledger.finish(previous, "source_approved", media_sha256=report["media_sha256"])
                record(previous, query, proof, "pass", broadened=stored_query[2])
                return save(final, previous, query, report)
            if reason != "pass":
                record(previous, query, proof, reason)
        except (VisualPlanRejected, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            pass

    if ledger.approved_count() >= 3:
        ledger.exhausted("three_metadata_approved_clips")
        raise FootageMetadataNoMatch(index)
    recent = _recent_stock_video_keys(_stock_target_date(stock))
    seen, search_errors, limited_providers, skipped_for_limit = set(), [], set(), 0
    limit = policy()["max_visual_candidates_per_scene"]
    downloaded = 0
    for query, anchors, broadened in searches_plan:
        errors = StockSearchErrors()
        try:
            cached = cached_search(folder, index, query)
            if cached is None:
                candidates = _search_stock_video_candidates(query, limit=12, errors=errors)
            else:
                candidates, errors = cached
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            errors.append(type(exc).__name__)
            candidates = []
        if errors:
            search_errors.extend(errors)
            print("FOOTAGE_SEARCH_ERROR " + json.dumps({"scene": index, "query": query, "errors": errors,
                                                         "returned": len(candidates)}), flush=True)
        approved = []
        for candidate in candidates:
            key = _stock_video_memory_key(candidate)
            if key and key in seen:
                continue
            proof, reason = metadata_decision(scene, candidate)
            if reason == "pass":
                approved.append(candidate)
            else:
                record(candidate, query, proof, reason, broadened=broadened)
                if key:
                    seen.add(key)
        eligible = eligible_candidates(approved, scene, seconds, ledger, query, broadened, anchors,
                                       seen=seen, used=used, recent=recent)
        for candidate in approved:
            if not long_enough(candidate, seconds):
                proof, _ = metadata_decision(scene, candidate)
                record(candidate, query, proof, "shorter_than_scene", broadened=broadened)
                seen.add(_stock_video_memory_key(candidate))
        searches.append({"query": query, "broadened": broadened, "returned": len(candidates),
                         "coverage": errors.coverage,
                         "eligible": len(eligible), "too_short": sum(not long_enough(c, seconds) for c in candidates),
                         "providers": sorted({str(c.get("provider", "unknown")) for c in eligible})})
        (review_folder / "searches.json").write_text(json.dumps(searches, indent=2))
        for candidate in interleave_sources(eligible):
            key = _stock_video_memory_key(candidate)
            if key in seen:
                continue
            provider = candidate["provider"]
            if provider in limited_providers or PROVIDER_COOLDOWN.get(provider, 0) > time.monotonic():
                limited_providers.add(provider)
                skipped_for_limit += 1
                continue
            if downloaded >= limit + (3 if broadened else 0) or not ledger.begin(candidate, query, broadened):
                continue
            seen.add(key)
            proof, _ = metadata_decision(scene, candidate)
            trial = review_folder / f"candidate_{len(attempts) + 1}"
            trial.mkdir(exist_ok=True)
            video = trial / "clip.mp4"
            try:
                _download_stock_video(candidate["video_url"], video)
            except (requests.Timeout, requests.ConnectionError) as exc:
                ledger.uncharge_pending(candidate)
                raise ReviewUnavailable("Footage source temporarily unavailable") from exc
            except requests.HTTPError as exc:
                if exc.response is not None and (exc.response.status_code == 429 or exc.response.status_code >= 500):
                    ledger.uncharge_pending(candidate)
                    limited_providers.add(provider)
                    _cooldown_provider(provider, exc.response)
                    record(candidate, query, proof, "provider_rate_limited", broadened=broadened)
                    continue
                ledger.finish(candidate, "source_rejected", failure_type=type(exc).__name__)
                record(candidate, query, proof, type(exc).__name__, broadened=broadened)
                continue
            except RuntimeError as exc:
                if not str(exc).startswith(("stock video too large:", "stock video exceeded max bytes:")):
                    raise
                ledger.uncharge_pending(candidate)
                record(candidate, query, proof, "oversize", broadened=broadened)
                continue
            except (ValueError, OSError, requests.RequestException) as exc:
                ledger.finish(candidate, "source_rejected", failure_type=type(exc).__name__)
                record(candidate, query, proof, type(exc).__name__, broadened=broadened)
                continue
            downloaded += 1
            try:
                if ledger.rejected(candidate, file_digest(video)):
                    raise VisualPlanRejected("Candidate bytes match a rejected finished scene")
                report = inspect_media(video, proof, trial)
            except (VisualPlanRejected, ValueError, OSError, subprocess.SubprocessError) as exc:
                ledger.finish(candidate, "source_rejected", failure_type=type(exc).__name__)
                record(candidate, query, proof, "unusable_moving_media", broadened=broadened)
                continue
            ledger.finish(candidate, "source_approved", media_sha256=report["media_sha256"])
            record(candidate, query, proof, "pass", broadened=broadened)
            mapping = {"url": "source_url", **{key: key for key in
                       ("provider", "remote_id", "video_url", "title", "description", "author", "author_url",
                        "license", "license_url", "context", "capture_date")}}
            meta = {"stock_" + target: str(candidate.get(field) or "") for target, field in mapping.items()}
            return save(video, meta, query, report)

    ledger.exhausted("footage_metadata_no_match")
    log_failure(index, searches, attempts, search_errors=search_errors, skipped_for_limit=skipped_for_limit,
                limited_providers=limited_providers, cooling_providers=[provider for provider, until
                    in PROVIDER_COOLDOWN.items() if until > time.monotonic()])
    if limited_providers:
        raise ReviewUnavailable("Footage source rate limited: " + ", ".join(sorted(limited_providers)))
    if strict_white:
        # At least one eligible provider must finish the first approved (primary)
        # query. A secondary query or a partial response is not proof of no match.
        primary = searches[0]["coverage"]
        if not any(row["status"] in {"completed", "empty"} for row in primary):
            raise ReviewUnavailable("Footage search incomplete for the primary subject query")
        raise FootageMetadataNoMatch(index)
    if search_errors and not any(row["returned"] for row in searches):
        raise ReviewUnavailable("Footage search temporarily unavailable: " + ", ".join(sorted(set(search_errors))))
    raise FootageMetadataNoMatch(index)


def review_final_cut(video, scenes, folder, sources, *, first_clear_frame=0.0):
    """Bind cleared sources to the encoded cut and check local motion."""
    from tools.reel_runtime import OPENING_SECONDS
    from tools.white_footage import require_evidence

    if len(sources) != len(scenes):
        raise MissingVideoProvenance("Missing cleared source for finished scene")
    reports = []
    media_hash = file_digest(video)
    for index, (scene, source) in enumerate(zip(scenes, sources)):
        require_evidence(scene, source, index)
        start = scene["start"] + OPENING_SECONDS + .1
        if index == 0:
            start = max(start, first_clear_frame)
        end = scene["end"] + OPENING_SECONDS - .15
        if end <= start:
            raise VisualPlanRejected("Narrated scene has no visible moving footage")
        times = [round(start + (end - start) * fraction, 3) for fraction in (.1, .5, .9)]
        try:
            _, frames = sample_sheet(video, times, folder / "final_review" / f"finished_{index}.jpg")
        except (VisualPlanRejected, OSError, subprocess.SubprocessError) as exc:
            evidence = [str(path.relative_to(folder)) for path in
                        (folder / "final_review").glob(f"finished_{index}*") if path.is_file()]
            raise FinalSceneRejected(index, source, digest(scene), media_hash, str(exc), evidence) from exc
        reports.append({"stage": "finished", "scene": index, "media_sha256": media_hash,
                        "scene_sha256": digest(scene), "policy_sha256": policy_digest(), "frames": frames,
                        "source_metadata_sha256": digest(source)})
    return reports


def require_automated_review(original, script, quality):
    from tools.tech_video_editor import require_prepared_episode
    from tools.reel_runtime import OPENING_SECONDS
    from tools.tech_history_branding import opening_frame_time, narration_offset
    from tools.white_story import FORMAT, historical
    if not quality.get("source_end_card"):
        raise ValueError("Missing source end card")
    white = script.get("presentation") == FORMAT and historical(script)
    if white:
        opening_seconds, offset = .1, 0.0
    else:
        opening_seconds = opening_frame_time(quality["source_end_card"].get("opening_cover")) + .1
        offset = narration_offset(quality["source_end_card"]["opening_cover"])
    # Runtime fields are outside the immutable editorial episode.
    if script.get("brand_v4"):
        from tools.reel_opening import DURATION
        opening_seconds = DURATION
    runtime = {"version", "date", "narration", "scene_timing", "headline_claim", "visual_credits",
               "delivery_queue_id", "speech_start_seconds", "brand_v4"}
    if white:
        runtime.update({"presentation", "white_spoken", "white_story_meme"})
    episode = {key: value for key, value in script.items() if key not in runtime}
    review = quality.get("automated_review")
    if not isinstance(review, dict) or review.get("passed") is not True:
        raise ValueError("Missing automated editorial and visual review")
    require_prepared_episode(original, episode, review.get("editorial", {}))
    records = review.get("final_scenes")
    if not isinstance(records, list) or len(records) != 3:
        raise ValueError("Missing final scene frame reviews")
    timing = script.get("scene_timing", [])
    if not isinstance(timing, list) or len(timing) != 3:
        raise ValueError("Missing narrated scene timing")
    previous = 0.0
    for item in timing:
        if (not isinstance(item, dict) or set(item) != {"start", "end"}
                or any(type(item.get(k)) not in (float, int) or not math.isfinite(item[k])
                       for k in ("start", "end"))
                or abs(item["start"] - previous) > .05
                or not 0 <= item["start"] < item["end"]):
            raise ValueError("Invalid narrated scene timing")
        previous = item["end"]
    duration = (quality.get("source_end_card") or {}).get("narration_duration")
    if (type(duration) not in (int, float) or not math.isfinite(duration)
            or abs(previous - duration) > .05):
        raise ValueError("Scene timing does not cover the complete end card narration")
    visuals = quality["source_end_card"].get("scene_visuals")
    if not isinstance(visuals, list) or len(visuals) != len(records) or any(not isinstance(item, dict) for item in visuals):
        raise MissingVideoProvenance("Tech Files requires reviewed video for every narrated scene")
    for i, record in enumerate(records):
        scene = {**episode["scenes"][i], **timing[i]}
        if (record.get("media_sha256") != quality.get("sha256")
                or record.get("scene_sha256") != digest(scene)
                or record.get("policy_sha256") != policy_digest()):
            raise ValueError("Stale final scene review digest")
        frames = record.get("frames", [])
        if (len(frames) != 3 or any(not scene["start"] + offset <= f.get("at_seconds", -1) < scene["end"] + offset for f in frames)
                or (i == 0 and any(f["at_seconds"] < opening_seconds for f in frames))):
            raise ValueError("Final review must inspect footage inside each scene")
        source = visuals[i]
        if "source_metadata_sha256" in record:
            from tools.white_footage import require_evidence
            if (record.get("source_metadata_sha256") != digest(source) or record.get("stage") != "finished"
                    or record.get("scene") != i or any(not re.fullmatch(r"[a-f0-9]{64}", f.get("frame_sha256") or "")
                                                      for f in frames)):
                raise ValueError("Final footage metadata differs from the cleared source")
            require_evidence(scene, source, i)
            continue
        if "metadata_evidence" in source.get("visual_review", {}) or not record.get("model"):
            raise ValueError("Missing finished-cut evidence")
        require_frame_verdict(record["verdict"], [f["at_seconds"] for f in frames], i,
                              bar=source_review_bar(source, i))
        require_consistent_observations(scene, record["verdict"])
    return episode
