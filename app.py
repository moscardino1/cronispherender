import os
import subprocess
import threading
import time
from flask import Flask
from flask import jsonify
from flask import request
import requests
from flask import send_from_directory
from dotenv import load_dotenv
from tools.runtime_secrets import materialize_session_secrets

load_dotenv()

app = Flask(__name__)


def _is_render() -> bool:
    return os.environ.get("RENDER") == "true"

@app.route('/')
def home():
    return "<h1>🤖 Cronisphere Bot is Online</h1><p>Telegram Orchestrator is running in the background.</p>"

@app.route('/health')
def health():
    return jsonify({"ok": True})

@app.route('/media/<path:filename>')
def media(filename):
    expected_secret = os.environ.get("PUBLIC_MEDIA_SECRET") or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected_secret or request.args.get("secret") != expected_secret:
        return jsonify({"ok": False}), 404
    return send_from_directory("output", filename)

@app.route('/telegram/<path:secret>', methods=['POST'])
def telegram_webhook(secret):
    expected_secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected_secret or secret != expected_secret:
        return jsonify({"ok": False}), 404

    from tools.telegram_webhook import handle_telegram_update

    handle_telegram_update(request.get_json(silent=True) or {}, os.environ["TELEGRAM_CHAT_ID"])
    return jsonify({"ok": True})

def configure_telegram_webhook():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
    public_url = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    if not token or not secret or not public_url:
        print("⚠️ Telegram webhook not configured: missing token, secret, or public URL.", flush=True)
        return

    webhook_url = f"{public_url.rstrip('/')}/telegram/{secret}"
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/setWebhook",
            json={"url": webhook_url, "drop_pending_updates": False},
            timeout=(5, 15),
        )
        print(f"🔗 Telegram webhook setup: {resp.status_code} {resp.text[:200]}", flush=True)
    except Exception as exc:
        print(f"⚠️ Telegram webhook setup failed: {exc}", flush=True)

def configure_telegram_webhook_async():
    def _runner():
        time.sleep(2)
        configure_telegram_webhook()

    threading.Thread(target=_runner, daemon=True).start()


def validate_render_env() -> None:
    if not _is_render():
        return

    required = [
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "TELEGRAM_WEBHOOK_SECRET",
        "PUBLIC_MEDIA_SECRET",
        "IG_PUBLISH_MODE",
        "IG_GRAPH_ACCESS_TOKEN",
        "IG_GRAPH_USER_ID",
        "IMAGE_PROVIDER",
        "IMAGE_MODE",
        "PEXELS_API_KEY",
    ]

    missing = [name for name in required if not os.environ.get(name)]
    if not (os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENROUTERKEY")):
        missing.append("OPENROUTER_API_KEY or OPENROUTERKEY")

    if missing:
        print(f"⚠️ Missing Render env vars: {', '.join(missing)}", flush=True)
    else:
        print("✅ Render env check passed.", flush=True)

if __name__ == "__main__":
    materialize_session_secrets()
    validate_render_env()

    telegram_mode = os.environ.get("TELEGRAM_MODE", "polling").lower()
    if telegram_mode == "webhook":
        print("🚀 Starting Telegram Webhook Orchestrator...", flush=True)
        configure_telegram_webhook_async()
    else:
        print("🚀 Starting Telegram Polling Orchestrator...", flush=True)
        subprocess.Popen(["python3", "-u", "telegram_launcher.py"])
    
    # Start the web server. Render provides PORT automatically.
    port = int(os.environ.get("PORT", 7860))
    print(f"🌐 Starting Web Server on port {port}...", flush=True)
    app.run(host='0.0.0.0', port=port, threaded=True)
