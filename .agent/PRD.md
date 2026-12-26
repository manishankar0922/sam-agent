# Product Requirements Document (PRD) — Sam

## 1. Overview

**Sam** is a voice-first, multi-agent personal assistant running on **Ubuntu Linux**. It is built for a **Ryzen 5 7000 series** system with **integrated graphics** and **16 GB RAM**, prioritizing low-latency CPU inference, offline-first audio I/O, and strict domain isolation.

## 2. Goals

- Deliver a **voice-only** assistant experience (spoken input via microphone, spoken output via distinct neural voices—no verbose text UI required).
- Route every user utterance through a single supervisor (**Sam**) to exactly one specialist sub-agent (**Maila**, **Mode**, **Memo**, or **Vault**).
- Keep hardware overhead light enough for continuous desktop use alongside development tools (VS Code, browser).
- Enforce strict sandboxing for file operations and explicit confirmation for destructive actions.

## 3. Target Environment

- **OS:** Ubuntu Linux (desktop with `notify-send` support)
- **Hardware:** AMD Ryzen 5 7000 series CPU, integrated graphics (no discrete GPU required), 16 GB RAM
- **External APIs (free tiers):**
  - OpenRouter (`openrouter/free`) — fallback intent routing for **Sam**
  - Google Gemini API (Google AI Studio free tier) — email summarization & calendar parsing for **Maila**
  - Google Gmail & Calendar APIs (OAuth 2.0) — live comms access for **Maila**
  - `edge-tts` — optional lightweight cloud fallback for TTS

## 4. Functional Requirements

### 4.1 Voice I/O (`voice_io.py`)
- Transcribe spoken commands locally on CPU using `faster-whisper` (`base.en`).
- Synthesize spoken replies offline using `Kokoro-82M`, with `edge-tts` as a configurable cloud fallback (`TTS_ENGINE`).
- Map each agent to a distinct voice ID so the user can tell who is speaking by ear:
  - **Sam:** `af_heart`
  - **Maila:** `af_bella`
  - **Mode:** `am_adam`
  - **Memo:** `af_nicole`
  - **Vault:** `am_michael`

### 4.2 Supervisor Routing (`router.py` — Sam)
- Accept transcribed text from `voice_io.py`.
- Attempt deterministic, low-latency keyword matching first.
- Fall back to OpenRouter (`openrouter/free`) only when intent is ambiguous.
- Dispatch to **exactly one** specialist sub-agent per turn.
- Handle greetings, unclear requests, and routing failures directly using Sam's voice (`af_heart`).

### 4.3 Specialist Sub-Agents
- **Maila (`agents/comms_agent.py`):** Read/summarize Gmail messages and list/create Google Calendar events via OAuth, powered directly by the Google Gemini API (Google AI Studio free tier).
- **Mode (`agents/workspace_agent.py`):**
  - *Development Mode:* Launch VS Code (`code`) and open ChatGPT and Gemini in the default browser.
  - *Relaxing / Feel Mode:* Ask the user for their mood/genre, persist the preference in SQLite (`data/agent_memory.db`), and open a YouTube search matching the mood/genre.
- **Memo (`agents/memory_agent.py`):** Capture quick notes and timed reminders (e.g., *"remind me at 2:00 PM"*) in `data/agent_memory.db`, and trigger Ubuntu desktop notifications via `notify-send`.
- **Vault (`agents/files_agent.py`):** Create and safely delete files strictly within `~/agent_workspace` (`AGENT_WORKSPACE`). Require explicit voice confirmation before deleting any file.

## 5. Non-Functional Requirements

- **Latency:** Keyword routing executes in milliseconds; CPU STT uses `base.en` for fast turnaround.
- **Privacy & Security:** Secrets stay in `.env` and local OAuth files (gitignored). Vault rejects any path traversal outside `~/agent_workspace`.
- **Modularity:** Each specialist lives in its own module under `agents/` with a uniform input/output contract.
- **Spoken Clarity:** Replies are brief, natural sentences optimized for listening rather than reading.

## 6. Out of Scope (v1)

- GUI dashboard or verbose terminal TUI.
- Multi-agent parallel fan-out for a single utterance.
- Local GPU-dependent LLM hosting.
- Arbitrary shell execution or filesystem access outside `~/agent_workspace`.
