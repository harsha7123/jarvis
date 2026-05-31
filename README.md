# 🎙️ Meeting Copilot

A private, local-first **real-time meeting copilot** for your video calls. It sees your shared screen, listens to both sides of the conversation, answers questions you type in a side panel (the other party never sees it), and generates a downloadable PDF meeting record when you're done.

Everything runs **on your own machine**. Audio is transcribed locally with Whisper — it never leaves your computer. Only the questions you explicitly ask are sent to an LLM.

> ⚠️ **Consent matters.** This captures the other participant's audio. Tell people you use an AI notetaker before you do — it's standard practice and keeps you on the right side of recording-consent laws.

---

## What it does

- **🖥️ Screen vision** — captures your screen on demand and answers questions about what's on it
- **🎧 Dual transcription** — captures *both* the call audio (labeled `Client`) and your mic (labeled `Me`) via Whisper, fully local
- **💬 Private chat panel** — type a question, get an answer using your screen + recent transcript as context
- **📝 PDF meeting record** — one click generates a detailed, downloadable meeting summary (executive summary, decisions, action items, follow-ups)

## Architecture

```
┌──────────────────────────────────┐
│  Electron desktop app (the panel) │  ← screen capture + chat UI
└───────────┬──────────────────────┘
            │ HTTP / WebSocket (localhost)
   ┌────────┴─────────┐
   ▼                  ▼
FastAPI backend    Whisper transcriber
(LLM + PDF)        (local, dual-stream audio)
   │
   ▼
Google Gemini  (only your typed questions + transcript)
```

Three local processes: the Electron app, the FastAPI backend (`api_gemini.py`), and the transcription service (`transcribe.py`).

---

## Requirements

- **Windows 10/11** (audio capture uses WASAPI loopback — see [Platform notes](#platform-notes))
- **Python 3.10+**
- **Node.js 18+**
- A **free Google Gemini API key** → [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
- *(Optional)* an NVIDIA GPU for faster transcription — CPU works fine too

## Setup

### 1. Clone
```bash
git clone https://github.com/YOUR_USERNAME/meeting-copilot.git
cd meeting-copilot
```

### 2. Backend + transcription (Python)
```bash
cd server
python -m venv venv
# Windows (Git Bash): source venv/Scripts/activate
# Windows (CMD):       venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Add your API key
```bash
cp .env.example .env          # then edit .env and paste your key
```
`.env` is gitignored — your key stays private.

### 4. Desktop app (Node)
```bash
cd ..        # back to project root
npm install
```

## Run

Open **three terminals**:

```bash
# Terminal 1 — backend (LLM + PDF)
cd server && source venv/Scripts/activate && uvicorn api_gemini:app --port 8787

# Terminal 2 — transcription (start BEFORE the app)
cd server && source venv/Scripts/activate && python transcribe.py

# Terminal 3 — desktop app
npm start
```

The panel docks to the right of your screen. Toggle **screen** / **transcript**, ask questions, hit **📝 Summary** at the end.

---

## Configuration

All in `server/.env`:

| Variable | Default | Notes |
|----------|---------|-------|
| `GEMINI_API_KEY` | *(required)* | Your free key |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` | `gemini-2.5-flash` or `-pro` for more reasoning |

Transcription tuning in `server/transcribe.py`:

| Setting | Default | Notes |
|---------|---------|-------|
| `MODEL_SIZE` | `small` | `base` (faster) -> `medium` (more accurate) |
| `DEVICE` | `cuda` | auto-falls back to `cpu` if no GPU |
| `WINDOW_SECONDS` | `4.0` | lower = snappier, higher = more accurate |

## Platform notes

Audio capture currently uses **Windows WASAPI loopback** (`pyaudiowpatch`). macOS and Linux need different capture code (BlackHole virtual device on Mac; PulseAudio monitor on Linux) — contributions welcome.

**Tip:** use **headphones** on calls. Without them, your mic picks up the call audio through your speakers and can mislabel who said what.

### GPU transcription (optional)
CPU works out of the box. For NVIDIA GPU acceleration the known-good combo is pinned in `requirements.txt` (`ctranslate2`, matching `nvidia-cublas-cu12` + `nvidia-cudnn-cu12`). If the GPU libraries don't load, the app automatically runs on CPU.

## Privacy

- Audio is transcribed **locally** — it never goes to any cloud service.
- Only the **questions you type** plus a short transcript snippet are sent to Gemini.
- On Gemini's **free tier, Google may use inputs to improve their models** — avoid free tier for confidential calls, or use a paid tier / the Claude backend (`api.py`).
- All meeting data is saved locally to `~/MeetingCopilot/`.

## Tech stack

Electron · React · FastAPI · faster-whisper · PyAudioWPatch · Google Gemini · xhtml2pdf

## License

MIT — see [LICENSE](LICENSE).

## Disclaimer

This is a personal productivity tool. You are responsible for complying with recording-consent laws in your jurisdiction and for disclosing AI assistance to meeting participants.