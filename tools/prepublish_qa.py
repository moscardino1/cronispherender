"""Fail-closed checks shared by Graph, browser publishing and artifact uploads."""
from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

from tools import brand
from tools.post_contract import omits_caption_why, require_caption, require_headline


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


def check_reel(folder, *, quality=None, script=None, video_path=None, caption=None, cover_path=None, local_cards=False):
    folder = Path(folder)
    try:
        quality = quality or json.loads((folder / "video_quality.json").read_text())
        script = script or json.loads((folder / "script.json").read_text())
        if local_cards:
            if any(value is not None for value in (video_path, caption, cover_path)):
                raise ValueError("Card preview QA cannot authorize outgoing media")
            return check_news_card_preview(folder, script, quality)
        if script.get("card_preview_only") or quality.get("card_preview_only"):
            raise ValueError("Card experiments are local previews")
        contract = quality["brand"]
        from tools import white_story
        white = script.get("presentation") == white_story.FORMAT
        claim = require_headline(script.get("headline_claim"))
        if white:
            from tools.publishing_window import slot_for
            edition = script.get("edition")
            if (not (white_story.historical(script) or white_story.eligible(slot_for(edition, script.get("slot", "news")), edition))
                    or script.get("brand_v4") or quality.get("body_layout") != white_story.FORMAT
                    or brand.sha(folder / "reel_cover.jpg") != contract["cover"]["sha256"]):
                raise ValueError("Invalid White Story presentation or cover")
        else:
            if not brand.supported_tokens(contract.get("caption_tokens")):
                raise ValueError("Reel captions do not use current shared-brand tokens")
            brand.validate_card(folder / "reel_cover.jpg", contract["cover"])
            brand.validate_card(folder / "source_end_card.png", contract["end"])
            brand.require_matching_photo_layout(contract["cover"], contract["end"])
            title = " ".join(t["text"] for t in contract["cover"]["text"] if t.get("highlight"))
            if title != claim["text"]:
                raise ValueError("Displayed headline differs from its source-bound claim")
        publishers = ([source["newsroom"] for source in script.get("sources", [])]
                      or ([script["source"]["name"]] if script.get("source", {}).get("name") else
                          [ref["publisher"] for ref in claim["evidence"]]))
        caption_text = (folder / "caption.txt").read_text()
        layout = script.get("brand_v4")
        if layout:
            from tools import brand_current
            if any(contract[key]["tokens"]["version"] != brand.CURRENT_THING for key in ("cover", "end")) or (
                    contract["caption_tokens"]["version"] != brand.CURRENT_THING):
                raise ValueError("Current Thing artifacts require matching v4 brand tokens")
            if layout["story"]["headline"] != claim["text"] or layout["story"]["sources"] != list(dict.fromkeys(publishers)):
                raise ValueError("Collage headline or source chips differ from the stored editorial record")
            if (brand_current.digest(layout) != contract["cover"].get("plan_sha256")
                    or brand_current.digest(layout) != quality["source_end_card"]["opening_title"].get("plan_sha256")):
                raise ValueError("Current Thing cover or opening differs from the stored collage plan")
            if script.get("sources"):
                from tools.evening_render import build_caption
                expected_caption = build_caption(script)
            else:
                from tools.tech_history import build_caption
                expected_caption = build_caption(script, script["date"], credits=script.get("visual_credits", []), layout=layout)
            if caption_text != expected_caption:
                raise ValueError("Caption does not match the reviewed Current Thing script")
        elif contract["cover"].get("tokens", {}).get("version") == brand.CURRENT_THING:
            raise ValueError("Current Thing cover is missing its collage plan")
        elif white and white_story.historical(script):
            from tools.tech_history import build_caption
            if caption_text != build_caption(script, script["date"], credits=script.get("visual_credits", [])):
                raise ValueError("Caption does not match the reviewed historical episode")
        elif omits_caption_why(script, script.get("edition")):
            from tools.evening_render import build_caption
            if caption_text != build_caption(script):
                raise ValueError("Caption does not match reviewed script")
        else:
            require_caption(caption_text, publishers=publishers)
        if script.get("fresh_hot_engine") == "v3":
            from tools.fresh_hot_v3 import GRAPHIC_KIND, validate_export
            from tools.manual_reel_still import KIND as STILL_KIND

            artifact = validate_export(folder, script=script, quality=quality)
            visuals = quality["scene_visuals"]
            source_ids = {str(row["id"]) for row in script["sources"]}
            for visual in visuals:
                kind, ids = visual.get("kind"), visual.get("source_ids")
                if kind == GRAPHIC_KIND and (not ids or not set(ids) <= source_ids):
                    raise ValueError("Fresh Hot v3 graphic lacks reviewed source attribution")
                if kind not in {GRAPHIC_KIND, STILL_KIND}:
                    raise ValueError("Fresh Hot v3 scene lacks reviewed graphic or licensed still")
            if video_path is not None and brand.sha(video_path) != quality["sha256"]:
                raise ValueError("Outgoing video differs from the QA-checked render")
            if caption is not None and caption != artifact["caption"]:
                raise ValueError("Outgoing caption differs from the QA-checked caption")
            if cover_path is not None and brand.sha(cover_path) != quality["cover_sha256"]:
                raise ValueError("Outgoing cover differs from the QA-checked cover")
            motion = json.loads((folder / "prepublish_qa.json").read_text())["moving_scenes"]
            result = {"passed": True, "brand": white_story.FORMAT, "kind": "reel",
                      "video_sha256": quality["sha256"], "moving_scenes": motion,
                      "trace_attribution": [row["trace_attribution"] for row in visuals]}
            (folder / "prepublish_qa.json").write_text(json.dumps(result, indent=2))
            return result
        visuals = quality.get("scene_visuals") or quality["source_end_card"]["scene_visuals"]
        if layout:
            brand_current.validate_layout(layout, visuals=visuals, photo_proof=contract["cover_relevance"])
        from tools import hot_editorial, hot_photo_opener, manual_reel_still
        independent_photo = script.get("one_button_hot") == white_story.HOT_MEME
        opening_photo = folder / hot_photo_opener.FILENAME
        kinds = [meta.get("kind", "video") for meta in visuals]
        from tools.source_explainer_card import KIND as EXPLAINER_CARD_KIND
        accepted = {"video", manual_reel_still.KIND}
        if independent_photo:
            accepted.add(EXPLAINER_CARD_KIND)
        elif not (white and script.get("manual_reel")):
            accepted = {"video"}
        if not set(kinds) <= accepted or (not independent_photo and kinds.count(manual_reel_still.KIND) > 1):
            raise ValueError("A narrated scene lacks reviewed moving footage or permitted still provenance")
        from tools.evening_render import cut_scene_plan, footage_cuts
        cuts = footage_cuts(script)
        if not visuals or len(visuals) != len(cuts):
            raise ValueError("Scene/footage count mismatch")
        hot_editorial.require_number_cards(script, visuals)
        if independent_photo:
            still_urls = [meta.get("stock_url") for meta in visuals if meta.get("kind") == manual_reel_still.KIND]
            if any(not url for url in still_urls) or len(still_urls) != len(set(still_urls)):
                raise ValueError("Hot Reel needs distinct sourced photos for still scenes")
        if script.get("white_shot_repair"):
            from tools.video_briefing import align_scenes
            aligned = align_scenes(script, quality["white_words"], quality["source_end_card"]["narration_duration"])
            if script["scene_timing"] != [{"start": s["start"], "end": s["end"]} for s in aligned]:
                raise ValueError("Merged shot timing differs from approved speech")
        metadata_reviews = []
        from tools.white_footage import WHITE_METADATA_METHOD
        for (i, cut, covered), meta in zip(cuts, visuals):
            if meta.get("kind") == EXPLAINER_CARD_KIND:
                if not independent_photo:
                    raise ValueError("Source explainer cards are limited to the Hot fallback")
                from tools.evening_render import cut_scene_plan
                from tools.source_explainer_card import validate as validate_explainer_card
                _, scene = cut_scene_plan(script, i, cut, covered, metadata_method=WHITE_METADATA_METHOD)
                validate_explainer_card(scene, script.get("sources", []), meta, i,
                                        path=folder / f"source_explainer_{i}.png")
                continue
            if meta.get("kind") == manual_reel_still.KIND:
                if independent_photo:
                    if i == 0 and covered is None and opening_photo.is_file() and not opening_photo.is_symlink():
                        subject = hot_photo_opener.plan(script)
                        if not subject:
                            raise ValueError("Hot opening photo is missing its bound source or scene")
                        manual_reel_still.validate(subject[1], meta, i, path=opening_photo)
                    else:
                        _, scene = cut_scene_plan(script, i, cut, covered, metadata_method=WHITE_METADATA_METHOD)
                        manual_reel_still.validate(scene, meta, i)
                else:
                    _, scene = cut_scene_plan(script, i, cut, covered, metadata_method=WHITE_METADATA_METHOD)
                    photo = folder / "cover_footage_frame.jpg" if i == 0 else None
                    manual_reel_still.validate(scene, meta, i, path=photo)
                continue
            review = meta.get("visual_review", {})
            if "metadata_evidence" in review:
                if meta.get("kind") != "video" or meta.get("scene") != i:
                    raise ValueError("Metadata footage evidence requires a bound video scene")
                from tools.white_footage import (INDUSTRY_METADATA_METHODS, METADATA_METHODS, WHITE_METADATA_METHOD,
                                                 metadata_decision, require_evidence)
                proof = review["metadata_evidence"]
                if not isinstance(proof, dict) or (proof.get("method") not in METADATA_METHODS and not white):
                    raise ValueError("Missing or unsupported footage metadata evidence")
                method = proof.get("method")
                if covered is not None and method != WHITE_METADATA_METHOD:
                    raise ValueError("Merged shot needs metadata evidence for both beats")
                scene = cut
                if script.get("sources"):
                    _, scene = cut_scene_plan(script, i, cut, covered,
                        include_industry=method in INDUSTRY_METADATA_METHODS,
                        metadata_method=method if method == WHITE_METADATA_METHOD else None)
                    if white and method != WHITE_METADATA_METHOD:
                        _, current_scene = cut_scene_plan(script, i, cut, covered, metadata_method=WHITE_METADATA_METHOD)
                        if metadata_decision(current_scene, meta)[1] != "pass":
                            raise ValueError("Saved White footage fails the current subject check")
                metadata_reviews.append(require_evidence(scene, meta, i))
                continue
            if script.get("white_shot_repair"):
                raise ValueError("White footage merge requires cleared metadata for every cut")
            verdict = review.get("verdict", {})
            from tools.tech_video_review import require_frame_verdict, known_subject_mismatch, require_consistent_observations, source_review_bar
            bar = source_review_bar(meta, i)
            if (meta.get("kind", "video") != "video" or meta.get("scene", i) != i
                    or verdict.get("subject_visible") is not True or verdict.get("synthetic_or_still") is not False
                    or verdict.get("contradiction") is not False or verdict.get("score", 0) < (bar if bar is not None else 4)
                    or not review.get("media_sha256") or not review.get("frame_models")
                    or not all(meta.get(k) for k in ("stock_url", "stock_author", "stock_license_url"))):
                raise ValueError(f"Scene {i} lacks licensed, relevant, reviewed moving video")
            require_frame_verdict(verdict, [f["at_seconds"] for f in review["frames"]], i, stage="source", bar=bar)
            scene = script["scenes"][i]
            subject = scene.get("visual_contract")
            plans = scene.get("visual_queries")
            if not subject:
                from tools.evening_render import query_plan
                plans = query_plan(scene["visual_query"], scene["narration"], context=script["narration"])
                subject = {"must_show": "; ".join(q for q, _ in plans)}
            require_consistent_observations({**scene, "visual_queries": plans or []}, verdict)
            if known_subject_mismatch({"visual_contract": subject}, meta):
                raise ValueError("Footage metadata contradicts the required subject")
        # Bind the actual cover bytes to the separate licensed Hot photo or
        # the reviewed opening visual for other lanes.
        evidence = contract["cover_relevance"]
        cover_photo = folder / "cover_footage_frame.jpg"
        if independent_photo and hot_editorial.v2(script) and kinds[0] == "video":
            if opening_photo.exists() or "hot_cover_photo" in script:
                raise ValueError("Fresh Hot cover must be taken from the approved opening footage")
            review = visuals[0]["visual_review"]
            if (cover_photo.is_symlink() or not cover_photo.is_file()
                    or evidence.get("photo_sha256") != brand.sha(cover_photo)
                    or evidence.get("photo_sha256") != contract["cover"]["photo"]["sha256"]
                    or evidence.get("reviewed") is not True or evidence.get("media_sha256") != review["media_sha256"]
                    or {k: evidence.get(k) for k in ("frame_sha256", "at_seconds")} not in review["frames"]):
                raise ValueError("Fresh Hot cover is not bound to a reviewed opening frame")
            hashes = [meta.get("visual_review", {}).get("media_sha256") for meta in visuals if meta.get("kind") == "video"]
            if not all(hashes) or len(hashes) != len(set(hashes)):
                raise ValueError("White Meme requires distinct reviewed moving footage")
        elif independent_photo:
            from tools.white_footage import WHITE_METADATA_METHOD

            fallback = kinds[0] == manual_reel_still.KIND
            if opening_photo.exists() != fallback or (fallback and script.get("white_shot_repair")):
                raise ValueError("Unexpected substitution in the Hot opening")
            if fallback:
                _, opener = hot_photo_opener.plan(script)
                if (visuals[0]["stock_url"] == script["hot_cover_photo"]["stock_url"]
                        or visuals[0]["photo"]["sha256"] == script["hot_cover_photo"]["photo"]["sha256"]):
                    raise ValueError("Hot cover must use a separate licensed photo")
            else:
                _, opener = cut_scene_plan(script, 0, cuts[0][1], cuts[0][2], metadata_method=WHITE_METADATA_METHOD)
            manual_reel_still.validate(opener, script["hot_cover_photo"], 0, path=cover_photo)
            hashes = [meta.get("visual_review", {}).get("media_sha256") for meta in visuals if meta.get("kind", "video") == "video"]
            if (not hashes or not all(hashes) or len(set(hashes)) != len(hashes)
                    or evidence.get("photo_sha256") != brand.sha(cover_photo)):
                raise ValueError("White Meme requires distinct moving footage and a separate genuine subject photo")
        else:
            review = visuals[0].get("visual_review")
            same_photo = evidence.get("photo_sha256") == contract["cover"]["photo"]["sha256"]
            bound_frame = (visuals[0].get("kind") == manual_reel_still.KIND if not review else
                           evidence.get("media_sha256") == review["media_sha256"] and
                           {"frame_sha256": evidence.get("frame_sha256"), "at_seconds": evidence.get("at_seconds")} in review["frames"])
            if not same_photo or not bound_frame or evidence.get("reviewed") is not True:
                raise ValueError("Cover image is missing or lacks topic relevance evidence")
        video = folder / ("tech-history.mp4" if (folder / "tech-history.mp4").exists() else "evening-briefing.mp4")
        if video_path is not None and brand.sha(video_path) != brand.sha(video):
            raise ValueError("Outgoing video differs from the QA-checked render")
        if caption is not None and caption != (folder / "caption.txt").read_text():
            raise ValueError("Outgoing caption differs from the QA-checked caption")
        if cover_path is not None and brand.sha(cover_path) != contract["cover"]["sha256"]:
            raise ValueError("Outgoing cover differs from the QA-checked cover")
        if len(script.get("scene_timing", [])) != len(script["scenes"]):
            raise ValueError("Missing encoded-scene timing for the moving-footage check")
        timings = [{"start": scene["start"], "end": scene["end"]} for _, scene, _ in cuts]
        if len(timings) != len(visuals):
            raise ValueError("Missing encoded-scene timing for the moving-footage check")
        if abs(timings[-1]["end"] - quality["source_end_card"]["narration_duration"]) > .05:
            raise ValueError("Encoded-scene timing does not cover the complete narration")
        end = quality["source_end_card"]
        from tools.reel_runtime import require_reel_runtime
        from tools.tech_video_review import sample_sheet
        import shutil
        if independent_photo and kinds[0] == manual_reel_still.KIND:
            hot_photo_opener.verify_pixels(opening_photo, video, shutil.which("ffmpeg"))
        motion = require_moving_scenes(video, timings, folder, opening_seconds=0, narration_starts_at=0)
        if white:
            caption_verification = white_story.validate_presentation(video, folder, script, quality, shutil.which("ffmpeg"))
        else:
            from tools.tech_history_branding import narration_offset, OPENING_VERSION
            opening = end.get("opening_cover", {})
            if opening.get("version") != OPENING_VERSION or narration_offset(opening) != 0:
                raise ValueError("Reel must start on moving footage with immediate narration")
            from tools.reel_credits import require_final_frame
            from tools.reel_opening import require_title
            from tools.reel_formats import series_for
            expected_series = (series_for(script) if script.get("sources") else script.get("series", "Tech Origins"))
            if end["series_card"].get("series") != expected_series:
                raise ValueError("Series ending must match the script lane")
            info = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
                                  check=True, capture_output=True, text=True)
            require_reel_runtime(float(info.stdout.strip()), end["narration_duration"], series=expected_series)
            require_final_frame(video, end, shutil.which("ffmpeg"))
            if end.get("opening_title", {}).get("text") != claim["text"]:
                raise ValueError("Opening title differs from the factual cover title")
            if layout:
                from tools.reel_opening import require_current_cover
                require_title(video, claim["text"], folder, shutil.which("ffmpeg"), motion=end["opening_title"])
                require_current_cover(video, folder / "reel_cover.jpg", shutil.which("ffmpeg"))
            else:
                require_title(video, claim["text"], folder, shutil.which("ffmpeg"))
        _, first = sample_sheet(video, [0.0, .25, .5], folder / "prepublish_motion" / "opening.jpg")
        if not 0 <= script.get("speech_start_seconds", 999) <= .5:
            raise ValueError("Narration must start within half a second")
        measured = subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-i", str(video), "-t", "0.5",
                                   "-vn", "-af", "volumedetect", "-f", "null", "-"],
                                  check=True, capture_output=True, text=True).stderr
        peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", measured)
        if not peak or peak.group(1) == "-inf" or float(peak.group(1)) < -45:
            raise ValueError("The first half-second of narration is silent")
        if not white and (contract["end"].get("kind") != "series_end"
                          or contract["end"].get("lane") not in brand.LANES):
            raise ValueError("The last frame must be the lane's series card")
        result = {"passed": True, "brand": white_story.FORMAT if white else brand.CURRENT_THING if layout else brand.VERSION, "kind": "reel", "video_sha256": brand.sha(video), "first_frame": first, "moving_scenes": motion}
        if white or metadata_reviews:
            result["footage_metadata_reviews"] = metadata_reviews
        if white:
            result["white_caption_verification"] = caption_verification
            result["white_story_meme"] = script["white_story_meme"]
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


