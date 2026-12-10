"""Preview-only editorial advice and measurements from the exported timeline."""
import json
import math
import os
import re

from tools.spoken_text import complete_sentences

FLAGS = frozenset({"hook_v1", "pace_v1", "length_v1", "follow_v1", "scoring_v1"})
NEWS = {"daily_news", "tech_files"}
CONFLICT = re.compile(
    r"\b(?:ban\w*|block\w*|contradict\w*|charg\w*|investigat\w*|accus\w*|su(?:e|es|ed)|"
    r"stop(?:s|ped|ping)?|cut\w*|pull\w*|lost|loses?|reject\w*|den(?:y|ies|ied)|"
    r"replac\w*|forc\w*|sav\w*|fail\w*|cost\w*|risk\w*|chang\w*|prevent\w*|discover\w*|"
    r"made|let|turn\w*|surpris\w*|used|expos\w*)\b", re.I)
STAKES = re.compile(
    r"\d|[$€£%]|\b(?:jobs?|workers?|users?|customers?|chips?|privacy|access|supply|trade|"
    r"power|control|rights?|money|data|prices?|safety|security|exports?|patients?|lives|"
    r"markets?|phones?|computers?|machines?|printing|calls?|signals?|messages?|secrets?)\b", re.I)
ACTOR = re.compile(r"\b(?:[A-Z]{2,}|[A-Z][a-z]+[A-Z]\w*|[A-Z][a-z]+)\b")
NOT_ACTORS = {"A", "An", "The", "In", "On", "After", "Before", "When", "How", "What", "Why",
              "AI", "USB", "Wi", "Today", "This", "That", "Markets", "Stocks", "Shares", "Monday",
              "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "GPT", "Open",
              "Shares", "Users", "People", "Workers", "Regulators", "Doctors", "Researchers", "Scientists"}
BANNED = {
    "definition-first": r"^(?:what (?:is|are)\b|.{1,55}\b(?:is|are|was|were) (?:a|an|the (?:term|name) for)\b)",
    "date-first": r"^(?:in |on |since |by )?(?:\d{4}\b|today\b|yesterday\b|"
                  r"(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|"
                  r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\b)",
    "market-move-first": r"^(?:the )?.{0,42}\b(?:shares?|stocks?|bitcoin|crypto|markets?) "
                         r"(?:rose|fell|slid|jumped|dipped|surged|gained|dropped|climbed|tumbled|rallied)\b",
    "product-feature-first": r"^.{0,65}\b(?:features?|offers?|sports?|ships? with|comes? with|"
                             r"adds?|introduces?|unveils?|debut\w*)\b",
}
HOOK_RULE = ("Open with a named actor, a reported conflict or concrete consequence, and who or what "
             "is at stake. Aim for 6–10 spoken words. Do not open with a definition, date, market move, "
             "or product feature. Put facts ahead of background; do not invent stakes.")
PACE_RULE = ("Put a second distinct, source-supported fact immediately after the hook. "
             "Save background and transitions until after that proof.")
FOLLOW_COPY = {
    "daily_news": ("Tomorrow’s tech verdict", "Tomorrow, another tech verdict."),
    "hot": ("Tomorrow’s tech verdict", "Tomorrow, another tech verdict."),
    "tech_files": ("Another tech mystery", "Next, another tech mystery."),
    "origins": ("Another invention decoded", "Next, another invention explained."),
    "scandals": ("Another tech scandal", "Next, another tech scandal."),
}


def active_flags(key, edition=None):
    if (os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or os.getenv(key, "").lower() != "false"
            or (key == "PUBLISH_EVENING" and edition not in NEWS)):
        return frozenset()
    requested = FLAGS.intersection(item.strip() for item in os.getenv("CRONISPHERE_RETENTION_FLAGS", "").split(","))
    return requested - {"length_v1", "scoring_v1"} if key == "PUBLISH_HISTORY" else requested


def hook_features(line, source_text):
    actor = any(name not in NOT_ACTORS and re.search(rf"\b{re.escape(name)}\b", source_text, re.I)
                for name in ACTOR.findall(line))
    return actor, bool(CONFLICT.search(line)), bool(STAKES.search(line))


def hook_findings(line, source_text, maximum):
    findings = [name for name, pattern in BANNED.items() if re.search(pattern, line, re.I)]
    findings.extend(f"missing {feature}" for feature, present in zip(
        ("named actor", "conflict or consequence", "concrete stakes"), hook_features(line, source_text)) if not present)
    if len(line.split()) > maximum:
        findings.append(f"opening exceeds {maximum} words")
    return findings


def story_weight(source):
    if source.get("forced") or source.get("edition") not in NEWS:
        return 0
    title = source["title"]
    actor, action, stakes = hook_features(title, source["text"])
    if actor and action and stakes:
        return 24
    return -12 if not action else 0


def _word_span(narration, sentence, words, *, after_hook=False):
    from tools.video_briefing import normalized

    chunks = [normalized(word["text"]) for word in words]
    actual, needle = "".join(chunks), normalized(sentence)
    if not needle or actual != normalized(narration):
        return None
    normalized_sentences = [normalized(line) for line in complete_sentences(narration)]
    if not normalized_sentences or "".join(normalized_sentences) != actual:
        return None
    start_char = 0
    for index, line in enumerate(normalized_sentences):
        if line == needle and (index > 0 or not after_hook):
            break
        start_char += len(line)
    else:
        return None
    end_char = start_char + len(needle)
    position, start = 0, None
    for word, chunk in zip(words, chunks):
        if position <= start_char < position + len(chunk):
            start = word["start"]
        position += len(chunk)
        if position >= end_char:
            return start, word["end"]
    return None


