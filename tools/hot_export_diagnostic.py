"""Local Hot editorial/export check. No delivery identity, archive, or upload."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4


# New subprocess only: strip all inherited GitHub, Render, posting and signer
# variables before importing tools that read the environment. Do not load .env.
MEDIA_ENV = {"OPENROUTER_API_KEY", "GROQ_API_KEY", "PEXELS_API_KEY", "PIXABAY_API_KEY"}
PROCESS_ENV = {"PATH", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR"}


def isolate_environment(scratch, run_id, kit):
    kept = {k: v for k, v in os.environ.items() if k in PROCESS_ENV | MEDIA_ENV}
    sys.dont_write_bytecode = True
    os.environ.clear()
    os.environ.update(kept, PYTHON_DOTENV_DISABLED="1", HOME=str(scratch), TMPDIR=str(scratch),
        XDG_CACHE_HOME=str(scratch), OPENROUTER_RATE_LIMIT_CACHE=str(scratch / "openrouter.json"),
        CRONISPHERE_NAUTICO_KIT_PATH=str(kit), GITHUB_RUN_ID=run_id,
        ACTIONS_PROVIDER_FAST_FAIL="1", JSON_PRIMARY_PROVIDER="openrouter",
        REVIEW_PRIMARY_PROVIDER="openrouter", VIDEO_PROVIDERS="pexels,commons,pixabay",
        YOUTUBE_FFMPEG_THREADS="2")
    # Suppress dotenv in versions that do not honor PYTHON_DOTENV_DISABLED.
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False


def snapshot_policy(snapshot, at):
    from tools import reel_cover_colors, story_claims
    from tools.manual_photo_card import PALETTE, select_color

    required = {"as_of", "recent_colors", "history", "last_track", "previous_meme_art"}
    if not isinstance(snapshot, dict) or set(snapshot) != required:
        raise ValueError("Explicit local editorial snapshot required")
    stamp = datetime.fromisoformat(snapshot["as_of"])
    if stamp.utcoffset() is None or not timedelta() <= at - stamp <= timedelta(hours=4):
        raise ValueError("Editorial snapshot is stale or has no valid observation time")
    rows, colors, art = (snapshot[key] for key in ("history", "recent_colors", "previous_meme_art"))
    track = snapshot["last_track"]
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 160
            or not isinstance(colors, list) or not 1 <= len(colors) <= 12
            or any(not isinstance(color, str) or color not in PALETTE for color in colors)
            or not isinstance(art, list) or len(art) > 160
            or any(not isinstance(item, str) or not 1 <= len(item) <= 200 for item in art)
            or track not in (None, "mgltng", "HIL V", "Resorting")):
        raise ValueError("Editorial snapshot needs known stories and cover history")
    known = []
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"title", "narration", "urls"}
                or not isinstance(row["title"], str) or not 1 <= len(row["title"].strip()) <= 500
                or not isinstance(row["narration"], str) or len(row["narration"]) > 5000
                or not isinstance(row["urls"], list) or len(row["urls"]) > 20
                or any(not isinstance(url, str) or len(url) > 2000 for url in row["urls"])):
            raise ValueError("Invalid editorial history row")
        known.append(story_claims.development(title=row["title"], narration=row["narration"],
                     urls=row["urls"], caption_only=not row["urls"]))
    day = at.date().isoformat()
    return {"date": day, "known": known, "previous": [{**row, "editorial_sources": row["urls"]} for row in rows],
            "cover": {"version": reel_cover_colors.VERSION, "color": select_color(day + "-hot", tuple(colors))},
            "last_track": track, "previous_meme_art": art}


def _bytes(folder):
    from tools.one_button_hot import hot_archive_limits

    hashes = {}
    for name, limit in hot_archive_limits(folder).items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Missing or invalid Hot export file")
        hashes[name] = sha256(path.read_bytes()).digest()
    return hashes


def verify_local(folder, day, run_id):
    from tools.one_button_hot import check_export

    if not run_id.startswith("private-hot-diagnostic-"):
        raise ValueError("Missing diagnostic-only run identity")
    before = _bytes(folder)
    check_export(folder, day, run_id)
    if _bytes(folder) != before:
        raise ValueError("Validated bytes changed during the private export check")
    # Deliberately do not emit the files, hashes, or identity as a reusable
    # preview record. The caller's TemporaryDirectory deletes the bundle.
    return {"export_passed": True, "send_attempted": False, "delivery_readiness": "not_checked"}


def run(snapshot, run_id):
    from tools import one_button_hot as hot

    if os.environ.get("GITHUB_RUN_ID") != run_id or not run_id.startswith("private-hot-diagnostic-"):
        raise ValueError("Diagnostic identity required")
    policy = snapshot_policy(snapshot, hot.now())
    return hot.build_hot_candidate(policy, hot.music_file().read_bytes(),
                                   lambda folder, day: verify_local(folder, day, run_id))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--music-kit", type=Path, required=True)
    args = parser.parse_args(argv)
    run_id = "private-hot-diagnostic-" + uuid4().hex
    if not args.music_kit.is_absolute() or args.music_kit.is_symlink():
        parser.error("Pass the absolute path of the approved local Nautico kit")
    try:
        if args.snapshot.stat().st_size > 640_000:
            raise ValueError("Oversized snapshot")
        snapshot = json.loads(args.snapshot.read_bytes())
        with TemporaryDirectory(prefix="hot-diagnostic-env-") as directory:
            isolate_environment(Path(directory), run_id, args.music_kit)
            from tools import manual_reel, youtube_daily
            youtube_daily.OUTPUT_ROOT = Path(directory) / "output"
            from tools.one_button_hot import ScriptReviewHeld

            if not os.getenv("OPENROUTER_API_KEY", "").strip():
                parser.error("A separately scoped OpenRouter API key is required for this live diagnostic")
            try:
                result = run(snapshot, run_id)
            except ScriptReviewHeld as error:
                print("HELD", error.reason, *error.provider_fields, flush=True)
                return 2
            except manual_reel.Held as error:
                print("HELD", error.reason, flush=True)
                return 2
            print(json.dumps(result), flush=True)
            return 0
    except (OSError, TypeError, ValueError) as error:
        print(f"HELD private_export_input_or_validation_error ({type(error).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