def check_drawn_reel(folder, *, quality=None, script=None, video_path=None, caption=None, cover_path=None):
    """Fail closed on source-bound diagram reels, without weakening footage QA."""
    import hashlib
    import shutil
    import tempfile
    from PIL import Image, ImageChops, ImageStat
    from tools.tech_drawn_render import (validate, validate_words, align, write_ass, source_publishers,
                                         build_caption, opening_art, probe, video_duration_ok)
    from tools.reel_credits import decoded_frame, verify_card_frame
    from tools import brand, white_story
    folder=Path(folder)
    try:
        quality=quality or json.loads((folder/'video_quality.json').read_text())
        script=script or json.loads((folder/'script.json').read_text())
        if quality.get('edition')!='tech_drawn' or script.get('edition')!='tech_drawn':
            raise ValueError('Drawn QA accepts only the Tech, Drawn edition')
        episode=validate(script['episode']); narration=' '.join(s['narration'] for s in episode['scenes'])
        white=script.get('presentation')==white_story.FORMAT
        if (script.get('presentation') is not None and not white
                or quality.get('body_layout') != (white_story.FORMAT if white else None)):
            raise ValueError('Unrecognized Tech, Drawn presentation')
        if script['narration']!=narration or script['title']!=episode['title'] or script['question']!=episode['question']:
            raise ValueError('Script differs from the reviewed fixture')
        video=folder/'tech-drawn.mp4'; cover=folder/'reel_cover.jpg'; end=folder/'source_end_card.png'; series=folder/'series_end_card.png'
        if any(not p.is_file() or p.is_symlink() for p in (video,cover,end,series)):
            raise ValueError('Required drawn reel media missing')
        for path,key in [(video,'sha256'),(folder/'script.json','script_sha256'),
                         (folder/'caption.txt','caption_sha256'),(series,'series_card_sha256')]:
            if hashlib.sha256(path.read_bytes()).hexdigest()!=quality.get(key):
                raise ValueError(f'Drawn artifact digest mismatch: {path.name}')
        if video_path is not None and brand.sha(video_path)!=brand.sha(video): raise ValueError('Outgoing video differs from verified video')
        if cover_path is not None and brand.sha(cover_path)!=brand.sha(cover): raise ValueError('Outgoing cover differs from verified cover')
        if white:
            expected_sources=[{'url':url,'publisher':source_publishers([url])[0]} for url in episode['sources']]
            if (script.get('sources')!=expected_sources or script.get('scenes')!=episode['scenes']
                    or script.get('headline_claim')!={'text':episode['title']} or quality.get('white_words')!=script['words']
                    or quality.get('cover_sha256')!=brand.sha(cover)):
                raise ValueError('White diagram headline, source, speech or cover differs from the reviewed episode')
        else:
            contract=quality['brand']
            if not brand.supported_tokens(contract['caption_tokens']): raise ValueError('Invalid drawn caption brand tokens')
            brand.validate_card(cover,contract['cover']); brand.validate_card(end,contract['end'])
            if contract['cover'].get('layout')!='drawn_cover_v1' or contract['end'].get('layout')!='drawn_series_v1':
                raise ValueError('Drawn reel needs its own cover and ending layouts')
            if contract['end'].get('kind')!='series_end' or contract['end'].get('lane')!='TECH, DRAWN':
                raise ValueError('Missing Tech, Drawn series ending')
            if brand.sha(end)!=brand.sha(series): raise ValueError('Series and source cards do not match')
            title=' '.join(t['text'] for t in contract['cover']['text'] if t.get('highlight'))
            if title!=episode['title']: raise ValueError('Drawn cover title differs from reviewed episode')
        posted_caption=(folder/'caption.txt').read_text()
        if caption is not None and caption!=posted_caption: raise ValueError('Outgoing caption differs from verified caption')
        credits=script.get('visual_credits',[]) if white else []
        if posted_caption!=build_caption(episode,script['date'],credits=credits):
            raise ValueError('Caption differs from reviewed episode')
        require_caption(posted_caption,publishers=source_publishers(episode['sources']))
        report=quality['run_report']; words=script['words']; duration=report['audio_seconds']
        if report.get('authoring')!=episode['authoring'] or report.get('caption_word_coverage')!=len(words):
            raise ValueError('Missing or mismatched provenance and caption coverage')
        if (json.loads(script['fixture_json'])!=episode
                or hashlib.sha256(script['fixture_json'].encode()).hexdigest()!=report.get('fixture_sha256')
                or hashlib.sha256(narration.encode()).hexdigest()!=report.get('script_sha256')):
            raise ValueError('Fixture or narration provenance digest mismatch')
        spoken=[s['narration'] for s in episode['scenes']]
        validate_words(words,duration,spoken)
        if script['scene_timing']!=align(words,duration,spoken) or report.get('scenes')!=script['scene_timing']:
            raise ValueError('Scene boundaries do not match the reviewed narration')
        if not words or words[0]['start']>.5: raise ValueError('Narration starts too late')
        with tempfile.TemporaryDirectory(prefix='drawn-caption-') as tmp:
            generated=Path(tmp)/'expected.ass'; write_ass(generated,words)
            if generated.read_text()!=script['captions_ass']: raise ValueError('Caption coverage or timing mismatch')
        actual=probe(video); streams=actual['streams']; v=[s for s in streams if s['codec_type']=='video']; a=[s for s in streams if s['codec_type']=='audio']
        if (len(v)!=1 or len(a)!=1 or any(s['codec_type']=='subtitle' for s in streams)
                or (v[0]['width'],v[0]['height'])!=(1080,1920) or v[0]['codec_name']!='h264'
                or v[0]['pix_fmt']!='yuv420p' or v[0]['r_frame_rate']!=('30/1' if white else '24/1') or a[0]['codec_name']!='aac'
                or not video_duration_ok(float(actual['format']['duration']))):
            raise ValueError('Drawn reel codec, stream or duration check failed')
        if abs(float(actual['format']['duration'])-float(report['video_seconds']))>.1:
            raise ValueError('Encoded duration does not match its render report')
        measured=subprocess.run([shutil.which('ffmpeg'),'-hide_banner','-i',str(video),'-t','0.5','-vn',
                                 '-af','volumedetect','-f','null','-'],check=True,capture_output=True,text=True).stderr
        peak=re.search(r'max_volume:\s*(-?[\d.]+|-inf) dB',measured)
        if not peak or peak.group(1)=='-inf' or float(peak.group(1)) < -45: raise ValueError('Opening narration is silent')
        early=[decoded_frame(video,shutil.which('ffmpeg'),t) for t in (0,.25,.5)]
        if len({hashlib.sha256(frame.tobytes()).hexdigest() for frame in early})!=3:
            raise ValueError('Opening frames are static')
        if any(max(ImageStat.Stat(frame).extrema[c][1] for c in range(3))<15 for frame in early):
            raise ValueError('Opening frame is blank')
        for bound in script['scene_timing'][1:]:
            when=bound['start']; before=decoded_frame(video,shutil.which('ffmpeg'),max(0,when-.08)); after=decoded_frame(video,shutil.which('ffmpeg'),when+.08)
            if before.tobytes()==after.tobytes(): raise ValueError('Static frame across scene boundary')
        if white:
            from tools.reel_credits import require_end_card
            card=quality['source_end_card']
            require_end_card(video,card,allow_white=True)
            if card['narration_duration']!=duration or quality.get('narration_duration')!=duration or card['card_sha256']!=brand.sha(end):
                raise ValueError('White Tech, Drawn outro timing or digest differs')
            expected=white_story.cover_image(opening_art(episode,script['scene_timing'],words),script)
            with Image.open(cover) as actual_cover:
                if actual_cover.size!=expected.size or max(ImageStat.Stat(ImageChops.difference(actual_cover.convert('RGB'),expected)).mean)>5:
                    raise ValueError('White cover is not the reviewed opening diagram')
            subtitles=white_story.validate_presentation(video,folder,script,quality,shutil.which('ffmpeg'))
        else:
            verify_card_frame(video,end,shutil.which('ffmpeg'))
        result={'passed':True,'brand':white_story.FORMAT if white else brand.VERSION,'kind':'drawn_reel','video_sha256':brand.sha(video)}
        if white:
            result['white_caption_verification']=subtitles
            result['white_story_meme']=script['white_story_meme']
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as exc:
        reject(folder,exc)
    (folder/'prepublish_qa.json').write_text(json.dumps(result,indent=2))
    return result