def second_claim(claims):
    if not claims:
        return None
    opening = {(ref["source_id"], ref["evidence_id"]) for ref in claims[0]["evidence"]}
    return next((claim["text"] for claim in claims[1:]
                 if any((ref["source_id"], ref["evidence_id"]) not in opening for ref in claim["evidence"])), None)


def origins_second_claim(scenes, verdict):
    evidence = {item["scene"]: set(item["fact_indices"]) for item in verdict.get("scene_evidence", [])}
    sentences = [(index, sentence) for index, scene in enumerate(scenes)
                 for sentence in complete_sentences(scene["narration"])]
    proof = verdict.get("retention_proof", [])
    if isinstance(proof, list) and len(proof) == 2 and all(isinstance(item, dict) for item in proof) and sentences:
        first, second = proof
        first_index, second_index = first.get("fact_index"), second.get("fact_index")
        if (first.get("quote") == sentences[0][1] and type(first_index) is int and type(second_index) is int
                and first_index in evidence.get(0, set()) and first_index != second_index):
            for scene_index, sentence in sentences[1:]:
                if second.get("quote") == sentence and second_index in evidence.get(scene_index, set()):
                    return sentence
    return None


def measurements(narration, words, flags, *, proof=None, lead_in=0.0, duration=None, follow=None):
    first = next(iter(complete_sentences(narration)), "")
    report = {"version": 1, "preview_only": True, "flags": sorted(flags),
              "first_line": first, "duration_seconds": duration, "warnings": []}
    for key, flag, line, boundary, cap in [
        ("hook_end_seconds", "hook_v1", first, 1, 3.0),
        ("second_fact_start_seconds", "pace_v1", proof, 0, 8.0),
    ]:
        if flag not in flags:
            continue
        span = _word_span(narration, line, words, after_hook=boundary == 0) if line else None
        change = span[boundary] + lead_in if span else None
        report[key] = change
        if change is None:
            report["warnings"].append(f"{key}: evidenced word timing unavailable")
        elif change > cap:
            report["warnings"].append(f"{key}: measured {change:.2f}s exceeds {cap:.1f}s")
    if "length_v1" in flags and not within_news_length(duration):
        report["warnings"].append(f"Final export duration {duration!r}s outside 25–35s")
    if "follow_v1" in flags:
        report["follow_reason"] = follow
        if not follow or not follow.get("spoken"):
            report["warnings"].append("Closing follow reason was not spoken")
    return report


def within_news_length(duration):
    return duration is not None and math.isfinite(duration) and 25 <= duration <= 35


def save_report(folder, report, *, style=()):
    report["warnings"].extend(style)
    for warning in report["warnings"]:
        print(f"::warning::Retention preview: {warning}", flush=True)
    (folder / "retention.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


def require_publishable(folder, script):
    if script.get("retention_preview") or (folder / "retention.json").exists():
        raise ValueError("Retention experiments are preview-only")


def preview_output(folder, flags):
    return folder / ("retention-" + "-".join(sorted(flags))) if flags else folder


def closing_audio(flags, lane, folder, ffmpeg, ffprobe, voice):
    if "follow_v1" not in flags:
        return None
    import asyncio
    import subprocess

    from tools.narration_pacing import trim_opening
    from tools.reel_runtime import FOLLOW_SECONDS
    from tools.video_briefing import SpeechUnavailable, synthesize
    from tools.youtube_daily import _media_duration

    _, line = FOLLOW_COPY[lane]
    raw = folder / "follow_reason.mp3"
    report = {"text": line, "spoken": False}
    try:
        words = asyncio.run(synthesize(line, raw, voice=voice["id"], rate=voice["rate"], pitch=voice["pitch"]))
        audio, words = trim_opening(raw, words, ffmpeg)
        duration = _media_duration(audio, ffprobe)
        if words and 0 < words[-1]["end"] <= FOLLOW_SECONDS:
            if duration > FOLLOW_SECONDS:
                shortened = folder / "follow_reason.wav"
                subprocess.run([ffmpeg, "-y", "-i", str(audio), "-t", str(FOLLOW_SECONDS),
                                "-c:a", "pcm_s16le", str(shortened)], check=True, capture_output=True)
                audio = shortened
                duration = _media_duration(audio, ffprobe)
            if 0 < duration <= FOLLOW_SECONDS:
                return {**report, "spoken": True, "duration_seconds": duration, "path": audio}
    except (SpeechUnavailable, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"::warning::Retention follow audio: {exc}", flush=True)
    return report


def closing_duration(flags):
    from tools.brand_current import RECEIPTS_SECONDS
    from tools.reel_runtime import CREDITS_SECONDS, FOLLOW_SECONDS

    if "length_v1" in flags:
        return FOLLOW_SECONDS + CREDITS_SECONDS
    return FOLLOW_SECONDS if "follow_v1" in flags else RECEIPTS_SECONDS


def complete_render(folder, script, words, flags, quality, end_card, *, proof=None, style=()):
    if not flags:
        return
    from tools.tech_history_branding import narration_offset

    opening = end_card.get("opening_cover")
    follow = end_card.get("retention_follow")
    report = measurements(script["narration"], words, flags, proof=proof, duration=quality["duration"],
                          lead_in=narration_offset(opening) if opening else 0.0, follow=follow)
    save_report(folder, report, style=style)
    quality["retention_preview"] = report
