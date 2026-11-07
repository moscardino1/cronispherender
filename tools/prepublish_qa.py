"""Fail-closed checks shared by Graph, browser publishing and artifact uploads."""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from tools import brand
from tools.post_contract import require_caption, require_headline


class QARejected(ValueError):
    pass


def require_moving_scenes(video, timings, folder, *, opening_seconds=None, narration_starts_at=0.0):
    """Check the encoded body itself, including when metadata claims video."""
    from tools.tech_video_review import sample_sheet
    if opening_seconds is None:
        from tools.reel_runtime import OPENING_SECONDS
        opening_seconds = OPENING_SECONDS
    results, previous = [], 0.0
    for index, timing in enumerate(timings):
        if abs(timing["start"] - previous) > .05 or timing["end"] <= timing["start"]:
            raise ValueError("Encoded-scene timing has a gap, overlap or invalid duration")
        previous = timing["end"]
        start = max(timing["start"] + narration_starts_at + .1, opening_seconds + .1 if index == 0 else 0)
        end = timing["end"] + narration_starts_at - .15
        if end <= start:
            raise ValueError("Scene has no visible moving footage after its opening card")
        times = [start + (end - start) * fraction for fraction in (.1, .5, .9)]
        _, frames = sample_sheet(video, times, Path(folder) / "prepublish_motion" / f"scene_{index}.jpg")
        results.append({"scene": index, "passed": True, "frames": frames})
    return results


def reject(folder, reason):
    report = {"passed": False, "reason": str(reason), "stage": "pre_publish"}
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "prepublish_qa.json").write_text(json.dumps(report, indent=2))
    logging.error("PREPUBLISH_QA_REJECTED %s", reason)
    print("::error title=Pre-publish QA rejected::" + str(reason).replace("\n", " ")[:600], flush=True)
    raise QARejected(str(reason))


