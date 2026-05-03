import os
import time
import requests
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from tools.network_diag import telegram_network_diagnostics

# Create a robust session with retries
session = requests.Session()
retries = Retry(total=2, connect=2, read=2, backoff_factor=0.5, status_forcelist=[500, 502, 503, 504])
session.mount('https://', HTTPAdapter(max_retries=retries))

load_dotenv()

console = Console()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ALLOWED_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
API_URL = f"https://api.telegram.org/bot{TOKEN}"

print(f"TOKEN loaded: {'YES' if TOKEN else 'NO - CHECK SECRET'}", flush=True)
print(f"CHAT_ID loaded: {'YES' if ALLOWED_CHAT_ID else 'NO - CHECK SECRET'}", flush=True)
print(f"CHAT_ID value: '{ALLOWED_CHAT_ID}'", flush=True)  # shows spaces/typos

# Conversation States
STATE_IDLE = "IDLE"
STATE_WAITING_TOPIC = "WAITING_TOPIC"
STATE_CONFIRMING_TOPIC = "CONFIRMING_TOPIC"
STATE_SELECTING_ENGINE = "SELECTING_ENGINE"
STATE_PROCESSING = "PROCESSING"

user_state = {"state": STATE_IDLE, "topic": None, "engine": None, "last_dir": None}

def log_to_file(text):
    """Logs text with a timestamp to cronisphere.log and prints to stdout for Docker."""
    timestamp = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
    clean_text = text.replace("[bold]", "").replace("[/bold]", "").replace("[dim]", "").replace("[/dim]", "")
    
    # 1. Write to file
    with open("cronisphere.log", "a") as f:
        f.write(f"{timestamp} {clean_text}\n")
    
    # 2. Print to stdout for Docker/Console
    print(f"{timestamp} {clean_text}", flush=True)

def send_message(chat_id, text):
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    try:
        resp = session.post(f"{API_URL}/sendMessage", json=payload, timeout=15)
        if resp.status_code != 200:
            log_to_file(f"⚠️ Telegram sendMessage error: {resp.status_code} - {resp.text}")
    except Exception as e:
        log_to_file(f"❌ Telegram sendMessage connection error: {e}")

def send_photo(chat_id, photo_path, caption=None):
    try:
        with open(photo_path, "rb") as photo:
            resp = session.post(
                f"{API_URL}/sendPhoto",
                data={"chat_id": chat_id, "caption": caption},
                files={"photo": photo},
                timeout=30,
            )
            if resp.status_code != 200:
                log_to_file(f"⚠️ Telegram sendPhoto error: {resp.status_code} - {resp.text}")
    except Exception as e:
        log_to_file(f"❌ Telegram sendPhoto connection error: {e}")

def get_updates(offset=None):
    params = {"timeout": 30}
    if offset is not None:
        params["offset"] = offset
    try:
        print(f"🔍 Checking Telegram (offset={offset})...", flush=True)
        resp = session.get(f"{API_URL}/getUpdates", params=params, timeout=35)
        if resp.status_code != 200:
            log_to_file(f"⚠️ Telegram API Error: {resp.status_code} - {resp.text}")
            return []
        updates = resp.json().get("result", [])
        if updates:
            log_to_file(f"📨 Received {len(updates)} Telegram update(s)")
        return updates
    except Exception as e:
        log_to_file(f"❌ Connection Error: {e}")
        return []

def run_publish_step(output_dir, chat_id, offset):
    """Runs main.py REPOST in a non-blocking way to allow /stop."""
    global current_process
    if not output_dir:
        send_message(chat_id, "❌ Errore: Cartella non trovata.")
        return False, offset
        
    send_message(chat_id, "📱 <b>Pubblicazione in corso...</b>")
    
    # SMART HEADLESS: If in Docker, we MUST use --headless. If on Mac, we keep it visible.
    cmd = ["python3", "-u", "main.py", "REPOST", "--publish-dir", output_dir]
    if os.path.exists("/.dockerenv"):
        cmd.append("--headless")
        log_to_file("Docker detected: forcing --headless mode for publishing.")

    current_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    
    # Non-blocking log reading
    import fcntl
    fd = current_process.stdout.fileno()
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)

    while current_process.poll() is None:
        try:
            while True:
                line = current_process.stdout.readline()
                if not line: break
                log_to_file(line.strip())
        except Exception: pass

        # Listen for /stop
        check_url = f"{API_URL}/getUpdates?offset={offset}&timeout=0"
        try:
            r = session.get(check_url, timeout=0.1).json().get("result", [])
            for u in r:
                offset = u["update_id"] + 1
                if u.get("message", {}).get("text", "").strip() == "/stop":
                    current_process.terminate()
                    send_message(chat_id, "🛑 Pubblicazione interrotta.")
                    return False, offset
        except Exception: pass
        time.sleep(0.5)

    send_message(chat_id, "✨ <b>Post pubblicato con successo!</b>")
    return True, offset

