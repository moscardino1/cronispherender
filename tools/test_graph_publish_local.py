from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import requests
from dotenv import load_dotenv

from tools.instagram_graph import _ensure_jpeg, _public_media_url, publish_carousel


def main() -> int:
    parser = argparse.ArgumentParser(description="One-command local Instagram Graph API publish test.")
    parser.add_argument("output_dir", help="Existing output folder, e.g. output/2026-05-04_23-07")
    parser.add_argument("--publish", action="store_true", help="Actually publish to Instagram. Without this, only verifies media URLs.")
    parser.add_argument("--port", type=int, default=10000)
    parser.add_argument("--tunnel", choices=["auto", "ngrok", "cloudflared"], default="auto")
    parser.add_argument("--public-url", help="Use an already-running public HTTPS tunnel URL instead of starting one.")
    args = parser.parse_args()

    load_dotenv(".env", override=True)
    output_dir = Path(args.output_dir).resolve()
    if not output_dir.exists():
        print(f"Output folder not found: {output_dir}")
        return 1

    _require_env(["IG_GRAPH_ACCESS_TOKEN", "IG_GRAPH_USER_ID", "PUBLIC_MEDIA_SECRET"])

    app_proc = _start_app(args.port)
    tunnel_proc = None
    try:
        if args.public_url:
            tunnel_url = args.public_url.rstrip("/")
        else:
            tunnel_url, tunnel_proc = _start_tunnel(args.tunnel, args.port)
        print(f"Using public URL: {tunnel_url}")
        os.environ["PUBLIC_URL"] = tunnel_url
        os.environ.setdefault("IG_PUBLISH_MODE", "graph")

        image_paths = [str(p.resolve()) for p in sorted(output_dir.glob("slide_*.png"))]
        if not image_paths:
            image_paths = [str(p.resolve()) for p in sorted(output_dir.glob("slide_*.jpg"))]
        if not image_paths:
            raise RuntimeError(f"No slide images found in {output_dir}")

        first_jpeg = _ensure_jpeg(image_paths[0])
        media_url = _public_media_url(first_jpeg, str(output_dir))
        _verify_public_media(media_url)

        print(f"Public media URL OK: {media_url}")
        if not args.publish:
            print("Dry run complete. Re-run with --publish to create the Instagram post.")
            return 0

        caption = _read_caption(output_dir)
        result = publish_carousel(image_paths, caption, str(output_dir))
        print(f"Publish result: {result}")
        return 0
    finally:
        if tunnel_proc:
            tunnel_proc.terminate()
        app_proc.terminate()


def _start_app(port: int) -> subprocess.Popen:
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["TELEGRAM_MODE"] = "webhook"
    proc = subprocess.Popen(
        [sys.executable, "-u", "app.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    output_tail: list[str] = []

    def _read_output() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output_tail.append(line.rstrip())
            del output_tail[:-40]

    threading.Thread(target=_read_output, daemon=True).start()

    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Local app exited during startup:\n" + "\n".join(output_tail))
        try:
            resp = requests.get(f"http://127.0.0.1:{port}/health", timeout=1)
            if resp.status_code == 200:
                return proc
        except requests.RequestException:
            time.sleep(0.5)

    raise RuntimeError("Local app did not become healthy:\n" + "\n".join(output_tail))


def _start_tunnel(mode: str, port: int) -> tuple[str, subprocess.Popen]:
    tunnel = _choose_tunnel(mode)
    if tunnel == "ngrok":
        return _start_ngrok(port)
    return _start_cloudflared(port)


def _choose_tunnel(mode: str) -> str:
    if mode != "auto":
        if not shutil.which(mode):
            raise RuntimeError(f"{mode} is not installed or not on PATH")
        return mode

    if shutil.which("ngrok"):
        return "ngrok"
    if shutil.which("cloudflared"):
        return "cloudflared"
    raise RuntimeError("Install ngrok or cloudflared, then re-run this command")


def _start_ngrok(port: int) -> tuple[str, subprocess.Popen]:
    proc = subprocess.Popen(
        ["ngrok", "http", str(port), "--log=stdout"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    output_tail: list[str] = []

    def _read_output() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output_tail.append(line.rstrip())
            del output_tail[:-30]

    threading.Thread(target=_read_output, daemon=True).start()

    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("ngrok exited during startup:\n" + "\n".join(output_tail))
        try:
            resp = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=1)
            tunnels = resp.json().get("tunnels", [])
            for tunnel in tunnels:
                url = tunnel.get("public_url", "")
                if url.startswith("https://"):
                    print(f"ngrok URL: {url}")
                    return url, proc
        except requests.RequestException:
            time.sleep(0.5)

    raise RuntimeError("ngrok did not expose an HTTPS URL:\n" + "\n".join(output_tail))


def _start_cloudflared(port: int) -> tuple[str, subprocess.Popen]:
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    url_holder: list[str] = []
    output_tail: list[str] = []

    def _read_output() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output_tail.append(line.rstrip())
            del output_tail[:-20]
            match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
            if match:
                url_holder.append(match.group(0))

    threading.Thread(target=_read_output, daemon=True).start()

    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("cloudflared exited during startup:\n" + "\n".join(output_tail))
        if url_holder:
            print(f"cloudflared URL: {url_holder[0]}")
            return url_holder[0], proc
        time.sleep(0.5)

    raise RuntimeError("cloudflared did not expose an HTTPS URL:\n" + "\n".join(output_tail))


def _verify_public_media(url: str) -> None:
    last_error: Exception | None = None
    for attempt in range(1, 91):
        try:
            resp = requests.get(url, timeout=(5, 20))
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if "image" not in content_type:
                raise RuntimeError(f"Media URL did not return an image. content-type={content_type}")
            return
        except Exception as exc:
            last_error = exc
            if attempt == 1 or attempt % 10 == 0:
                print(f"Waiting for public media URL ({attempt}/90): {exc}")
            time.sleep(1)

    raise RuntimeError(f"Public media URL never became reachable: {last_error}")


def _read_caption(output_dir: Path) -> str:
    caption_file = output_dir / "caption.txt"
    if caption_file.exists():
        return caption_file.read_text(encoding="utf-8")[:2200]
    return "Cronisphere"


def _require_env(names: list[str]) -> None:
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Missing required env vars in .env: {', '.join(missing)}")


if __name__ == "__main__":
    raise SystemExit(main())