def check_reel(folder, *, quality=None, script=None, video_path=None, caption=None, cover_path=None):
    folder = Path(folder)
    try:
        quality = quality or json.loads((folder / "video_quality.json").read_text())
        script = script or json.loads((folder / "script.json").read_text())
        contract = quality["brand"]
        if not brand.supported_tokens(contract.get("caption_tokens")):
            raise ValueError("Reel captions do not use current shared-brand tokens")
        brand.validate_card(folder / "reel_cover.jpg", contract["cover"])
        brand.validate_card(folder / "source_end_card.png", contract["end"])
        brand.require_matching_photo_layout(contract["cover"], contract["end"])
        claim = require_headline(script.get("headline_claim"))
        title = " ".join(t["text"] for t in contract["cover"]["text"] if t.get("highlight"))
        if title != claim["text"]:
            raise ValueError("Displayed headline differs from its source-bound claim")
        publishers = [source["newsroom"] for source in script.get("sources", [])] or [ref["publisher"] for ref in claim["evidence"]]
        require_caption((folder / "caption.txt").read_text(), publishers=publishers)
        visuals = quality.get("scene_visuals") or quality["source_end_card"]["scene_visuals"]
        if not visuals or len(visuals) != len(script["scenes"]):
            raise ValueError("Scene/footage count mismatch")
        for i, meta in enumerate(visuals):
            review = meta.get("visual_review", {})
            verdict = review.get("verdict", {})
            if (meta.get("kind", "video") != "video" or meta.get("scene", i) != i
                    or verdict.get("subject_visible") is not True or verdict.get("synthetic_or_still") is not False
                    or verdict.get("contradiction") is not False or verdict.get("score", 0) < 4
                    or not review.get("media_sha256") or not review.get("frame_models")
                    or not all(meta.get(k) for k in ("stock_url", "stock_author", "stock_license_url"))):
                raise ValueError(f"Scene {i} lacks licensed, relevant, reviewed moving video")
            from tools.tech_video_review import require_frame_verdict, known_subject_mismatch
            require_frame_verdict(verdict, [f["at_seconds"] for f in review["frames"]], i, stage="source")
            subject = script["scenes"][i].get("visual_contract")
            if not subject:
                from tools.evening_render import query_plan
                scene = script["scenes"][i]
                subject = {"must_show": "; ".join(q for q, _ in query_plan(
                    scene["visual_query"], scene["narration"], context=script["narration"]))}
            if known_subject_mismatch({"visual_contract": subject}, meta):
                raise ValueError("Footage metadata contradicts the required subject")
        # The cover is extracted from the reviewed opening clip: bind its actual
        # pixels and provenance to that frame, not just a model-supplied title.
        evidence = contract["cover_relevance"]
        if (evidence.get("photo_sha256") != contract["cover"]["photo"]["sha256"]
                or evidence.get("media_sha256") != visuals[0]["visual_review"]["media_sha256"]
                or {"frame_sha256": evidence.get("frame_sha256"), "at_seconds": evidence.get("at_seconds")} not in visuals[0]["visual_review"]["frames"]
                or evidence.get("reviewed") is not True):
            raise ValueError("Cover image is missing or lacks topic relevance evidence")
        video = folder / ("tech-history.mp4" if (folder / "tech-history.mp4").exists() else "evening-briefing.mp4")
        if video_path is not None and brand.sha(video_path) != brand.sha(video):
            raise ValueError("Outgoing video differs from the QA-checked render")
        if caption is not None and caption != (folder / "caption.txt").read_text():
            raise ValueError("Outgoing caption differs from the QA-checked caption")
        if cover_path is not None and brand.sha(cover_path) != contract["cover"]["sha256"]:
            raise ValueError("Outgoing cover differs from the QA-checked cover")
        timings = script.get("scene_timing", [])
        if len(timings) != len(visuals):
            raise ValueError("Missing encoded-scene timing for the moving-footage check")
        if abs(timings[-1]["end"] - quality["source_end_card"]["narration_duration"]) > .05:
            raise ValueError("Encoded-scene timing does not cover the complete narration")
        from tools.tech_history_branding import opening_frame_time, narration_offset
        opening_seconds = opening_frame_time(quality["source_end_card"].get("opening_cover", {})) + .1
        motion = require_moving_scenes(video, timings, folder, opening_seconds=opening_seconds,
            narration_starts_at=narration_offset(quality["source_end_card"]["opening_cover"]))
        from tools.reel_credits import require_final_frame, require_card_frame, verify_card_frame
        import shutil
        end = quality["source_end_card"]
        require_final_frame(video, end, shutil.which("ffmpeg"))
        require_card_frame(video, end["opening_frame"], shutil.which("ffmpeg"), at_seconds=opening_frame_time(end.get("opening_cover", {})),
                           expected=folder / "reel_cover.jpg")
        first = verify_card_frame(video, folder / "reel_cover.jpg", shutil.which("ffmpeg"),
                                  at_seconds=0.0, filename="first_rendered_frame.png")
        if contract["end"].get("kind") != "series_end" or contract["end"].get("lane") not in brand.LANES:
            raise ValueError("The last frame must be the lane's series card")
        result = {"passed": True, "brand": brand.VERSION, "kind": "reel", "video_sha256": brand.sha(video), "first_frame": first, "moving_scenes": motion}
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        reject(folder, exc)
    (folder / "prepublish_qa.json").write_text(json.dumps(result, indent=2))
    return result


def check_carousel(folder, paths, caption):
    folder = Path(folder)
    try:
        if not paths:
            raise ValueError("Cover image missing")
        record = json.loads((folder / "content.json").read_text())
        if caption != record.get("caption"):
            raise ValueError("Outgoing carousel caption differs from its stored post record")
        claim = require_headline(record.get("headline_claim"))
        require_caption(caption, publishers=[ref["publisher"] for ref in claim["evidence"]])
        for i, path in enumerate(paths):
            manifest = brand.manifest(path)
            brand.validate_card(path, manifest)
            if i == 0:
                title = " ".join(t["text"] for t in manifest["text"] if t.get("highlight"))
                if claim["text"] != title:
                    raise ValueError("Carousel headline differs from its stored evidence")
                relevance = record["cover_relevance"]
                if (relevance.get("reviewed") is not True or not relevance.get("model")
                        or relevance.get("headline") != claim["text"]
                        or relevance.get("photo_sha256") != manifest["photo"]["sha256"]):
                    raise ValueError("Carousel cover is missing or off-topic")
        result = {"passed": True, "brand": brand.VERSION, "kind": "carousel", "slides": len(paths)}
    except (ValueError, KeyError, TypeError, OSError) as exc:
        reject(folder, exc)
    (folder / "prepublish_qa.json").write_text(json.dumps(result, indent=2))
    return result