def run_cronisphere_step(topic, engine_flag, chat_id, offset):
    """Runs main.py and stays alive until approval or stop."""
    global current_process
    send_message(chat_id, "🔍 <b>Analisi in corso...</b>")
    start_time = time.time()
    log_to_file(f"--- STARTING NEW RUN: {topic} ---")
    
    cmd = ["python3", "-u", "main.py", topic, "--no-post", "--headless"]
    if engine_flag == "--OR": cmd.append("--OR")

    current_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    
    import fcntl
    fd = current_process.stdout.fileno()
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)

    slides_sent = False
    approval_received = None # 'y' or 'n'

    # LOOP FOREVER until we have an explicit approval/rejection OR process fails
    while True:
        is_running = current_process.poll() is None

        # 1. Drain logs while running
        if is_running:
            try:
                while True:
                    line = current_process.stdout.readline()
                    if not line: break
                    log_to_file(line.strip())
            except Exception: pass

        # 2. Watch for slides (Eager)
        if not slides_sent:
            output_base = Path("output")
            if output_base.exists():
                new_dirs = [d for d in output_base.iterdir() if d.is_dir() and d.stat().st_mtime >= start_time]
                if new_dirs:
                    latest = sorted(new_dirs, key=lambda x: x.stat().st_mtime, reverse=True)[0]
                    if (latest / "slide_3.png").exists():
                        time.sleep(1)
                        user_state["last_dir"] = str(latest.resolve())
                        for i in range(1, 4):
                            p = latest / f"slide_{i}.png"
                            send_photo(chat_id, str(p))
                        cap_p = latest / "caption.txt"
                        if cap_p.exists():
                            send_message(chat_id, f"<b>Anteprima Post:</b>\n\n{cap_p.read_text()}")
                        send_message(chat_id, "Ti piace? Scrivi <b>'Y'</b> per pubblicare o <b>'N'</b> per annullare.")
                        slides_sent = True

        # 3. Listen for commands
        check_url = f"{API_URL}/getUpdates?offset={offset}&timeout=0"
        try:
            r = session.get(check_url, timeout=0.2).json().get("result", [])
            for u in r:
                offset = u["update_id"] + 1
                txt = u.get("message", {}).get("text", "").lower().replace("'","").replace('"',"").strip()
                if txt == "/stop":
                    if is_running: current_process.terminate()
                    send_message(chat_id, "🛑 Sessione chiusa.")
                    return False, offset
                if slides_sent and txt in ["y", "n", "si", "no", "ok"]:
                    approval_received = "y" if txt in ["y", "si", "ok"] else "n"
                    # Exit loop once we have approval/rejection
                    break
            if approval_received: break
        except Exception: pass
        
        # 4. Exit if process died without ever producing slides
        if not is_running and not slides_sent:
            # Check for error in logs
            send_message(chat_id, "⚠️ Errore durante la generazione. Controlla cronisphere.log")
            return False, offset
            
        time.sleep(0.5)

    log_to_file(f"--- GENERATION DONE. Approval: {approval_received} ---")
    
    if approval_received == "y":
        success, offset = run_publish_step(user_state["last_dir"], chat_id, offset)
    elif approval_received == "n":
        send_message(chat_id, "Annullato.")
    
    return True, offset

def main():
    if not TOKEN or not ALLOWED_CHAT_ID:
        console.print("[red]❌ Configurazione mancante in .env[/red]")
        return
        
    # ⏳ WARM-UP: Give the network a few seconds to wake up in Docker
    log_to_file("⏳ Bot warming up (5s)...")
    time.sleep(5)

    # 🕵️ IDENTITY CHECK
    try:
        telegram_network_diagnostics(log_to_file)
        log_to_file("🔌 Checking Telegram getMe...")
        resp = session.get(f"{API_URL}/getMe", timeout=(5, 10))
        if resp.status_code != 200:
            log_to_file(f"❌ Telegram getMe error: {resp.status_code} - {resp.text}")
            return
        me = resp.json().get("result", {})
        log_to_file(f"🤖 Bot Identificato: @{me.get('username')} (ID: {me.get('id')})")
    except Exception as e:
        log_to_file(f"❌ Errore identificazione bot: {e}")
        return

    # 🚨 CLEAR WEBHOOK
    try:
        resp = session.get(f"{API_URL}/deleteWebhook", timeout=10)
        if resp.status_code == 200:
            log_to_file("🌐 Webhook cleared.")
        else:
            log_to_file(f"⚠️ deleteWebhook error: {resp.status_code} - {resp.text}")
    except Exception as e:
        log_to_file(f"⚠️ deleteWebhook connection error: {e}")

    console.print("[bold cyan]🤖 Cronisphere Persistent Bot Online[/bold cyan]\n")
    offset = None
    log_to_file("✅ Telegram polling started. Send /start to begin.")
    
    while True:
        updates = get_updates(offset)
        for update in updates:
            offset = update["update_id"] + 1
            msg = update.get("message")
            if not msg or str(msg["chat"]["id"]) != ALLOWED_CHAT_ID:
                print(f"⚠️ Dropped message from chat_id={msg['chat']['id'] if msg else 'None'}, expected={ALLOWED_CHAT_ID}", flush=True)
                continue            
            text = msg.get("text", "").strip()
            if text == "/start":
                send_message(ALLOWED_CHAT_ID, "Ciao! 👋 Topic di oggi?")
                user_state["state"] = STATE_WAITING_TOPIC
                continue
            elif text == "/stop":
                os._exit(0)
            
            curr = user_state["state"]
            if curr == STATE_IDLE or curr == STATE_WAITING_TOPIC:
                user_state["topic"] = text
                send_message(ALLOWED_CHAT_ID, f"Analisi su: <b>{text}</b>. Confermi? (ok)")
                user_state["state"] = STATE_CONFIRMING_TOPIC
            elif curr == STATE_CONFIRMING_TOPIC and text.lower() == "ok":
                send_message(ALLOWED_CHAT_ID, "Motore?\n1. Locale / 2. Cloud")
                user_state["state"] = STATE_SELECTING_ENGINE
            elif curr == STATE_SELECTING_ENGINE:
                engine = "--OR" if "2" in text or "cloud" in text.lower() else "--no-OR"
                user_state["state"] = STATE_PROCESSING
                success, offset = run_cronisphere_step(user_state["topic"], engine, ALLOWED_CHAT_ID, offset)
                user_state["state"] = STATE_IDLE

        time.sleep(1)

if __name__ == "__main__":
    main()
