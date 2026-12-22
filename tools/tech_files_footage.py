"""Bind the approved Tech Files copy to all its clips before making speech."""
from copy import deepcopy
from dataclasses import dataclass
import json
import shutil
import subprocess

from tools.tech_video_editor import digest, policy_digest
from tools.white_footage import FootageMetadataNoMatch, WHITE_METADATA_METHOD


def editorial_binding(script):
    return digest([script[key] for key in ("date", "edition", "presentation", "title", "sources", "narration", "scenes")])


def estimated_scenes(script):
    """Reserve conservative clip spans; measured speech is still authoritative."""
    start = 0.0
    for scene in script["scenes"]:
        end = start + len(scene["narration"].split()) * .48 + .5
        yield {**scene, "start": start, "end": end}
        start = end


@dataclass
class FootagePlan:
    binding: str
    repair: dict | None
    clips: dict

    def require_script(self, script):
        from tools.tech_video_review import file_digest

        if self.binding != editorial_binding(script):
            raise ValueError("Tech Files copy changed after footage preflight")
        from tools.manual_reel_still import KIND

        for i, (kind, media, meta) in self.clips.items():
            identity = meta["photo"]["sha256"] if kind == KIND else meta["visual_review"]["media_sha256"]
            if not media.is_file() or file_digest(media) != identity:
                raise FootageMetadataNoMatch(i, reason="preflight_clip_changed")

    def bind(self, script, folder, used, *, record_usage=True):
        """Recheck exact bytes and relevance at measured timing without another search."""
        from tools.evening_render import cut_scene_plan, footage_cuts
        from tools.tech_video_query_plan import provenance
        from tools.tech_video_review import VisualPlanRejected, file_digest, sample_sheet
        from tools.white_footage import metadata_decision, require_evidence
        from tools.youtube_daily import _media_duration, _stock_video_memory_key, _record_stock_video_use, _stock_target_date

        from tools import manual_reel_still

        script.pop("white_shot_repair", None)
        if self.repair is not None:
            script["white_shot_repair"] = self.repair
        cuts = footage_cuts(script)
        if {i for i, _, _ in cuts} != self.clips.keys():
            raise ValueError("Tech Files footage preflight does not cover all narrated beats")
        final = {}
        for i, scene, covered in cuts:
            kind, media, original = self.clips[i]
            _, plan = cut_scene_plan(script, i, scene, covered, metadata_method=WHITE_METADATA_METHOD)
            if kind == manual_reel_still.KIND and script.get("manual_reel"):
                manual_reel_still.validate(plan, original, i, path=media)
                final[i] = kind, media, original
                continue
            proof, reason = metadata_decision(plan, original)
            key = _stock_video_memory_key(original)
            seconds = scene["end"] - scene["start"]
            try:
                sha = file_digest(media)
                if (kind != "video" or not key or key in used or reason != "pass" or seconds <= 0
                        or sha != original["visual_review"]["media_sha256"]
                        or _media_duration(media, shutil.which("ffprobe")) + .05 < seconds):
                    raise ValueError("Cleared media no longer fits the current footage contract")
                times = [round(seconds * fraction, 3) for fraction in (.12, .5, .88)]
                _, frames = sample_sheet(media, times, folder / "visual_review" / f"scene_{i}" / "bound" / "metadata.jpg")
                review = {"stage": "source", "scene": i, "scene_sha256": digest(plan), "policy_sha256": policy_digest(),
                          "media_sha256": sha, "frames": frames, "metadata_evidence": proof}
                meta = {**original, "visual_review": review, "query_provenance": provenance(
                    plan, i, original["stock_query"], review)}
                require_evidence(plan, meta, i)
            except (ValueError, OSError, VisualPlanRejected, subprocess.SubprocessError) as exc:
                raise FootageMetadataNoMatch(i, reason="preflight_clip_does_not_fit_measured_speech") from exc
            used.add(key)
            final[i] = kind, media, meta
        if record_usage:
            for _, _, meta in final.values():
                _record_stock_video_use(_stock_target_date(folder),
                                        {key: value for key, value in meta.items() if key != "visual_review"})
        return final


def preflight(script, folder, *, recent_assets=()):
    from tools.evening_render import cut_scene_plan, footage_cuts, select_white_footage
    from tools.white_footage import require_evidence
    from tools import manual_reel_still
    from tools.youtube_daily import _stock_video_memory_key

    timed = deepcopy(script)
    scenes = list(estimated_scenes(script))
    timed["scene_timing"] = [{"start": s["start"], "end": s["end"]} for s in scenes]
    used = {_stock_video_memory_key(asset) for asset in recent_assets}
    clips = select_white_footage(timed, scenes, folder, used, record_usage=False)
    cuts = footage_cuts(timed)
    if not clips or clips.keys() != {i for i, _, _ in cuts}:
        raise ValueError("Tech Files footage preflight does not cover all narrated beats")
    for i, scene, covered in cuts:
        _, plan = cut_scene_plan(timed, i, scene, covered, metadata_method=WHITE_METADATA_METHOD)
        if clips[i][0] == manual_reel_still.KIND:
            manual_reel_still.validate(plan, clips[i][2], i, path=clips[i][1])
        else:
            require_evidence(plan, clips[i][2], i)
    return FootagePlan(editorial_binding(script), timed.get("white_shot_repair"), clips)


def shorter_cut(script, failure, folder, *, writer, previous_reel):
    """Try one shorter edit with the exact hook and same reporting, not a new story."""
    from tools.evening_render import dump
    from tools.evening_script import EditorialRejected, complete_sentences

    source_key = digest([script["date"], sorted(source["url"] for source in script["sources"])])
    marker = folder / "visual_diagnostics" / f"tech-files-short-{script['date']}.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    words = len(script["narration"].split())
    hook = complete_sentences(script["scenes"][0]["narration"])[0]
    if words <= 45 or not 0 <= failure.scene < len(script["scenes"]):
        raise failure
    if marker.exists():
        state = json.loads(marker.read_text())
        if state["binding"] != editorial_binding(script) or not state["candidate"]:
            raise failure
        return state["candidate"]
    candidate = None
    try:
        parsed = writer(script["sources"], script["date"], folder / "writing" / f"white-short-{source_key}",
            previous_reel=previous_reel, word_target=min(65, max(45, words - 15)), correction=(
                "Make a shorter complete Tech Files cut about the SAME reported development. Keep this exact first "
                f"spoken sentence and its attribution: {json.dumps(hook)}. Omit nonessential details from the "
                f"unfilmable beat {failure.scene + 1}: {json.dumps(script['scenes'][failure.scene]['narration'])}. "
                "Keep any necessary context, uncertainty and response from the sources. Do not add claims or reuse "
                "irrelevant shots. Write around concrete physical subjects the reports support. Clear clips so far "
                f"(illustration only): {json.dumps(getattr(failure, 'cleared', {}))}. Keep each beat sourced and filmable."))
        if (parsed["sources"] == script["sources"] and parsed["edition"] == "tech_files"
                and len(parsed["narration"].split()) < words
                and complete_sentences(parsed["scenes"][0]["narration"])[0] == hook):
            candidate = {**parsed, "presentation": script["presentation"],
                         "delivery_queue_id": script["delivery_queue_id"]}
            if script.get("manual_reel"):
                candidate["manual_reel"] = script["manual_reel"]
    except EditorialRejected:
        pass  # Not a new story rejection; the caller shares the existing cap.
    dump(marker, {"binding": editorial_binding(script), "candidate": candidate})
    if candidate is None:
        raise failure
    return candidate
