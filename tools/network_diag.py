from __future__ import annotations

import socket
import time

import requests


def telegram_network_diagnostics(log) -> None:
    """Log non-secret network checks for the Telegram API host."""
    host = "api.telegram.org"

    try:
        start = time.monotonic()
        addresses = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        elapsed = time.monotonic() - start
        ips = sorted({addr[4][0] for addr in addresses})
        log(f"🌐 DNS {host}: {', '.join(ips[:4])} ({elapsed:.2f}s)")
    except Exception as exc:
        log(f"❌ DNS {host} failed: {exc}")
        return

    try:
        start = time.monotonic()
        with socket.create_connection((host, 443), timeout=5):
            pass
        elapsed = time.monotonic() - start
        log(f"✅ TCP {host}:443 connected ({elapsed:.2f}s)")
    except Exception as exc:
        log(f"❌ TCP {host}:443 failed: {exc}")
        return

    try:
        start = time.monotonic()
        resp = requests.get(f"https://{host}", timeout=(5, 10))
        elapsed = time.monotonic() - start
        log(f"✅ HTTPS {host}: status={resp.status_code} ({elapsed:.2f}s)")
    except Exception as exc:
        log(f"❌ HTTPS {host} failed: {exc}")

    try:
        start = time.monotonic()
        resp = requests.get("https://huggingface.co", timeout=(5, 10))
        elapsed = time.monotonic() - start
        log(f"✅ HTTPS huggingface.co: status={resp.status_code} ({elapsed:.2f}s)")
    except Exception as exc:
        log(f"❌ HTTPS huggingface.co failed: {exc}")
