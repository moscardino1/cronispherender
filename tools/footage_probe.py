"""Cache bounded stock searches before footage assembly."""
from pathlib import Path
import json
import os
import uuid

from tools.reel_visuals import representative, safe_footage_description, subject_queries
from tools.tech_video_query_plan import query_plan
from tools.tech_video_attempts import SceneAttempts

_RUN = uuid.uuid4().hex


class StockSearchErrors(list):
    def __init__(self, errors=(), coverage=()):
        super().__init__(errors)
        self.coverage = list(coverage)


def long_enough(candidate, seconds):
    try:
        advertised = float(candidate.get('duration') or 0)
        return advertised <= 0 or advertised + .05 >= seconds
    except (ValueError, TypeError):
        return True


def eligible_candidates(candidates, scene, seconds, ledger, query, broadened, anchors, *, seen=(), used=(), recent=(), rejected_urls=()):
    from tools.tech_video_review import known_subject_mismatch
    from tools.youtube_daily import _stock_video_memory_key
    unavailable = set(seen) | set(used) | set(recent)
    eligible = [candidate for candidate in candidates
        if _stock_video_memory_key(candidate) not in unavailable and _stock_video_memory_key(candidate)
        and candidate.get('source_url') not in rejected_urls and not known_subject_mismatch(scene, candidate)
        and not ledger.rejected(candidate) and ledger.can_try(candidate, query, broadened)
        and long_enough(candidate, seconds)
        and all(candidate.get(k) for k in ('license_url', 'license', 'author', 'source_url', 'video_url'))
        and safe_footage_description(str(candidate.get('title', '')) + ' ' + str(candidate.get('description', '')))]
    eligible.sort(key=lambda c: not representative(str(c.get('title', '')) + ' ' + str(c.get('description', '')), anchors))
    return eligible


def _path(folder):
    return Path(folder) / 'footage_probe.json'


def cached_search(folder, index, query):
    try:
        data = json.loads(_path(folder).read_text())
        if data.get('run') == _RUN:
            result = data.get('searches', {}).get(str(index), {}).get(query)
            if isinstance(result, dict) and all(isinstance(result.get(key), list) for key in ("candidates", "errors")):
                return result["candidates"], StockSearchErrors(result["errors"], result.get("coverage", []))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def configured():
    providers = {s.strip().lower() for s in os.getenv('VIDEO_PROVIDERS', 'commons,pexels,pixabay').split(',') if s.strip()}
    return ('commons' in providers or 'pexels' in providers and bool(os.getenv('PEXELS_API_KEY'))
            or 'pixabay' in providers and bool(os.getenv('PIXABAY_API_KEY')))


def probe_scene(story, scene, index, seconds, folder, *, used=(), recent=()):
    from tools.youtube_daily import _search_stock_video_candidates, _stock_video_memory_key
    from tools.white_footage import METADATA_METHOD, WHITE_METADATA_METHOD, concrete_subject_plan, metadata_decision
    plans = [] if scene.get("metadata_method") == WHITE_METADATA_METHOD and not story.visual_queries else subject_queries(story)
    if [(q, tuple(a)) for q, a in scene.get('visual_queries', [])] != plans:
        from tools.tech_video_review import VisualPlanRejected
        raise VisualPlanRejected('Scene and search plans do not match')
    ledger = SceneAttempts(folder, scene, index, seconds, metadata=True)
    results, keys, unknown = {}, set(), False
    for query, anchors, broadened in query_plan(concrete_subject_plan(
            scene, method=scene.get("metadata_method", METADATA_METHOD))):
        errors = StockSearchErrors()
        try:
            candidates = _search_stock_video_candidates(query, limit=12, errors=errors)
        except (OSError, RuntimeError, ValueError) as exc:
            candidates = []
            errors.append(type(exc).__name__)
        unknown = unknown or bool(errors)
        results[query] = {"candidates": candidates, "errors": errors, "coverage": errors.coverage}
        eligible = eligible_candidates(candidates, scene, seconds, ledger, query, broadened, anchors, used=used, recent=recent)
        keys.update(_stock_video_memory_key(candidate) for candidate in eligible
                    if metadata_decision(scene, candidate)[1] == "pass")
    return {'count': len(keys), 'unknown': unknown, 'searches': results}


def probe_all(stories, scenes, folder, *, used=(), queued=False, skip_scenes=()):
    global _RUN
    _RUN = uuid.uuid4().hex
    from tools.white_footage import FootageMetadataNoMatch, require_concrete_subject_plan
    for index, scene in enumerate(scenes):
        try:
            require_concrete_subject_plan(scene, index)
        except FootageMetadataNoMatch:
            continue  # White render may cover this beat with an adjacent approved shot.
    if queued or not configured():
        return []
    from tools.youtube_daily import _recent_stock_video_keys, _stock_target_date
    stock = Path(folder) / 'stock'
    recent = _recent_stock_video_keys(_stock_target_date(stock))
    output = {'run': _RUN, 'scenes': [], 'searches': {}}
    for index, (story, scene) in enumerate(zip(stories, scenes)):
        clip = stock / f'clip_{index:02d}.mp4'
        if index in skip_scenes or 'locked_archive_scene' in scene or (clip.with_suffix('.json').exists() and clip.with_suffix('.review.json').exists()):
            result = {'count': None, 'unknown': True, 'searches': {}}
        else:
            result = probe_scene(story, scene, index, scene['end'] - scene['start'], folder, used=used, recent=recent)
        output['scenes'].append({'scene': index, 'count': result['count'], 'unknown': result['unknown']})
        output['searches'][str(index)] = result['searches']
    _path(folder).write_text(json.dumps(output, indent=2))
    return output['scenes']
