"""Canonical scene searches and provenance for reviewed stock footage."""
from tools.tech_video_editor import digest


def query_plan(plans):
    planned = [(str(query), tuple(anchors)) for query, anchors in plans]
    common = set.intersection(*(set(a.strip().casefold() for a in anchors) for _, anchors in planned)) if planned else set()
    if any(len(value.split()) > 1 or len(value) > 3 for value in common):
        filtered = {value for value in common if not ((len(value.split()) == 1 and len(value) <= 3)
                                                      or value in {'pro', 'max', 'plus', 'new', 'one'})}
        common = filtered or common
    anchor = min(common, key=lambda value: (-len(value.split()), -len(value), value)) if common else ''
    existing = {query.casefold() for query, _ in planned}
    phrase = planned[0][0] if anchor and len(anchor.split()) == 1 and len(planned[0][0].split()) >= 2 else anchor
    review_anchors = planned[0][1] if phrase != anchor else (anchor,)
    extra = [(f'{phrase} {suffix}', review_anchors, True) for suffix in ('close up', 'in use', 'real world')
             if phrase and f'{phrase} {suffix}'.casefold() not in existing
             and (phrase == anchor or len(f'{phrase} {suffix}'.split()) <= 12)]
    return [(query, anchors, False) for query, anchors in planned] + extra[:3]


def provenance(scene, index, query, review):
    from tools.white_footage import METADATA_METHOD, PREVIOUS_METADATA_METHOD, concrete_subject_plan

    plans = scene["visual_queries"]
    evidence = review.get("metadata_evidence")
    if isinstance(evidence, dict) and evidence.get("method") in {METADATA_METHOD, PREVIOUS_METADATA_METHOD}:
        plans = concrete_subject_plan(scene, method=evidence["method"])
    match = next(((anchors, broadened) for q, anchors, broadened in query_plan(plans) if q == query), None)
    if not match:
        raise ValueError('Search is outside the approved scene query plan')
    anchors, broadened = match
    core = {k: v for k, v in scene.items() if k not in {'start', 'end'}}
    timing = {k: scene[k] for k in ('start', 'end') if k in scene}
    if review.get('scene_sha256') != digest(scene) or review.get('scene') != index:
        raise ValueError('Frame review does not match the searched scene')
    return {'version': 1, 'scene': index, 'scene_sha256': digest(core), 'timing': timing,
            'query': query, 'anchors': list(anchors), 'broadened': broadened,
            'review_scene_sha256': review['scene_sha256'], 'review_media_sha256': review.get('media_sha256')}


def validate_provenance(record, scene, index):
    proof = record.get('query_provenance')
    review = record.get('visual_review')
    if not isinstance(proof, dict) or not isinstance(review, dict) or proof.get('version') != 1:
        return False
    timing = proof.get('timing')
    if not isinstance(timing, dict) or set(timing) not in (set(), {'start', 'end'}):
        return False
    timed_scene = {**scene, **timing}
    try:
        expected = provenance(timed_scene, index, record.get('stock_query'), review)
        if proof != expected or not review.get('media_sha256'):
            return False
        if "metadata_evidence" in review:
            from tools.white_footage import require_evidence
            require_evidence(timed_scene, record, index)
            return True
        from tools.tech_video_review import require_frame_verdict, source_review_bar
        from tools.tech_video_editor import policy_digest
        frames = review['frames']
        if (review.get('stage') != 'source' or review.get('policy_sha256') != policy_digest()
                or not isinstance(frames, list) or len(frames) != 3
                or any(not isinstance(frame.get('frame_sha256'), str) or len(frame['frame_sha256']) != 64 for frame in frames)):
            return False
        require_frame_verdict(review['verdict'], [f['at_seconds'] for f in frames], index, stage='source',
                              bar=source_review_bar(record, index))
        return True
    except (KeyError, TypeError, ValueError, RuntimeError):
        return False
