"""Bounded, credential-free footage diagnostics for operators and writer revisions."""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

CONCRETE_QUERY_RULE = (
    "Every visual_query must be a concrete, filmable physical noun phrase of 2–6 words that stock video libraries "
    "would label, such as person tapping tablet screen, hands typing on laptop, server racks data center, "
    "engineer reviewing circuit board, or courtroom gavel. Do not use product names, model names, feature names, "
    "abstract concepts, or story jargon such as single element, synthid watermark identified, or Nano Banana 3 "
    "layers. The query must illustrate the actual scene narration; unrelated footage is rejected."
)
NOUNS = Path(__file__).resolve().parents[1] / "editorial/visual_nouns.json"
QUERY_STOP = set("a an the of for and on from with to by in close up use real world technology showing".split())
_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
_CREDENTIAL = re.compile(r"(?i)\b(?:bearer\s+|(?:api[_-]?key|token|secret|password|authorization)\s*[:=]\s*)[^\s,;]+")
_ENV_CREDENTIAL = re.compile(r"(?:KEY|TOKEN|SECRET|PASSWORD|AUTHORIZATION)(?:$|_)", re.I)


def warn_abstract_queries(scenes, warnings):
    try:
        nouns = set(json.loads(NOUNS.read_text()))
    except (OSError, TypeError, ValueError):
        return
    for index, scene in enumerate(scenes, 1):
        query = scene.get("visual_query", "")
        words = set(re.findall(r"[a-z]+", query.lower())) - QUERY_STOP
        if words and not any(word in nouns or word.rstrip("s") in nouns for word in words):
            message = f"Abstract visual query: {query}"
            warnings.append({"scene": index, "check": "abstract_visual_query", "query": query, "message": message})
            print(message, flush=True)


def _public_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            return urlunsplit((parsed.scheme, parsed.hostname, parsed.path, "", ""))
    except ValueError:
        pass
    return "[redacted URL]"


def _clean(value, limit=240):
    value = " ".join(str(value or "").split())
    value = _URL.sub(lambda match: _public_url(match[0]), value)
    value = _CREDENTIAL.sub("[redacted]", value)
    credentials = {secret for name, secret in os.environ.items() if _ENV_CREDENTIAL.search(name) and len(secret) >= 4}
    for secret in sorted(credentials, key=len, reverse=True):
        value = value.replace(secret, "[redacted]")
    return value[:limit]


def _rows(path):
    try:
        data = json.loads(path.read_text())
        return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def revision_diagnostics(folder, error):
    index = getattr(error, "scene", None)
    if index is None and (match := re.search(r"\bscene (\d+)\b", str(error), re.I)):
        index = int(match[1])
    if type(index) is not int or index < 0:
        return []
    scene_folder = folder / "visual_review" / f"scene_{index}"
    searches = _rows(scene_folder / "searches.json")
    attempts = _rows(scene_folder / "attempts.json")
    return [{"scene": index, "searches": [
        {"query": _clean(row.get("query")), "returned": row.get("returned"), "eligible": row.get("eligible")}
        for row in searches[:12]], "rejections": [
        {"query": _clean(row.get("query")),
         "reason": _clean(row.get("reason") or row.get("failure_type"), 160)}
        for row in attempts if not row.get("accepted")][-5:]}]


def format_failure(index, searches, attempts, *, search_errors=(), skipped_for_limit=0,
                   limited_providers=(), cooling_providers=()):
    head = f"::group::Footage diagnostics scene {index}"
    tail = (f"search_errors={_clean(','.join(sorted(set(search_errors))))} skipped_for_limit={skipped_for_limit} "
            f"limited_providers={_clean(','.join(sorted(limited_providers)))} "
            f"providers_in_cooldown={_clean(','.join(sorted(cooling_providers)))}\n::endgroup::")
    lines = [head]
    rows = [
        (f"query={_clean(row.get('query'))} broadened={row.get('broadened')} returned={row.get('returned')} "
         f"eligible={row.get('eligible')} too_short={row.get('too_short')} "
         f"providers={_clean(','.join(row.get('providers', ())))}")
        for row in searches
    ] + [
        (f"candidate provider={_clean(row.get('provider') or 'unknown')} query={_clean(row.get('query'))} "
         f"accepted={row.get('accepted')} failure_type={_clean(row.get('failure_type'))} "
         f"reason={_clean(row.get('reason'), 160)} source_url={_clean(row.get('source_url'))}")
        for row in attempts
    ]
    remaining = 6000 - len(head) - len(tail) - len("\n[additional rows omitted]\n")
    for line in rows:
        if len(line) + 1 > remaining:
            lines.append("[additional rows omitted]")
            break
        lines.append(line)
        remaining -= len(line) + 1
    return "\n".join([*lines, tail])


def log_failure(index, searches, attempts, **status):
    block = format_failure(index, searches, attempts, **status)
    print(block, flush=True)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        try:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("\n" + "\n".join("    " + line for line in block.splitlines()) + "\n")
        except OSError:
            pass  # Optional diagnostics never change a footage outcome.


def log_success(index, searches, reviewed):
    print(f"Footage scene {index}: accepted=True queries={len(searches)} "
          f"eligible_total={sum(row['eligible'] for row in searches)} reviewed={reviewed}", flush=True)