def check_news_card_preview(folder, script, quality):
    """Verify white card previews without authorizing an outgoing artifact."""
    if not (script.get("pilot") and script.get("card_preview_only")
            and quality.get("card_preview_only") and script.get("edition") == "tech_files"):
        raise ValueError("Missing local card preview marker")
    return check_white_card_body(folder, script, quality)


def check_white_card_body(folder, script, quality, *, hot_claim=None):
    import shutil
    from io import BytesIO

    from PIL import Image, ImageChops, ImageStat
    from tools.news_card_plan import hot_opening_card, require_distinct_slots, validate_cards
    from tools.news_card_render import FPS, PARODY_LABEL, hot_parody_plates, hot_parody_start, verify_hot_opening_headline
    from tools.news_card_visuals import verify_visual
    from tools.reel_credits import decoded_frame, verify_card_frame

    from tools import white_motion, white_spoken, white_story_edit
    from tools.news_card_render import fact_plate
    reference = quality.get("visual_reference", False)
    white = script.get("white_spoken") is not None
    if script.get("white_motion") is not None and (not white or script["white_motion"] != white_motion.VERSION):
        raise ValueError("Unknown White motion layout")
    if hot_claim is not None and reference:
        raise ValueError("Hot cannot use a visual reference")
    cards = validate_cards(script, visual_reference=reference)
    opening = hot_opening_card(script, hot_claim) if hot_claim is not None else None
    for name, key in (("script.json", "script_sha256"), ("card_plan.json", "plan_sha256"),
                      ("card_assets.json", "assets_sha256"), ("caption.txt", "caption_sha256"),
                      ("evening-briefing.mp4", "sha256"), ("reel_cover.jpg", "cover_sha256")):
        if quality.get(key) != brand.sha(folder / name):
            raise ValueError(f"Card preview artifact hash mismatch: {name}")
    rendered = json.loads((folder / "card_plan.json").read_text())
    assets = json.loads((folder / "card_assets.json").read_text())
    caption = (folder / "caption.txt").read_text()
    video, cover = folder / "evening-briefing.mp4", folder / "reel_cover.jpg"
    timings = quality["card_timing"]
    body_duration = quality.get("narration_duration", quality["duration"])
    cover_time = quality["card_cover_time"]
    if (len(cards) != len(rendered) or len(timings) != len(cards)
            or not quality["passed"] or timings[0]["start"] != 0 or not 0 <= cover_time < timings[0]["end"]
            or abs(timings[-1]["end"] - body_duration) > .07
            or any(a["end"] != b["start"] for a, b in zip(timings, timings[1:]))):
        raise ValueError("Card timeline does not match its encoded preview")
    if assets != [row["visual"]["asset"] for row in rendered if "asset" in row["visual"]]:
        raise ValueError("Card asset provenance differs from the rendered plan")
    if any(asset["credit"] not in caption for asset in assets):
        raise ValueError("Caption draft is missing a cleared asset credit")
    ffmpeg = shutil.which("ffmpeg")
    warnings = []
    captions = None
    if white:
        words = json.loads((folder / "speech_timing.json").read_text())
        captions = white_spoken.verify(video, script, words, quality, ffmpeg)
        white_story_edit.verify_meme(script, rendered)
        if opening is None:
            frame = white_spoken.clean_cover_frame(decoded_frame(video, ffmpeg, cover_time))
            jpeg = BytesIO()
            frame.save(jpeg, "JPEG", quality=96)
            with Image.open(cover) as image, Image.open(jpeg) as expected:
                difference = ImageChops.difference(image.convert("RGB"), expected.convert("RGB"))
            if any(high > 3 for _, high in difference.resize((30, 48), Image.Resampling.BOX).getextrema()):
                raise ValueError("White cover must match the decoded opening with a clean caption rail")
        first = {"passed": True, "at_seconds": cover_time, "card_sha256": brand.sha(cover)}
        if not 24 <= quality["duration"] <= 32:
            warnings.append("outside_preferred_24_to_32_seconds")
    else:
        first = verify_card_frame(video, cover, ffmpeg, at_seconds=cover_time,
                                  filename="card_cover_verified.png")
    if opening is not None:
        opening_end = timings[0]["end"]
        if cover_time != min(1.2, opening_end / 2):
            raise ValueError("Hot cover must be sampled at the opening card's cover time")
        # Sample the actual opening and the last frame before the next card.
        last = (round(opening_end * FPS) - 1) / FPS
        frame = decoded_frame(video, ffmpeg, cover_time)
        with Image.open(cover) as uploaded:
            verify_hot_opening_headline(opening, uploaded, decoded_frame(video, ffmpeg, 0),
                                        frame, decoded_frame(video, ffmpeg, last),
                                        illustrated=script.get("hot_layout") == "illustrated_v1")
            expected_jpeg = BytesIO()
            (white_spoken.clean_cover_frame(frame) if white else frame).save(expected_jpeg, "JPEG", quality=96)
            with Image.open(expected_jpeg) as expected:
                # Compare local regions so a wrong graphic cannot hide in a
                # mostly white cover. Allow small JPEG implementation noise.
                difference = ImageChops.difference(uploaded.convert("RGB"), expected.convert("RGB"))
            tiles = difference.resize((30, 48), Image.Resampling.BOX)
            if any(high > 3 for _, high in tiles.getextrema()):
                raise ValueError("Hot cover does not match the encoded opening frame")
    if not 0 <= script["speech_start_seconds"] <= .5:
        raise ValueError("Card narration must begin within half a second")
    motion = []
    progressing = False
    for i, (card, plan, timing) in enumerate(zip(cards, rendered, timings)):
        if (plan["text"] != card["text"] or plan["kind"] != card["kind"]
                or any(plan[key] != timing[key] for key in ("start", "end"))):
            raise ValueError("Card copy or timing changed in the export")
        display = opening["text"] if i == 0 and opening is not None else None
        if opening is not None and (("display_text" in plan) != (i == 0) or plan.get("display_text") != display):
            raise ValueError("Card display metadata differs from the verified claim")
        visual = plan["visual"]
        if visual["kind"] == "sourced_fact_graphic":
            require_distinct_slots(display or card["text"], *(row["value"] for row in visual["facts"]))
        verify_visual(script, card, i, visual, folder, reference=reference)
        if visual["kind"] == "parody_art":
            if plan["parody_label"] != PARODY_LABEL:
                raise ValueError("Painting card requires readable fictional-dialogue disclosure")
            if white or script.get("hot_white_edit") == "footage_first_v1":
                start, end = timing["start"], timing["end"]
                cut = (white_story_edit.parody_time if white else hot_parody_start)(start, end)
                if cut is None or plan.get("parody_start") != cut or not start < cut < end:
                    raise ValueError("Hot painting must use the second half of its factual beat")
                frames = hot_parody_plates(script, card, visual, folder)
                # Check the encoded factual lead-in and the labeled painting.
                for timestamp, expected in zip(((start + cut) / 2, (cut + end) / 2), frames):
                    actual = decoded_frame(video, ffmpeg, timestamp)
                    delta = ImageChops.difference(actual, expected)
                    if white:
                        delta = delta.crop((32, 300, 1048, 1432))
                    if max(ImageStat.Stat(delta).mean) > 8:
                        raise ValueError("Encoded painting or factual lead-in differs from its reviewed plan")
            continue
        start, end = timing["start"], timing["end"]
        x, y, r, b = plan["content_box"]
        if not 0 <= x < r <= 1080 or not 0 <= y < b <= 1920:
            raise ValueError("Card has invalid content geometry")

        def crop_at(stamp):
            return decoded_frame(video, ffmpeg, stamp).crop((x, y, r, b)).resize((160, 160))

        if white and visual["kind"] == "sourced_fact_graphic":
            from PIL import ImageColor
            cues = white_story_edit.reveals(script, visual, words, timing)
            if plan.get("spoken_reveals") != cues or plan.get("reveals") != [cue["at"] - start for cue in cues]:
                raise ValueError("White fact reveal is not timed to the approved spoken claim")
            if len(cues) < len(visual["facts"]):
                warnings.append(f"card_{i + 1}_simplified_reveals")
            facts = {row["sentence_index"]: row for row in visual["facts"]}
            diagram, fact_tops = white_motion.layout(script, i, card, timing, words, cues)
            for layer in diagram:
                moment = min(end - .05, layer.at + .31)
                x, y = white_motion.LEFT, layer.top
                actual = decoded_frame(video, ffmpeg, moment).crop((x, y, x + layer.image.width, y + layer.image.height))
                difference = ImageChops.difference(actual, layer.image)
                if max(ImageStat.Stat(difference).mean) > 6:
                    raise ValueError("Encoded White diagram differs from its verified spoken claim")
            pairs = []
            for top, cue in zip(fact_tops, cues):
                region = (66, top, 1014, top + 250)
                before = max(start, cue["at"] - .08)
                after = min(end - .05, cue["at"] + .31)
                plain = Image.new("RGB", (948, 250), ImageColor.getrgb(white_spoken.PAPER))
                panel = fact_plate(facts[cue["sentence_index"]])
                settled = plain.copy()
                settled.paste(panel, mask=panel.getchannel("A"))
                for moment, expected in ((before, plain), (after, settled)):
                    actual = decoded_frame(video, ffmpeg, moment).crop(region)
                    delta = ImageChops.difference(actual, expected)
                    if max(high for _, high in delta.resize((19, 10), Image.Resampling.BOX).getextrema()) > 25:
                        raise ValueError("Encoded White fact is missing, changed or mistimed")
                pairs.append((before, after))
            progressing |= i > 0 and (bool(cues) or len(diagram) > 1)
        elif visual["kind"] == "sourced_fact_graphic":
            reveals = plan["reveals"]
            if len(reveals) != max(1, len(visual["facts"])) or any(not 0 < t < end-start for t in reveals):
                raise ValueError("Missing staged content reveals")
            pairs = [(max(start, start+t-.07), min(end-.04, start+t+.15)) for t in reveals]
        else:
            duration = end - start
            points = [start + duration * fraction for fraction in (.12, .5, .85)]
            pairs = list(zip(points, points[1:]))
        differences = [sum(ImageStat.Stat(ImageChops.difference(crop_at(a), crop_at(b))).mean)/3 for a, b in pairs]
        if white:
            if visual["kind"] == "cleared_subject_footage":
                from tools.white_story_opening import verify_footage_at
                from tools.news_card_render import footage_layout
                box, transform = footage_layout(white=True)
                if tuple(plan["content_box"]) != box:
                    raise ValueError("White footage window does not match the safe layout")
                verify_footage_at(folder, video, visual["asset"], box, transform, ffmpeg, start, start + .12)
                if visual["asset"].get("archival_year"):
                    from tools.news_card_render import archival_label
                    expected = archival_label(visual["asset"])
                    actual = decoded_frame(video, ffmpeg, start + .15).crop((60, 1444, 1018, 1492))
                    if max(ImageStat.Stat(ImageChops.difference(actual, expected)).mean) > 3:
                        raise ValueError("White archival footage must have its verified date in the encoded frame")
                moving = max(differences, default=0) >= .25
                if i == 0:
                    early = ImageChops.difference(crop_at(0), crop_at(min(.65, end / 2)))
                    if not moving or max(ImageStat.Stat(early).mean) < .15:
                        raise ValueError("White opening has no detectable footage motion at the start")
                progressing |= i > 0 and moving
                if not moving:
                    warnings.append(f"card_{i + 1}_subtle_video")
        elif (max(differences) < .25 or
                (visual["kind"] == "sourced_fact_graphic" and min(differences) < .18)):
            raise ValueError(f"Card {i + 1} has no detectable motion in its factual content")
        motion.append({"card": i, "kind": visual["kind"], "sample_pairs": pairs, "mean_pixel_changes": differences})
    if white and not progressing:
        raise ValueError("White body requires relevant motion or a timed factual reveal after the opening")
    result = {"passed": True, "kind": "local_card_preview", "publication_authorized": False,
              "video_sha256": brand.sha(video), "cover": first, "moving_cards": motion,
              "artwork_credits": [asset["credit"] for asset in assets if asset["kind"] == "parody_art"]}
    if white:
        result.update(spoken_captions=captions, warnings=warnings)
    (folder / "prepublish_qa.json").write_text(json.dumps(result, indent=2))
    return result
