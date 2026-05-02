"""
tools/image_gen.py
SDXL image generation on Apple M1 via PyTorch MPS backend.
Supports full SDXL (quality) and sdxl-turbo (fast) modes.
Output: 1024×1024 PNG saved to disk.
"""

from __future__ import annotations
import os
import gc
from pathlib import Path
from rich.console import Console

console = Console()

# Model IDs
MODEL_SDXL = "stabilityai/stable-diffusion-xl-base-1.0"
MODEL_TURBO = "stabilityai/sdxl-turbo"

# Negative prompt applied to all generations
NEGATIVE_PROMPT = (
    "blurry, low quality, noise, text, watermark, logo, ugly, distorted, "
    "cartoon, illustration, drawing, oversaturated, bad anatomy"
)

_pipeline = None
_current_mode: str | None = None


def _load_pipeline(fast_mode: bool = False):
    """Load and cache the SDXL pipeline on MPS. Re-loads only if mode changes."""
    global _pipeline, _current_mode
    import torch
    from diffusers import DiffusionPipeline, AutoPipelineForText2Image

    target_mode = "turbo" if fast_mode else "sdxl"
    if _pipeline is not None and _current_mode == target_mode:
        return _pipeline

    # Unload previous pipeline to free memory
    if _pipeline is not None:
        del _pipeline
        gc.collect()
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()

    model_id = MODEL_TURBO if fast_mode else MODEL_SDXL
    console.print(f"   [dim]Caricamento modello: {model_id}[/dim]")
    console.print(f"   [dim]Device: {'MPS (Apple M1)' if torch.backends.mps.is_available() else 'CPU'}[/dim]")

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype = torch.float16  # Memory-efficient on M1

    if fast_mode:
        pipe = AutoPipelineForText2Image.from_pretrained(
            model_id,
            torch_dtype=dtype,
            variant="fp16",
            use_safetensors=True,
        )
    else:
        pipe = DiffusionPipeline.from_pretrained(
            model_id,
            torch_dtype=dtype,
            variant="fp16",
            use_safetensors=True,
        )

    # Memory optimizations critical on 16GB M1
    pipe.enable_attention_slicing()
    try:
        pipe.enable_model_cpu_offload()  # Automatically offloads components to CPU
    except Exception:
        pipe = pipe.to(device)

    _pipeline = pipe
    _current_mode = target_mode
    console.print(f"   [green]✓ Modello caricato ({target_mode.upper()})[/green]")
    return _pipeline


def generate_image(
    prompt: str,
    output_path: str,
    fast_mode: bool = False,
    width: int = 1024,
    height: int = 1024,
) -> str:
    """
    Generate a single image with SDXL and save to disk.

    Args:
        prompt: SDXL text prompt (English, editorial style).
        output_path: Full path to save the PNG.
        fast_mode: True for sdxl-turbo (4 steps), False for full SDXL (30 steps).
        width: Output width in pixels.
        height: Output height in pixels.

    Returns:
        Path to saved image.
    """
    import torch

    pipe = _load_pipeline(fast_mode=fast_mode)

    # ── Inference ─────────────────────────────────────────────────────────────
    # M1 Optimization: sdxl-turbo only needs 1 or 2 steps. 1 is fastest.
    if fast_mode:
        kwargs = dict(
            prompt=prompt,
            num_inference_steps=1,
            guidance_scale=0.0,
            width=width,
            height=height,
        )
    else:
        kwargs = dict(
            prompt=prompt,
            negative_prompt=NEGATIVE_PROMPT,
            num_inference_steps=20, # Slower, better quality
            guidance_scale=7.5,
            width=width,
            height=height,
        )

    # Clear MPS cache to prevent VRAM accumulation
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()

    try:
        with torch.inference_mode():
            result = pipe(**kwargs)
        image = result.images[0]
        
        # Save
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        image.save(output_path, format="PNG", optimize=False)
        return output_path
    except Exception as e:
        console.print(f"[red]❌ Errore generazione immagine: {e}[/red]")
        return ""


# ── CLI test ───────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    prompt = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else (
        "dramatic aerial view of Wall Street stock exchange, cinematic lighting, "
        "editorial photography, 8k, professional"
    )
    fast = "--fast" in sys.argv
    out = "output/test/test_image.png"
    print(f"\nGenerating {'TURBO' if fast else 'SDXL'} image...")
    generate_image(prompt=prompt, output_path=out, fast_mode=fast)
    print(f"Saved: {out}")

    import subprocess, platform
    if platform.system() == "Darwin":
        subprocess.run(["open", out])
