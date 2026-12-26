"""Full run traceability: manifest, SHA-256 checksums, stage timings, and trace.html report."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def slugify(text: str, max_len: int = 42) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:max_len] or "topic"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class RunTrace:
    """Manages a single traceable pipeline execution directory and manifest."""

    def __init__(self, runs_root: Path, topic: str, cli_args: dict[str, Any]) -> None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.run_id = f"{ts}_{slugify(topic)}"
        self.run_dir = runs_root / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.topic = topic
        self.start_wall = datetime.now(timezone.utc).isoformat()
        self.start_mono = time.monotonic()
        self.manifest: dict[str, Any] = {
            "run_id": self.run_id,
            "topic": topic,
            "started_at": self.start_wall,
            "finished_at": None,
            "total_duration_sec": None,
            "status": "running",
            "cli_args": cli_args,
            "stages": [],
            "artifacts": {},
            "warnings": [],
        }
        self._active_stage: dict[str, Any] | None = None
        self._flush()

    def path(self, filename: str) -> Path:
        return self.run_dir / filename

    def start_stage(self, name: str, description: str = "") -> None:
        stage = {
            "name": name,
            "description": description,
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": None,
            "duration_sec": None,
            "details": {},
            "_t0": time.monotonic(),
        }
        self.manifest["stages"].append(stage)
        self._active_stage = stage
        print(f"[{name}] {description or 'Starting...'}", flush=True)

    def end_stage(self, status: str = "ok", details: dict[str, Any] | None = None) -> None:
        if not self._active_stage:
            return
        t0 = self._active_stage.pop("_t0", time.monotonic())
        dur = round(time.monotonic() - t0, 3)
        self._active_stage["status"] = status
        self._active_stage["finished_at"] = datetime.now(timezone.utc).isoformat()
        self._active_stage["duration_sec"] = dur
        if details:
            self._active_stage["details"] = details
        print(f"[{self._active_stage['name']}] -> {status.upper()} ({dur:.2f}s)", flush=True)
        self._active_stage = None
        self._flush()

    def warn(self, msg: str) -> None:
        self.manifest["warnings"].append(msg)
        print(f"[WARN] {msg}", flush=True)
        self._flush()

    def record_artifact(self, key: str, file_path: Path, extra: dict[str, Any] | None = None) -> None:
        if not file_path.exists():
            return
        entry: dict[str, Any] = {
            "filename": file_path.name,
            "path": str(file_path.resolve()),
            "size_bytes": file_path.stat().st_size,
            "sha256": sha256_file(file_path),
        }
        if extra:
            entry.update(extra)
        self.manifest["artifacts"][key] = entry
        self._flush()

    def write_json(self, filename: str, data: Any, artifact_key: str | None = None) -> Path:
        p = self.path(filename)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        if artifact_key:
            self.record_artifact(artifact_key, p)
        return p

    def write_text(self, filename: str, text: str, artifact_key: str | None = None) -> Path:
        p = self.path(filename)
        p.write_text(text, encoding="utf-8")
        if artifact_key:
            self.record_artifact(artifact_key, p)
        return p

    def finish(self, status: str = "ok") -> Path:
        self.manifest["status"] = status
        self.manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
        self.manifest["total_duration_sec"] = round(time.monotonic() - self.start_mono, 3)
        self._flush()
        self._build_trace_html()
        return self.path("manifest.json")

    def _flush(self) -> None:
        clean = dict(self.manifest)
        clean["stages"] = [
            {k: v for k, v in s.items() if not k.startswith("_")}
            for s in self.manifest["stages"]
        ]
        self.path("manifest.json").write_text(
            json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def _build_trace_html(self) -> None:
        """Build a clean, self-contained Cronisphere-styled audit report."""
        esc = html.escape

        def load_json(name: str) -> Any:
            p = self.path(name)
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

        research = load_json("01_research.json") or {}
        script = load_json("02_script.json") or {}
        voice = load_json("03_voiceover.json") or {}
        audio = load_json("04_audio_mix.json") or {}
        render = load_json("06_render.json") or {}
        caption = self.path("caption.txt").read_text(encoding="utf-8") if self.path("caption.txt").exists() else ""

        sources = research.get("sources", [])
        source_rows = "\n".join(
            f"<tr>"
            f"<td><span class='badge'>{esc(s.get('id',''))}</span></td>"
            f"<td>{esc(s.get('provider',''))}</td>"
            f"<td><a href='{esc(s.get('url','#'))}' target='_blank' rel='noreferrer'>{esc(s.get('title',''))}</a>"
            f"<div class='snippet'>{esc(str(s.get('snippet',''))[:240])}</div></td>"
            f"<td>{esc(str(s.get('published_at','') or '—'))}</td>"
            f"</tr>"
            for s in sources
        ) or "<tr><td colspan='4'>No sources recorded.</td></tr>"

        scenes = (script.get("plan") or {}).get("scenes", [])
        scene_rows_list = []
        for idx, sc in enumerate(scenes):
            cite_badges = " ".join(
                f"<span class='badge badge-cream'>{esc(cid)}</span>"
                for cid in sc.get("source_ids", [])
            ) or "<span class='warn'>none</span>"
            scene_rows_list.append(
                f"<tr>"
                f"<td><span class='badge'>{idx+1:02d}</span></td>"
                f"<td><strong>{esc(str(sc.get('role','')))}</strong><br><span class='mono-sm'>{esc(str(sc.get('stamp_word','')))}</span></td>"
                f"<td>{esc(str(sc.get('narration','')))}</td>"
                f"<td>{esc(str(sc.get('bottom_pill','')))}</td>"
                f"<td>{cite_badges}</td>"
                f"</tr>"
            )
        scene_rows = "\n".join(scene_rows_list) or "<tr><td colspan='5'>No scenes recorded.</td></tr>"

        stage_rows = "\n".join(
            f"<tr>"
            f"<td class='mono-sm'>{esc(s.get('name',''))}</td>"
            f"<td><span class='status status-{esc(s.get('status',''))}'>{esc(s.get('status','').upper())}</span></td>"
            f"<td class='mono-sm'>{s.get('duration_sec','—')}s</td>"
            f"<td class='mono-sm'>{esc(json.dumps(s.get('details', {}))[:220])}</td>"
            f"</tr>"
            for s in self.manifest["stages"]
        )

        artifact_rows = "\n".join(
            f"<tr>"
            f"<td class='mono-sm'>{esc(k)}</td>"
            f"<td><a href='{esc(v['filename'])}'>{esc(v['filename'])}</a></td>"
            f"<td class='mono-sm'>{v['size_bytes']:,} B</td>"
            f"<td class='mono-sm'>{esc(v['sha256'][:16])}…</td>"
            f"</tr>"
            for k, v in self.manifest["artifacts"].items()
        )

        warnings_html = ""
        if self.manifest["warnings"]:
            items = "".join(f"<li>{esc(w)}</li>" for w in self.manifest["warnings"])
            warnings_html = f"<section class='card card-warn'><h2>Warnings</h2><ul>{items}</ul></section>"

        audit = script.get("citation_audit", {})
        video_exists = self.path("final_reel.mp4").exists()
        cover_exists = self.path("cover.png").exists()

        doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Trace Report — {esc(self.topic)}</title>
<style>
  :root {{
    --bg: #2434bc;
    --bg-deep: #1b2798;
    --grid: #4c58d4;
    --lime: #d8fc54;
    --cream: #f8f4f0;
    --ink: #101814;
    --red: #ff4d4d;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 32px;
    background: var(--bg);
    background-image:
      linear-gradient(rgba(76,88,212,0.28) 1px, transparent 1px),
      linear-gradient(90deg, rgba(76,88,212,0.28) 1px, transparent 1px);
    background-size: 40px 40px;
    color: var(--cream);
    font-family: 'Helvetica Neue', Arial, sans-serif;
  }}
  .wrap {{ max-width: 1180px; margin: 0 auto; }}
  header {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-bottom: 24px; }}
  .tag-lime {{ background: var(--lime); color: var(--ink); font-family: 'PT Mono', Menlo, monospace; font-weight: 700; padding: 6px 12px; letter-spacing: 0.08em; }}
  .tag-ink {{ background: var(--ink); color: var(--cream); font-family: 'PT Mono', Menlo, monospace; padding: 6px 12px; letter-spacing: 0.06em; }}
  h1 {{ font-family: 'DIN Condensed', Impact, sans-serif; font-size: 56px; letter-spacing: 0.02em; margin: 8px 0 4px; text-transform: uppercase; line-height: 1; }}
  h2 {{ font-family: 'DIN Condensed', Impact, sans-serif; font-size: 28px; margin: 0 0 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--lime); }}
  .grid-top {{ display: grid; grid-template-columns: 320px 1fr; gap: 24px; margin-bottom: 24px; }}
  @media (max-width: 860px) {{ .grid-top {{ grid-template-columns: 1fr; }} }}
  .card {{ background: rgba(16,24,20,0.88); border: 2px solid var(--grid); padding: 20px; margin-bottom: 20px; }}
  .card-warn {{ border-color: var(--red); }}
  video {{ width: 100%; border: 2px solid var(--lime); background: #000; border-radius: 4px; }}
  img.cover {{ width: 100%; max-width: 280px; border: 2px solid var(--cream); display: block; margin-top: 12px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid rgba(255,255,255,0.12); vertical-align: top; }}
  th {{ color: var(--lime); font-family: 'PT Mono', Menlo, monospace; font-size: 12px; text-transform: uppercase; }}
  a {{ color: var(--lime); }}
  .badge {{ display: inline-block; background: var(--lime); color: var(--ink); font-family: 'PT Mono', Menlo, monospace; font-size: 12px; font-weight: 700; padding: 2px 6px; margin-right: 4px; }}
  .badge-cream {{ background: var(--cream); }}
  .snippet {{ color: rgba(248,244,240,0.72); font-size: 12px; margin-top: 4px; }}
  .mono-sm {{ font-family: 'PT Mono', Menlo, monospace; font-size: 12px; }}
  .status {{ font-family: 'PT Mono', Menlo, monospace; font-size: 12px; padding: 2px 8px; font-weight: 700; }}
  .status-ok {{ background: var(--lime); color: var(--ink); }}
  .status-warn {{ background: #ffb830; color: var(--ink); }}
  .status-error {{ background: var(--red); color: #fff; }}
  pre {{ white-space: pre-wrap; word-break: break-word; background: #0a0f0d; padding: 12px; border: 1px solid #2b3a34; font-family: 'PT Mono', Menlo, monospace; font-size: 12px; max-height: 360px; overflow: auto; }}
  details summary {{ cursor: pointer; color: var(--lime); font-family: 'PT Mono', Menlo, monospace; margin: 8px 0; }}
  .warn {{ color: var(--red); font-weight: 700; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 16px; }}
  .kpi {{ background: #0a0f0d; border-left: 4px solid var(--lime); padding: 10px 12px; }}
  .kpi .lbl {{ font-family: 'PT Mono', Menlo, monospace; font-size: 11px; color: rgba(248,244,240,0.65); text-transform: uppercase; }}
  .kpi .val {{ font-family: 'DIN Condensed', Impact, sans-serif; font-size: 28px; color: var(--cream); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <span class="tag-lime">TRACE REPORT</span>
    <span class="tag-ink">RUN {esc(self.run_id)}</span>
    <span class="tag-ink">STATUS: {esc(self.manifest['status'].upper())}</span>
  </header>
  <h1>{esc(self.topic)}</h1>
  <p class="mono-sm">Started: {esc(self.start_wall)} · Total: {esc(str(self.manifest['total_duration_sec']))}s · LLM: {esc(str(script.get('llm_provider','')))} / {esc(str(script.get('llm_model','')))}</p>

  <div class="kpis">
    <div class="kpi"><div class="lbl">Sources Found</div><div class="val">{len(sources)}</div></div>
    <div class="kpi"><div class="lbl">Scenes Built</div><div class="val">{len(scenes)}</div></div>
    <div class="kpi"><div class="lbl">Cited Scenes</div><div class="val">{audit.get('cited_scenes', 0)}/{len(scenes)}</div></div>
    <div class="kpi"><div class="lbl">Voice Duration</div><div class="val">{voice.get('duration_sec', '—')}s</div></div>
    <div class="kpi"><div class="lbl">Music Cut</div><div class="val">{audio.get('cut_start_sec', '—')}s–{audio.get('cut_end_sec', '—')}s</div></div>
    <div class="kpi"><div class="lbl">Frames Rendered</div><div class="val">{render.get('frame_count', '—')}</div></div>
  </div>

  {warnings_html}

  <div class="grid-top">
    <section class="card">
      <h2>Final Reel</h2>
      {'<video controls src="final_reel.mp4"></video>' if video_exists else '<p>No video file generated.</p>'}
      {'<img class="cover" src="cover.png" alt="Cover">' if cover_exists else ''}
    </section>
    <section class="card">
      <h2>Instagram Caption &amp; Provenance</h2>
      <pre>{esc(caption)}</pre>
      <h2>Music Cut Decision</h2>
      <p class="mono-sm">
        Track: <strong>{esc(str(audio.get('selected_track', '—')))}</strong><br>
        Window: {esc(str(audio.get('cut_start_sec', '—')))}s → {esc(str(audio.get('cut_end_sec', '—')))}s (target {esc(str(audio.get('target_duration_sec', '—')))}s)<br>
        Reason: {esc(str(audio.get('selection_reason', '—')))}<br>
        Voice Ducking: {esc(str(audio.get('music_volume_under_voice', '—')))} under speech / {esc(str(audio.get('music_volume_intro_outro', '—')))} open
      </p>
      <p><a href="05_scenes.html" target="_blank">Open interactive 05_scenes.html blueprint →</a></p>
    </section>
  </div>

  <section class="card">
    <h2>1. Research Sources (Wikipedia &amp; News)</h2>
    <table>
      <thead><tr><th>ID</th><th>Provider</th><th>Title &amp; Snippet</th><th>Date</th></tr></thead>
      <tbody>{source_rows}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>2. Scene Plan &amp; Citation Audit</h2>
    <p class="mono-sm">Valid citation IDs: {esc(', '.join(audit.get('valid_ids_used', []))) or 'none'} · Invalid removed: {esc(', '.join(audit.get('invalid_ids_removed', []))) or 'none'}</p>
    <table>
      <thead><tr><th>#</th><th>Role / Stamp</th><th>Narration</th><th>Bottom Pill</th><th>Sources</th></tr></thead>
      <tbody>{scene_rows}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>3. Stage Execution Log</h2>
    <table>
      <thead><tr><th>Stage</th><th>Status</th><th>Duration</th><th>Details</th></tr></thead>
      <tbody>{stage_rows}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>4. Artifact Checksums (SHA-256)</h2>
    <table>
      <thead><tr><th>Key</th><th>File</th><th>Size</th><th>SHA-256</th></tr></thead>
      <tbody>{artifact_rows}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>5. Raw LLM Trace</h2>
    <details><summary>Inspect Prompt Sent to LLM</summary><pre>{esc(str(script.get('prompt', '')))}</pre></details>
    <details><summary>Inspect Raw LLM Response</summary><pre>{esc(str(script.get('raw_response', '')))}</pre></details>
  </section>
</div>
</body>
</html>
"""
        self.write_text("trace.html", doc, artifact_key="trace_html")
