#!/usr/bin/env python3
"""
Cronisphere Automated & Fully Traceable Tech/AI Reel Pipeline (100% Free).

Usage:
  python3 make_reel.py "bitcoin cryptography hack"
  python3 make_reel.py "how transformers attention works" --llm ollama --model qwen3:8b
  python3 make_reel.py "zero day kernel exploit" --llm openrouter --track track_2.mp3
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pipeline.audio_mix import mix_audio
from pipeline.renderer_html import build_scenes_html
from pipeline.research import research_topic
from pipeline.script_gen import generate_script
from pipeline.trace import RunTrace
from pipeline.tts import synthesize_voiceover

ROOT = Path(__file__).resolve().parent


def load_brand(config_path: Path) -> dict[str, Any]:
    return json.loads(config_path.read_text(encoding="utf-8"))


def build_caption(script_data: dict[str, Any], research: dict[str, Any]) -> str:
    plan = script_data["plan"]
    cap = str(plan.get("caption", "")).strip()
    tags = " ".join(plan.get("hashtags", ["#tech", "#ai", "#explained"]))
    used_ids = set(script_data.get("citation_audit", {}).get("valid_ids_used", []))
    cited_lines = []
    for s in research.get("sources", []):
        if s.get("id") in used_ids or not used_ids:
            cited_lines.append(f"- [{s['id']}] {s['title']} ({s['provider']}): {s['url']}")
            if len(cited_lines) >= 5:
                break
    sources_block = "\n".join(cited_lines)
    return f"{cap}\n\n{tags}\n\nSources:\n{sources_block}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a traceable Cronisphere x @costruttore.spiega Tech/AI Reel.")
    parser.add_argument("topic", help="Topic to research and turn into a 9:16 animated Reel (e.g. 'bitcoin cryptography hack')")
    parser.add_argument("--llm", choices=["ollama", "openrouter"], default=None, help="LLM provider (default from brand.json: ollama)")
    parser.add_argument("--model", default=None, help="Override LLM model name (e.g. llama3.1:latest or qwen3:8b)")
    parser.add_argument("--track", default=None, help="Music track filename in assets/music (default: auto)")
    parser.add_argument("--voice", default=None, help="Override edge-tts voice")
    parser.add_argument("--handle", default=None, help="Override Instagram handle watermark")
    parser.add_argument("--brand", default=None, help="Override brand name chip")
    parser.add_argument("--fps", type=int, default=None, help="Override render FPS (default: 30)")
    parser.add_argument("--no-sfx", action="store_true", help="Disable subtle transition SFX")
    parser.add_argument("--no-embed-cover", action="store_true", help="Do not embed cover.png as frame 0 of final_reel.mp4")
    parser.add_argument("--cover-duration", type=float, default=None, help="Seconds to show embedded cover at frame 0 (default from brand.json: 0.1)")
    parser.add_argument("--skip-render", action="store_true", help="Stop after building 05_scenes.html & audio_mix.wav")
    parser.add_argument("--reuse-from", default=None, help="Reuse 01_research.json and 02_script.json from an existing run dir/id")
    args = parser.parse_args()

    brand = load_brand(ROOT / "config" / "brand.json")
    if args.handle:
        brand["handle"] = args.handle
    if args.brand:
        brand["brand_name"] = args.brand
    if args.fps:
        brand["video"]["fps"] = args.fps

    llm_provider = args.llm or brand["llm"]["default_provider"]
    llm_model = args.model or (
        brand["llm"]["ollama_model"] if llm_provider == "ollama" else brand["llm"]["openrouter_model"]
    )
    track_arg = args.track or brand["audio"]["default_track"]
    voice = args.voice or brand["tts"]["voice"]
    embed_cover = (not args.no_embed_cover) and bool(brand["video"].get("embed_cover", True))
    cover_duration_sec = 0.0 if not embed_cover else (
        args.cover_duration if args.cover_duration is not None else float(brand["video"].get("cover_duration_sec", 0.1))
    )

    trace = RunTrace(
        runs_root=ROOT / "runs",
        topic=args.topic,
        cli_args={
            "topic": args.topic,
            "llm": llm_provider,
            "model": llm_model,
            "track": track_arg,
            "voice": voice,
            "fps": brand["video"]["fps"],
            "enable_sfx": not args.no_sfx and brand["audio"]["enable_sfx"],
            "embed_cover": embed_cover,
            "cover_duration_sec": cover_duration_sec,
        },
    )
    print(f"\n=== TRACEABLE RUN: {trace.run_id} ===")
    print(f"Output dir: {trace.run_dir}\n")

    try:
        # 1) Research (Wikipedia + Google News RSS + Hacker News)
        reuse_dir = None
        if args.reuse_from:
            cand = Path(args.reuse_from)
            reuse_dir = cand if cand.exists() else (ROOT / "runs" / args.reuse_from)
            if not reuse_dir.exists():
                raise FileNotFoundError(f"--reuse-from directory not found: {args.reuse_from}")

        if reuse_dir and (reuse_dir / "01_research.json").exists():
            trace.start_stage("01_research", f"Reusing cached research from {reuse_dir.name}")
            research = json.loads((reuse_dir / "01_research.json").read_text(encoding="utf-8"))
            trace.write_json("01_research.json", research, artifact_key="research_json")
            trace.end_stage("ok", {"sources": research["source_count"], "reused_from": reuse_dir.name})
        else:
            trace.start_stage("01_research", f"Fetching Wikipedia & news sources for '{args.topic}'")
            research = research_topic(args.topic)
            trace.write_json("01_research.json", research, artifact_key="research_json")
            if research["source_count"] == 0:
                trace.warn("No external sources returned; LLM will rely on general engineering fundamentals.")
            trace.end_stage(
                "ok" if research["source_count"] > 0 else "warn",
                {"sources": research["source_count"], "providers": [p["provider"] + ":" + p["status"] for p in research["providers"]]},
            )

        # 2) Script + Cutaway Blueprint Plan (Ollama local / OpenRouter)
        if reuse_dir and (reuse_dir / "02_script.json").exists():
            trace.start_stage("02_script", f"Reusing script from {reuse_dir.name}")
            script_data = json.loads((reuse_dir / "02_script.json").read_text(encoding="utf-8"))
            trace.write_json("02_script.json", script_data, artifact_key="script_json")
            audit = script_data["citation_audit"]
            trace.end_stage(
                "ok",
                {
                    "archetype": script_data["plan"]["archetype"],
                    "words": script_data["word_count"],
                    "cited_scenes": f"{audit['cited_scenes']}/{audit['total_scenes']}",
                    "reused_from": reuse_dir.name,
                },
            )
        else:
            trace.start_stage("02_script", f"Generating grounded script & cutaway plan via {llm_provider}/{llm_model}")
            script_data = generate_script(
                topic=args.topic,
                research=research,
                provider=llm_provider,
                model=llm_model,
                ollama_url=brand["llm"]["ollama_url"],
            )
            trace.write_json("02_script.json", script_data, artifact_key="script_json")
            audit = script_data["citation_audit"]
            if audit["uncited_scenes"]:
                trace.warn(f"Scenes without valid source citations: {audit['uncited_scenes']}")
            if audit["invalid_ids_removed"]:
                trace.warn(f"Removed hallucinated source IDs: {audit['invalid_ids_removed']}")
            trace.end_stage(
                "ok",
                {
                    "archetype": script_data["plan"]["archetype"],
                    "words": script_data["word_count"],
                    "cited_scenes": f"{audit['cited_scenes']}/{audit['total_scenes']}",
                },
            )

        # Write copy-ready Instagram caption with sources
        caption_txt = build_caption(script_data, research)
        trace.write_text("caption.txt", caption_txt, artifact_key="caption_txt")

        # 3) Neural TTS Voiceover + exact WordBoundary timestamps
        trace.start_stage("03_voiceover", f"Synthesizing neural narration via edge-tts ({voice})")
        voice_mp3 = trace.path("voiceover.mp3")
        voice_meta = synthesize_voiceover(
            scenes=script_data["plan"]["scenes"],
            out_mp3=voice_mp3,
            voice=voice,
            fallback_voice=brand["tts"]["fallback_voice"],
            rate=brand["tts"]["rate"],
            pitch=brand["tts"]["pitch"],
        )
        trace.write_json("03_voiceover.json", voice_meta, artifact_key="voiceover_json")
        trace.record_artifact("voiceover_mp3", voice_mp3, {"duration_sec": voice_meta["duration_sec"]})
        trace.end_stage(
            "ok",
            {
                "voice": voice_meta["voice"],
                "duration_sec": voice_meta["duration_sec"],
                "word_events": voice_meta["word_boundary_events"],
            },
        )

        # 4) Smart Music Cutting & Audio Mix
        trace.start_stage("04_audio_mix", "Cutting user music track, ducking under narration & normalizing (-14 LUFS)")
        audio_wav = trace.path("audio_mix.wav")
        audio_meta = mix_audio(
            voice_mp3=voice_mp3,
            voice_meta=voice_meta,
            music_dir=ROOT / brand["audio"]["music_dir"],
            out_wav=audio_wav,
            selected_track_arg=track_arg,
            music_under_voice=brand["audio"]["music_volume_under_voice"],
            music_intro_outro=brand["audio"]["music_volume_intro_outro"],
            enable_sfx=(not args.no_sfx and brand["audio"]["enable_sfx"]),
            sfx_volume=brand["audio"]["sfx_volume"],
            target_lufs=brand["audio"]["target_lufs"],
        )
        trace.write_json("04_audio_mix.json", audio_meta, artifact_key="audio_mix_json")
        trace.record_artifact("audio_mix_wav", audio_wav, {"duration_sec": audio_meta["target_duration_sec"]})
        trace.end_stage(
            "ok",
            {
                "track": audio_meta["selected_track"],
                "cut_window": f"{audio_meta['cut_start_sec']}s-{audio_meta['cut_end_sec']}s",
                "sfx_count": len(audio_meta["sfx_events"]),
            },
        )

        # 5) Self-contained animated HTML/SVG scene blueprint
        trace.start_stage("05_scenes_html", "Generating self-contained 1080x1920 cutaway HTML animation")
        scenes_html = build_scenes_html(brand, script_data, voice_meta, audio_meta, research)
        html_path = trace.write_text("05_scenes.html", scenes_html, artifact_key="scenes_html")
        trace.end_stage("ok", {"bytes": html_path.stat().st_size})

        # 6) Headless Chrome frame capture -> ffmpeg H.264/AAC MP4 + cover.png
        if not args.skip_render:
            trace.start_stage("06_render", "Capturing frames via headless Google Chrome -> ffmpeg H.264/AAC")
            out_mp4 = trace.path("final_reel.mp4")
            out_cover = trace.path("cover.png")
            render_meta_path = trace.path("06_render.json")
            subprocess.run(
                [
                    "node",
                    str(ROOT / "pipeline" / "capture.mjs"),
                    str(html_path),
                    str(audio_wav),
                    str(out_mp4),
                    str(out_cover),
                    str(brand["video"]["fps"]),
                    str(brand["video"]["width"]),
                    str(brand["video"]["height"]),
                    str(render_meta_path),
                    str(cover_duration_sec),
                ],
                check=True,
            )
            render_meta = json.loads(render_meta_path.read_text(encoding="utf-8"))
            trace.record_artifact("render_json", render_meta_path)
            trace.record_artifact("final_reel_mp4", out_mp4, {"duration_sec": render_meta["duration_sec"]})
            trace.record_artifact("cover_png", out_cover)
            trace.end_stage(
                "ok",
                {
                    "frames": render_meta["frame_count"],
                    "render_sec": render_meta["render_elapsed_sec"],
                    "video_bytes": out_mp4.stat().st_size,
                },
            )

        manifest_path = trace.finish("ok")
        print(f"\n=== DONE ===")
        print(f"Video : {trace.path('final_reel.mp4')}")
        print(f"Cover : {trace.path('cover.png')}")
        print(f"Trace : {trace.path('trace.html')}")
        print(f"Index : {manifest_path}\n")
        return 0
    except Exception as exc:
        trace.warn(f"Fatal error: {exc}")
        if trace._active_stage:
            trace.end_stage("error", {"error": str(exc)})
        trace.finish("error")
        raise


if __name__ == "__main__":
    sys.exit(main())
