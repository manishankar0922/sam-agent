# Engineering & Safety Rules — Sam

## 1. Identity & Naming
- Always use the exact agent names in logs, docstrings, comments, and spoken responses:
  - `Sam` (`router.py`)
  - `Maila` (`agents/comms_agent.py`)
  - `Mode` (`agents/workspace_agent.py`)
  - `Memo` (`agents/memory_agent.py`)
  - `Vault` (`agents/files_agent.py`)

## 2. Multi-Agent Segregation
- Each specialist agent owns **only** its designated domain inside `agents/`.
- **Sam** routes every utterance to **exactly one** specialist sub-agent.
- Domain agents must not import or call each other directly; cross-cutting state goes through `data/agent_memory.db` or back through `Sam`.
- Edit **one domain agent file at a time** when implementing features.

## 3. Voice-Only Output Rules
- All responses are intended to be **spoken aloud**—keep `speech` strings short, conversational, and free of markdown, URLs, or noisy formatting.
- Every agent must emit its assigned Kokoro voice ID (`af_heart`, `af_bella`, `am_adam`, `af_nicole`, `am_michael`).
- Keep local audio I/O compatible with CPU-only execution (Ryzen 5 7000 series, integrated graphics, 16 GB RAM).

## 4. Security & Sandboxing
- **Secrets:** Never hardcode or commit API keys, OAuth secrets, or tokens. Keep `.env`, `credentials.json`, `token.json`, and `data/*.db` gitignored.
- **Filesystem Sandbox (Vault):** Resolve all paths with strict containment checks against `AGENT_WORKSPACE` (`~/agent_workspace`). Reject absolute paths outside the sandbox and any `..` traversal or escaping symlink.
- **Destructive Actions:** **Vault** must require explicit user confirmation before deleting any file.
- **Subprocess Safety:** Use argument lists (`subprocess.run([...])`) rather than `shell=True` when launching `code`, browsers, or `notify-send`.

## 5. Free-Tier API Discipline
- **Sam** fallback routing uses OpenRouter (`openrouter/free`) only after keyword matching fails.
- **Maila** calls the Google Gemini API (Google AI Studio free tier) directly—keep prompts compact to minimize token usage.

## 6. Code Quality
- Clear docstrings on every module and public function.
- Explicit error handling that returns a concise, speakable `status="error"` message instead of crashing silently.
- Add unit tests under `tests/` for routing, path sandboxing, and SQLite helpers as each phase is implemented.
