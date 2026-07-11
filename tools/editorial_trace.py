from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TRACE_FILENAME = "decision_trace.json"


def trace_path(output_dir: str | Path) -> Path:
    return Path(output_dir) / TRACE_FILENAME


def read_decision_trace(output_dir: str | Path) -> dict[str, Any]:
    path = trace_path(output_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_decision_trace(output_dir: str | Path, trace: dict[str, Any]) -> dict[str, Any]:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    path = trace_path(output_path)
    temp_path = path.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(trace, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temp_path.replace(path)
    return trace


def update_decision_trace(output_dir: str | Path, **updates: Any) -> dict[str, Any]:
    trace = read_decision_trace(output_dir)
    trace.update({key: value for key, value in updates.items() if value is not None})
    return write_decision_trace(output_dir, trace)
