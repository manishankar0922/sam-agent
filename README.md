# Sam — Voice-First Personal Assistant Agent

**Sam** is a local-first, voice-only multi-agent personal assistant designed for **Ubuntu Linux** (tuned for a Ryzen 5 7000 series CPU, integrated graphics, and 16 GB RAM).

> **Status:** Scaffold only — no application code has been written yet.

## Agent Roster

| Agent | Module | Role | Kokoro Voice ID |
| --- | --- | --- | --- |
| **Sam** | `router.py` | Supervisor & intent router (keyword match → `openrouter/free` fallback) | `af_heart` (calm, neutral lead voice) |
| **Maila** | `agents/comms_agent.py` | Gmail & Google Calendar via OAuth + Gemini API (free tier) | `af_bella` (crisp, warm professional voice) |
| **Mode** | `agents/workspace_agent.py` | Development Mode (`code`, ChatGPT, Gemini) & Relaxing / Feel Mode (mood → SQLite + YouTube) | `am_adam` (relaxed, upbeat voice) |
| **Memo** | `agents/memory_agent.py` | Quick notes & timed reminders in `data/agent_memory.db` + `notify-send` alerts | `af_nicole` (clear, steady voice) |
| **Vault** | `agents/files_agent.py` | Sandboxed file creation & confirmed deletion inside `~/agent_workspace` | `am_michael` (deep, grounded voice) |

## Voice-Only I/O Pipeline (`voice_io.py`)

- **Output Mode:** Voice-only spoken replies (no verbose text UI required).
- **STT (Speech-to-Text):** `faster-whisper` (`base.en` model) for fast local CPU transcription.
- **TTS (Text-to-Speech):** `Kokoro-82M` (offline default) with `edge-tts` as a lightweight cloud fallback.

## Project Structure

```text
sam-agent/
├── .env.example
├── .gitignore
├── README.md
├── AGENTS.md
├── .agent/
│   ├── PRD.md
│   ├── ARCHITECTURE.md
│   ├── RULES.md
│   └── ROADMAP.md
├── router.py                  # Sam (Supervisor)
├── voice_io.py                # STT + multi-voice TTS
├── agents/
│   ├── __init__.py
│   ├── comms_agent.py         # Maila (Gmail + Google Calendar)
│   ├── workspace_agent.py     # Mode (Dev Mode & Relaxing Mode)
│   ├── memory_agent.py        # Memo (Quick notes & timed reminders)
│   └── files_agent.py         # Vault (Sandboxed create/delete)
├── data/
│   └── .gitkeep
└── tests/
    └── .gitkeep
```

## Configuration

Copy `.env.example` to `.env` and populate the required values before running future phases:

```bash
cp .env.example .env
```

- `GEMINI_API_KEY` — Google AI Studio free-tier API key for **Maila**.
- `OPENROUTER_API_KEY` — OpenRouter API key (`openrouter/free`) used by **Sam** as fallback routing.
- `AGENT_WORKSPACE` — Sandboxed directory for **Vault** (default: `~/agent_workspace`).
- `GOOGLE_CREDENTIALS_PATH` — Path to Google OAuth client credentials (default: `./credentials.json`).
- `STT_MODEL` — `faster-whisper` model name (default: `base.en`).
- `TTS_ENGINE` — Active TTS engine: `kokoro` (default) or `edge-tts`.

## Documentation

- [`.agent/PRD.md`](.agent/PRD.md) — Product requirements and scope
- [`.agent/ARCHITECTURE.md`](.agent/ARCHITECTURE.md) — System flow diagram and agent I/O contracts
- [`.agent/RULES.md`](.agent/RULES.md) — Engineering, security, and voice conventions
- [`.agent/ROADMAP.md`](.agent/ROADMAP.md) — Phased implementation plan (Phases 1–5)
- [`AGENTS.md`](AGENTS.md) — Guidelines for AI coding agents working in this repository
