# DeskFlux AI (Windows)

An AI-powered desktop assistant for Windows that chats, understands intents, and performs local actions — like opening installed apps — using a fast, privacy-conscious on-device index. Built with Python + Tkinter, and a minimal Perplexity client for high‑quality answers when needed.

## Features

- Chat UI: simple Tkinter chat window with message history
- Perplexity integration: minimal client to `https://api.perplexity.ai/chat/completions`
- Preferences dialog: set API key, model, temperature, max tokens, and a global system prompt
- Local actions: open Windows apps from chat (e.g., "open chrome") with whitelist fallback
- App index (SQLite): fast registry scan, background refresh, fuzzy suggestions + confirmation
- AI intent routing: classifies ambiguous messages (open app vs normal chat) before acting
- Voice input: mic button with local Whisper (offline) or OpenAI STT (cloud)

## Requirements

- Windows 10/11
- Python 3.11+

## Quick Start

1) Create a virtual env and install deps

```
py -3.11 -m venv .venv
. .\.venv\Scripts\Activate.ps1
pip install -U pip
pip install -r requirements.txt
```

2) Configure your Perplexity API key

Option A: via `.env`

```
Copy-Item .env.example .env
# Edit .env and set PERPLEXITY_API_KEY=pplx-...
```

Option B: in-app Preferences
- Run the app, open Settings → Preferences, paste your key, and Save

3) Run

```
python -m src.app
```

Alternatively, use the PowerShell helper: `./scripts/run.ps1`

## Using The App

- Chat normally and get answers from your configured model.
- Open apps from chat:
  - "open chrome", "start notepad", "launch microsoft edge"
  - Fuzzy names are suggested with a confirmation step (e.g., "coet" → "Comet?")
- Refresh the local app index: Settings → Refresh Apps Index

## Settings & Env Vars

- In-app (Preferences): API key, model, temperature, max tokens, system prompt
- `.env` variables (auto-loaded):
  - `PERPLEXITY_API_KEY`
  - `PPLX_MODEL` (default: `llama-3.1-mini`)
  - `PPLX_TEMPERATURE` (default: `0.2`)
  - `PPLX_MAX_TOKENS` (optional)
  - `PPLX_SYSTEM_PROMPT` (default provided by app)
  - Speech (voice):
    - `STT_PROVIDER` = `local` (default) or `openai`
    - `WHISPER_MODEL` = `tiny.en`, `base.en`, `small.en` (local)
    - `WHISPER_COMPUTE_TYPE` = `int8` (default), `int8_float16`, `float16`, `float32`
    - `STT_AUTO_SEND` = `true`/`false` (auto-send transcriptions)
    - `OPENAI_API_KEY` (required if `STT_PROVIDER=openai`)

## Data Locations

- Config: `%APPDATA%/ai-voice-assistant/config.json`
- App index (SQLite): `%APPDATA%/ai-voice-assistant/apps.sqlite`

## Development

- Repo layout follows `src/` style imports
- Run: `python -m src.app`
- Formatting/Linting (if configured): Black, Ruff; Typing via mypy

## Troubleshooting

- 400 from Perplexity: check API key and model name; try `llama-3.1-mini`
- Missing key dialog: set it in `.env` or Preferences
- App not found: Settings → Refresh Apps Index, then try fuzzy suggestion/confirmation

## Roadmap Ideas

- Settings toggle to enable/disable local actions
- Scheduled index refresh; richer app discovery (Start Menu shortcuts)
- SQLite FTS5 for improved fuzzy search
- Voice input/output integration
