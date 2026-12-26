# Implementation Roadmap — Sam

## Phase 1: Voice I/O (`voice_io.py`)
- Implement microphone capture and local CPU STT using `faster-whisper` (`base.en`).
- Implement offline multi-voice TTS using `Kokoro-82M` with `edge-tts` as a cloud fallback.
- Wire the 5 distinct voice IDs:
  - `Sam`: `af_heart`
  - `Maila`: `af_bella`
  - `Mode`: `am_adam`
  - `Memo`: `af_nicole`
  - `Vault`: `am_michael`
- Verify round-trip latency and audio quality on Ryzen 5 7000 CPU (16 GB RAM).

## Phase 2: Workspace Modes (`agents/workspace_agent.py` — Mode)
- Implement **Development Mode**: launch VS Code (`code`) and open ChatGPT and Gemini in the browser.
- Implement **Relaxing / Feel Mode**: prompt user for mood/genre, store preference in SQLite (`data/agent_memory.db`), and open a matching YouTube search.
- Return concise spoken confirmations with voice ID `am_adam`.

## Phase 3: Notes & Reminders (`agents/memory_agent.py` — Memo)
- Initialize SQLite schema in `data/agent_memory.db` for quick notes and timed reminders.
- Parse natural time phrases (e.g., *"remind me at 2:00 PM"*).
- Schedule/trigger Ubuntu desktop alerts via `notify-send`.
- Return concise spoken confirmations with voice ID `af_nicole`.

## Phase 4: Sandboxed Files (`agents/files_agent.py` — Vault)
- Enforce strict path containment within `AGENT_WORKSPACE` (`~/agent_workspace`).
- Implement safe file creation inside the sandbox.
- Implement two-step file deletion with explicit spoken confirmation before removing files.
- Return concise spoken confirmations with voice ID `am_michael`.
- Add path-traversal unit tests under `tests/`.

## Phase 5: Comms & Supervisor Integration (`agents/comms_agent.py` — Maila + `router.py` — Sam)
- Configure Google OAuth (`credentials.json` / `token.json`) for Gmail and Google Calendar in **Maila**.
- Integrate Google Gemini API (Google AI Studio free tier) directly for email summarization and calendar event parsing/creation (`af_bella`).
- Implement **Sam** (`router.py`) with fast keyword matching and OpenRouter (`openrouter/free`) fallback routing to **exactly one** specialist per turn (`af_heart`).
- Connect full loop: voice-in → `faster-whisper` → **Sam** → specialist → distinct TTS voice-out.
