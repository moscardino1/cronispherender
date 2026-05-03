import os
import subprocess
from flask import Flask
from tools.runtime_secrets import materialize_session_secrets

app = Flask(__name__)

@app.route('/')
def home():
    return "<h1>🤖 Cronisphere Bot is Online</h1><p>Telegram Orchestrator is running in the background.</p>"

if __name__ == "__main__":
    materialize_session_secrets()

    # Start the Telegram Bot in a separate process
    print("🚀 Starting Telegram Orchestrator...", flush=True)
    subprocess.Popen(["python3", "-u", "telegram_launcher.py"])
    
    # Start the Web Server (Required by Hugging Face on port 7860)
    port = int(os.environ.get("PORT", 7860))
    print(f"🌐 Starting Web Server on port {port}...", flush=True)
    app.run(host='0.0.0.0', port=port)
