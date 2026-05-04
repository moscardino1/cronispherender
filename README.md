# 🤖 Cronisphere: AI Instagram News Agent

> *Bruti che seguono virtù e conoscenza*

A fully local Python agentic pipeline that turns a news topic into a published Italian Instagram carousel — no paid APIs, no cloud services, no Meta API.

---

## What it does

1. You type a news topic in the terminal
2. The agent fetches real articles from ANSA, Corriere, Repubblica RSS feeds
3. Ollama (llama3.1:8b running locally) writes 3 Italian slides, a caption, 20 hashtags, and 3 SDXL image prompts
4. SDXL generates 3 editorial-style 1080×1080 images on your M1 GPU (Metal)
5. Pillow composites text overlay + brand bar + logo on each image
6. You see a preview — type `y` to post or `n` to exit
7. Playwright opens Chrome, loads your saved session, and uploads the carousel

---

## Hardware Requirements

| Component | Spec |
|-----------|------|
| **CPU** | Apple M1 (or newer) |
| **RAM** | 16 GB unified memory (minimum) |
| **OS** | macOS 13.0+ (Ventura or newer) |
| **Storage** | ~15 GB free (SDXL models) |

---

## Installation

### 1. Clone / create the project directory
```bash
cd ~/Programming/antigravity/Cronispherenews_ig
```

### 2. Create Python virtual environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Install Playwright browsers
```bash
playwright install chromium
```

### 5. Install and start Ollama
```bash
# Install from https://ollama.com or via Homebrew:
brew install ollama

# Start the server
ollama serve

# Pull the model (in another terminal)
ollama pull llama3.1:8b
```

### 6. Configure your environment
```bash
cp .env.template .env
```
Edit `.env`:
```env
NEWSAPI_KEY=          # Optional — leave blank for RSS-only mode
IG_USERNAME=          # Your Instagram username (for reference)
IMAGE_MODE=sdxl       # or "turbo" for faster generation
```

### Render deploy
This repo is configured for Render as a Docker web service. On Render it uses Telegram webhooks instead of polling, so incoming Telegram messages can wake the free web service.

Use the included `render.yaml` Blueprint or create a new Render Web Service manually:

- Runtime: Docker
- Instance type: Free
- Start command: leave blank; the Dockerfile `CMD` starts `app.py`

Add these in **Environment**:

```env
TELEGRAM_MODE=webhook
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
OPENROUTER_API_KEY=...       # Optional, only for cloud copy generation
OPENROUTER_MODEL=...         # Optional
IMAGE_MODE=search            # Recommended for free cloud deploys
IMAGE_PROVIDER=api
PEXELS_API_KEY=...           # Recommended for image backgrounds
PIXABAY_API_KEY=...          # Optional fallback
TELEGRAM_WEBHOOK_SECRET=...  # Any long random string if not using Blueprint
IG_PUBLISH_MODE=graph
IG_GRAPH_ACCESS_TOKEN=...
IG_GRAPH_USER_ID=...
PUBLIC_MEDIA_SECRET=...      # Any long random string if not using Blueprint
```

Graph API publishing requires an Instagram professional account connected to a Facebook Page and a Meta access token with publishing permissions. The older Playwright browser publisher is still available locally with `IG_PUBLISH_MODE=playwright`.

Do not commit `.env`, `session/*.json`, `output/`, or `cronisphere.log`; they are local/runtime files.

### 7. Save your Instagram session (one-time)
```bash
python setup_instagram.py
```
A Chrome window opens. Log in to Instagram normally. The script saves your cookies to `session/ig_cookies.json` automatically.

---

## Usage

```bash
# Activate venv first
source .venv/bin/activate

# Full run (quality SDXL images, ~8 min)
python main.py "short squeeze GameStop"

# Fast run (sdxl-turbo images, ~2 min)
python main.py "inflazione europea" --fast

# Use OpenRouter for higher quality copy
python main.py "mercati taiwanesi" --OR
```

---

## 📱 Remote Control (Telegram Bot)

You can trigger the entire pipeline and approve posts directly from your phone.

### 1. Bot Setup
1.  Message **@BotFather** on Telegram to create a new bot and get your **API Token**.
2.  Message **@userinfobot** to get your personal **Chat ID**.
3.  Add these to your `.env`:
    ```env
    TELEGRAM_BOT_TOKEN=8723...
    TELEGRAM_CHAT_ID=7991...
    ```

### 2. Launching the Bot
```bash
python telegram_launcher.py
```

