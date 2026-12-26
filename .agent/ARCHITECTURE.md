# System Architecture — Sam

## 1. End-to-End Voice Flow

```mermaid
flowchart LR
    Mic["User Microphone (Voice In)"] --> STT["voice_io.py: faster-whisper (base.en, CPU)"]
    STT --> Sam["router.py: Sam (Supervisor)"]
    Sam -->|"Keyword Match / openrouter/free fallback"| Switch{"Single Specialist Dispatch"}
    Switch --> Maila["comms_agent.py: Maila (af_bella)"]
    Switch --> Mode["workspace_agent.py: Mode (am_adam)"]
    Switch --> Memo["memory_agent.py: Memo (af_nicole)"]
    Switch --> Vault["files_agent.py: Vault (am_michael)"]
    Switch -->|"Direct / Fallback"| SamOut["Sam Reply (af_heart)"]
    Maila --> TTS["voice_io.py: Kokoro-82M (fallback: edge-tts)"]
    Mode --> TTS
    Memo --> TTS
    Vault --> TTS
    SamOut --> TTS
    TTS --> Speaker["Audio Output (Voice Only)"]
```

## 2. Routing Strategy (`router.py` — Sam)

1. **Tier 1 — Fast Keyword Match (0 API cost, sub-millisecond):**
   Check normalized transcript against domain keyword sets for `Maila`, `Mode`, `Memo`, and `Vault`.
2. **Tier 2 — LLM Fallback (`openrouter/free`):**
   If no unambiguous keyword match is found, send the transcript to OpenRouter (`openrouter/free`) to classify the intent into one of: `comms`, `workspace`, `memory`, `files`, or `general`.
3. **Single-Agent Dispatch:**
   **Sam** always routes a turn to **exactly one** specialist sub-agent (or handles `general`/clarification turns directly).

## 3. Multi-Voice Registry (`voice_io.py`)

| Agent | Role | Kokoro-82M Voice ID | Voice Character |
| --- | --- | --- | --- |
| **Sam** | Supervisor | `af_heart` | Calm, neutral lead voice |
| **Maila** | Gmail & Calendar | `af_bella` | Crisp, warm professional voice |
| **Mode** | Dev & Relax Modes | `am_adam` | Relaxed, upbeat voice |
| **Memo** | Notes & Reminders | `af_nicole` | Clear, steady voice |
| **Vault** | Sandboxed Files | `am_michael` | Deep, grounded voice |

- **Primary TTS Engine:** `Kokoro-82M` (offline, CPU-friendly).
- **Fallback TTS Engine:** `edge-tts` (lightweight cloud fallback selected via `TTS_ENGINE=edge-tts` or on Kokoro failure).
- **STT Engine:** `faster-whisper` using `STT_MODEL` (default: `base.en`).

## 4. Agent Input / Output Contracts

All specialist sub-agents share a uniform, voice-friendly contract so **Sam** can route cleanly and hand the response directly to `voice_io.py`.

### Standard Response Shape
```text
{
  "agent":    "Sam" | "Maila" | "Mode" | "Memo" | "Vault",
  "voice_id": "af_heart" | "af_bella" | "am_adam" | "af_nicole" | "am_michael",
  "speech":   "<concise spoken sentence(s) for TTS>",
  "status":   "ok" | "needs_confirmation" | "error"
}
```

### Per-Agent Contracts

| Agent | Module | Input | Side Effects / External Calls | Output |
| --- | --- | --- | --- | --- |
| **Sam** | `router.py` | Transcribed utterance (`str`), optional conversation context | Keyword lookup; optional OpenRouter (`openrouter/free`) classification | Delegates to one specialist or returns direct `Sam` (`af_heart`) spoken reply |
| **Maila** | `agents/comms_agent.py` | Transcribed email/calendar request (`str`) | Google OAuth (`credentials.json` / `token.json`), Gmail API, Calendar API, Gemini API (Google AI Studio free tier) | Concise spoken summary or event confirmation (`af_bella`) |
| **Mode** | `agents/workspace_agent.py` | Mode trigger or mood/genre reply (`str`) | Launch VS Code (`code`), open browser tabs (ChatGPT, Gemini, YouTube search), read/write mood preferences in `data/agent_memory.db` | Spoken mode confirmation or mood prompt (`am_adam`) |
| **Memo** | `agents/memory_agent.py` | Note or reminder utterance (`str`) | Read/write `data/agent_memory.db`, schedule/trigger Ubuntu `notify-send` alerts | Spoken confirmation or reminder readout (`af_nicole`) |
| **Vault** | `agents/files_agent.py` | Create/delete file request (`str`), confirmation flag | Path resolution + strict sandbox check inside `AGENT_WORKSPACE` (`~/agent_workspace`); create or delete file | Spoken result or explicit delete confirmation prompt (`am_michael`) |

## 5. Storage Layout

- `data/agent_memory.db` (SQLite, gitignored) — shared local persistence for **Memo** (quick notes, timed reminders) and **Mode** (saved mood/genre preferences).
- `~/agent_workspace` (`AGENT_WORKSPACE`) — isolated directory where **Vault** is exclusively allowed to create or delete files.
- `credentials.json` / `token.json` (gitignored) — local Google OAuth credentials for **Maila**.
