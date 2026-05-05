from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from telegram_launcher import log_to_file, send_message, send_photo

STATE_IDLE = "IDLE"
STATE_WAITING_TOPIC = "WAITING_TOPIC"
STATE_CONFIRMING_TOPIC = "CONFIRMING_TOPIC"
STATE_SELECTING_ENGINE = "SELECTING_ENGINE"
STATE_GENERATING = "GENERATING"
STATE_WAITING_APPROVAL = "WAITING_APPROVAL"
STATE_PUBLISHING = "PUBLISHING"

state = {
    "state": STATE_IDLE,
    "topic": None,
    "engine": None,
    "last_dir": None,
    "process": None,
}


def _is_render() -> bool:
    return os.environ.get("RENDER") == "true"


def handle_telegram_update(update: dict, allowed_chat_id: str) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return

    chat_id = str(msg.get("chat", {}).get("id"))
    if chat_id != allowed_chat_id:
        log_to_file(f"⚠️ Dropped webhook message from chat_id={chat_id}, expected={allowed_chat_id}")
        return

    text = msg.get("text", "").strip()
    if not text:
        return

    if text == "/start":
        state["state"] = STATE_WAITING_TOPIC
        state["topic"] = None
        state["engine"] = None
        state["last_dir"] = None
        send_message(allowed_chat_id, "Ciao! Topic di oggi?")
        return

    if text == "/stop":
        process = state.get("process")
        if process and process.poll() is None:
            process.terminate()
        state.update({"state": STATE_IDLE, "topic": None, "engine": None, "process": None})
        send_message(allowed_chat_id, "Sessione chiusa.")
        return

    current = state["state"]
    if current in (STATE_IDLE, STATE_WAITING_TOPIC):
        state["topic"] = text
        state["last_dir"] = None
        state["state"] = STATE_CONFIRMING_TOPIC
        send_message(allowed_chat_id, f"Analisi su: <b>{text}</b>. Confermi? (ok)")
    elif current == STATE_CONFIRMING_TOPIC and text.lower() == "ok":
        if _is_render():
            _start_generation("--OR", allowed_chat_id)
        else:
            state["state"] = STATE_SELECTING_ENGINE
            send_message(allowed_chat_id, "Motore?\n1. Locale / 2. Cloud")
    elif current == STATE_SELECTING_ENGINE:
        engine = "--OR" if "2" in text or "cloud" in text.lower() else "--no-OR"
        if _is_render() and engine != "--OR":
            engine = "--OR"
            send_message(allowed_chat_id, "Su Render uso automaticamente il motore Cloud.")
        _start_generation(engine, allowed_chat_id)
    elif current == STATE_WAITING_APPROVAL:
        normalized = text.lower().replace("'", "").replace('"', "").strip()
        if normalized in ["y", "si", "ok"]:
            state["state"] = STATE_PUBLISHING
            thread = threading.Thread(
                target=_publish_last_preview,
                args=(allowed_chat_id,),
                daemon=True,
            )
            thread.start()
        elif normalized in ["n", "no"]:
            state["state"] = STATE_IDLE
            send_message(allowed_chat_id, "Annullato.")
        else:
            send_message(allowed_chat_id, "Scrivi <b>Y</b> per pubblicare o <b>N</b> per annullare.")
    elif current in (STATE_GENERATING, STATE_PUBLISHING):
        send_message(allowed_chat_id, "Sto ancora lavorando. Usa /stop per interrompere.")


def _start_generation(engine: str, chat_id: str) -> None:
    state["engine"] = engine
    state["last_dir"] = None
    state["state"] = STATE_GENERATING
    thread = threading.Thread(
        target=_generate_preview,
        args=(state["topic"], engine, chat_id),
        daemon=True,
    )
    thread.start()


def _generate_preview(topic: str, engine_flag: str, chat_id: str) -> None:
    send_message(chat_id, "Analisi in corso. Genero copy, immagini e anteprima...")
    start_time = time.time()
    log_to_file(f"--- WEBHOOK RUN START: {topic} ---")

    cmd = [sys.executable, "-u", "main.py", topic, "--no-post", "--headless"]
    if engine_flag == "--OR":
        cmd.append("--OR")

    env = os.environ.copy()
    env.setdefault("IMAGE_MODE", "search")

    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    state["process"] = process
    log_lines: list[str] = []

    try:
        for line in process.stdout:
            clean_line = line.strip()
            log_lines.append(clean_line)
            del log_lines[:-80]
            log_to_file(clean_line)
            _send_preview_if_ready(chat_id, start_time)
    finally:
        return_code = process.wait()
        state["process"] = None

    if state["state"] == STATE_GENERATING:
        if return_code == 0 and _send_preview_if_ready(chat_id, start_time):
            state["state"] = STATE_WAITING_APPROVAL
        else:
            state["state"] = STATE_IDLE
            send_message(chat_id, f"Errore durante la generazione: {_summarize_failure(log_lines)}")


def _send_preview_if_ready(chat_id: str, start_time: float) -> bool:
    if state.get("last_dir"):
        return True

    output_base = Path("output")
    if not output_base.exists():
        return False

    new_dirs = [d for d in output_base.iterdir() if d.is_dir() and d.stat().st_mtime >= start_time]
    if not new_dirs:
        return False

    latest = sorted(new_dirs, key=lambda x: x.stat().st_mtime, reverse=True)[0]
    if not (latest / "slide_3.png").exists():
        return False

    state["last_dir"] = str(latest.resolve())
    for i in range(1, 4):
        send_photo(chat_id, str(latest / f"slide_{i}.png"))

    cap_p = latest / "caption.txt"
    if cap_p.exists():
        send_message(chat_id, f"<b>Anteprima Post:</b>\n\n{cap_p.read_text(encoding='utf-8')}")
    send_message(chat_id, "Anteprima pronta. Scrivi <b>Y</b> per pubblicare o <b>N</b> per annullare.")
    return True


def _publish_last_preview(chat_id: str) -> None:
    output_dir = state.get("last_dir")
    if not output_dir:
        state["state"] = STATE_IDLE
        send_message(chat_id, "Cartella preview non trovata.")
        return

    send_message(chat_id, "Pubblicazione via Instagram Graph API in corso...")
    cmd = [sys.executable, "-u", "main.py", "REPOST", "--publish-dir", output_dir, "--headless"]
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    state["process"] = process
    log_lines: list[str] = []

    try:
        for line in process.stdout:
            clean_line = line.strip()
            log_lines.append(clean_line)
            del log_lines[:-80]
            log_to_file(clean_line)
    finally:
        return_code = process.wait()
        state["process"] = None
        state["state"] = STATE_IDLE

    if return_code == 0:
        send_message(chat_id, "Post pubblicato con successo.")
    else:
        send_message(chat_id, f"Errore durante la pubblicazione: {_summarize_failure(log_lines)}")


def _summarize_failure(lines: list[str]) -> str:
    for line in reversed(lines):
        if "Instagram API error" in line or "Errore:" in line or "error" in line.lower():
            return line[-900:]
    return "controlla i log Render per i dettagli."
