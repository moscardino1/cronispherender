from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_run_manifest(output_dir: str | Path) -> dict[str, Any]:
    manifest_path = Path(output_dir) / "run.json"
    if not manifest_path.exists():
        return {}

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def update_run_manifest(output_dir: str | Path, **updates: Any) -> dict[str, Any]:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    data = read_run_manifest(output_path)
    now = utc_now_iso()
    data.setdefault("created_at", now)
    data.update({key: value for key, value in updates.items() if value is not None})
    data["updated_at"] = now

    manifest_path = output_path / "run.json"
    temp_path = manifest_path.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temp_path.replace(manifest_path)
    return data