### 3. Workflow from Phone
- **Start**: Send `/start` to your bot.
- **Topic**: Send any topic you want to analyze.
- **Confirm**: Reply `ok` to start the generation.
- **Engine**: Choose `1` for Local (Ollama) or `2` for Cloud (OpenRouter).
- **Preview**: Receive the 3 slides and caption on your phone.
- **Approve**: Reply `Y` to publish on Instagram.
- **Panic Stop**: Send `/stop` at any time to kill the process on your computer.

---

## Agent Pipeline

```
START
  │
  ▼
[1. intake]          Detect category + editorial tone from topic
  │
  ▼
[2. fetch_news]      ANSA + Corriere + Repubblica RSS → top 5 articles
  │
  ▼
[3. generate_copy]   Ollama llama3.1:8b → slides + caption + hashtags + SDXL prompts
  │
  ▼
[4. generate_images] SDXL MPS → 3×1080×1080 images → Pillow text overlay + logo
  │                  ← APPROVAL GATE: type y/n →
  ▼
[5. post_instagram]  Playwright: load cookies → carousel upload → publish → screenshot
  │
  ▼
END
```

---

## Output Structure

Each run creates a timestamped folder:
```
output/
└── 2026-04-25_15-30/
    ├── raw_1.png              # Raw SDXL output (slide 1)
    ├── raw_2.png              # Raw SDXL output (slide 2)
    ├── raw_3.png              # Raw SDXL output (slide 3)
    ├── slide_1.png            # Final composited image
    ├── slide_2.png
    ├── slide_3.png
    ├── caption.txt            # Caption + hashtags
    └── posted_confirmation.png  # Screenshot after publish
```

---

## Testing Individual Tools

```bash
# Test RSS fetching
python -m tools.rss_client "inflazione europa"

# Test NewsAPI (requires NEWSAPI_KEY in .env)
python -m tools.newsapi_client "mercati finanziari"

# Test Ollama copy generation
python -m tools.ollama_client "short squeeze GameStop"

# Test image generation (generates 1 image in output/test/)
python -m tools.image_gen --fast

# Test Pillow compositor (generates test slides in output/test/)
python -m tools.compositor
```

---

## Performance on M1 (16 GB)

| Mode | Images | Time | Quality |
|------|--------|------|---------|
| `--fast` (sdxl-turbo) | 3× 1080×1080 | ~2–3 min | Good |
| Default (SDXL base) | 3× 1080×1080 | ~7–10 min | Excellent |

Tips:
- Close memory-heavy apps (Chrome, Xcode) before running SDXL
- SDXL model is cached after first run — subsequent runs are faster to start
- First GPU shader compilation adds ~30s on very first run ever

---

## File Structure

```
Cronispherenews_ig/
├── main.py                  # Entrypoint
├── setup_instagram.py       # Instagram session saver
├── telegram_launcher.py     # Remote control bot
├── requirements.txt
├── .env                     # Your secrets (git-ignored)
├── agent/
│   ├── state.py             # AgentState TypedDict
│   ├── graph.py             # LangGraph pipeline
│   └── nodes/
│       ├── intake.py
│       ├── fetch_news.py
│       ├── generate_copy.py
│       ├── generate_images.py
│       └── post_instagram.py
├── tools/
│   ├── rss_client.py        # ANSA + Corriere + Repubblica
│   ├── newsapi_client.py    # Optional NewsAPI
│   ├── ollama_client.py     # Local model wrapper
│   ├── openrouter_client.py # Cloud model fallback
│   ├── image_gen.py         # SDXL MPS pipeline
│   ├── compositor.py        # Pillow text overlay
│   └── ig_playwright.py     # Session helpers
├── prompts/
│   ├── system_it.txt        # Brand voice prompt
│   ├── copy_template.txt    # Structured copy template
│   └── image_prompt.txt     # SDXL prompt guide
├── templates/
│   └── slide_layout.json    # Design tokens
├── output/                  # Generated content (git-ignored)
├── session/                 # Instagram cookies (git-ignored)
└── assets/
    └── logo.png             # Cronisphere logo
```

---

## Notes on Instagram Automation

⚠️ **Playwright-based Instagram posting is against Meta's ToS.** Use at your own risk on personal/test accounts. This agent uses:
- Saved cookies (not scripted login)
- Random human-mimicking delays
- Real Chrome user agent
- Realistic viewport and locale

Re-run `python setup_instagram.py` if you get "Sessione scaduta" errors.

---

## License

Private use only. Not for distribution.


source .venv/bin/activate
python setup_instagram.py

# Try a fast post first!
python main.py "short squeeze GameStop" --fast

./.venv/bin/python3 main.py "GameStop short squeeze" --OPENROUTERON --no-post
