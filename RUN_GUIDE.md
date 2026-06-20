# 🚀 Cronisphere: Guida all'Avvio

Questa guida spiega come lanciare l'agente Cronisphere nelle tre modalità disponibili.

---

## 1. 🖥️ Modalità Terminale (Senza Bot)
*Ideale per test rapidi e debug immediato.*

Lancia l'agente direttamente dal tuo terminale passando il topic come argomento:

```bash
# Esecuzione standard (con Ollama locale)
python main.py "Il futuro dell'IA nel 2026"

# Esecuzione veloce con OpenRouter (Cloud)
python main.py "Bitcoin Halving" --OR

# Solo pubblicazione (se hai già generato le slide in una cartella)
python main.py REPOST --publish-dir output/nome_cartella
```

---

## 2. 📱 Modalità Telegram Bot (Locale)
*Per il controllo remoto dal tuo smartphone con anteprime in tempo reale.*

1. Assicurati che il file `.env` contenga il tuo `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
2. Avvia il launcher:
   ```bash
   python telegram_launcher.py
   ```
3. Scrivi al tuo bot su Telegram per iniziare l'analisi.
4. **Comandi Utili:**
   - `/start`: Saluta e resetta la conversazione.
   - `/stop`: Interrompe immediatamente l'analisi o la pubblicazione.

---

## 3. 📦 Modalità Docker (Cloud-Ready)
*Per l'esecuzione 24/7 o il deployment su server (Oracle Cloud, VPS, ecc.).*

### A. Avvio del Bot
Questa modalità lancia il bot Telegram all'interno di un container Linux isolato.

```bash
docker compose down
```

```bash
# Costruisce l'immagine e avvia il container
docker compose up --build -d
```

### B. Monitoraggio
Per vedere cosa sta "pensando" l'agente dentro il container:

```bash
# Visualizza i log in tempo reale

docker logs -f cronisphere_bot
```

### C. Spegnimento
```bash
docker compose down
```

### manual run
```bash
docker exec -it cronisphere_bot python3 main.py REPOST --publish-dir output/2026-05-01_14-35 --headless
```

---

## 4. Render Dashboard

Su Render:

- `/health` resta il controllo leggero per Render/UptimeRobot.
- `/` mostra solo stato pubblico sicuro.
- `/dashboard?token=<DASHBOARD_SECRET>` mostra quote provider, ultimi post, preview e stato pubblicazione.
- `/api/status?token=<DASHBOARD_SECRET>` restituisce gli stessi dati in JSON.

Imposta `DASHBOARD_SECRET` nelle variabili ambiente di Render e non condividerlo.

---


## 💡 Note Importanti

### 🌐 Visibilità Browser
- **Su Mac (Locale)**: Il browser Chrome si aprirà visibilmente durante la fase di pubblicazione su Instagram.
- **In Docker**: Il browser corre in modalità **Headless** (invisibile) per evitare crash sul server.

### 🎭 Sessione Instagram
Per evitare blocchi, assicurati che la cartella `session/` contenga il file `ig_cookies.json` generato sul tuo Mac prima di spostare tutto sul server Docker.

### 🦙 Ollama
- Se usi Docker e vuoi usare Ollama locale, imposta `OLLAMA_BASE_URL=http://host.docker.internal:11434` nel tuo `.env`.
- Per semplicità in Docker, è consigliato l'uso di **OpenRouter** (`--OR`).
