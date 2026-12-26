# AGENTS.md

Instructions for AI coding agents (Antigravity, OpenCode, etc.) working on `sam-agent`.

1. **Read context first:** Before editing any file, read [`.agent/RULES.md`](.agent/RULES.md) and [`.agent/ARCHITECTURE.md`](.agent/ARCHITECTURE.md).
2. **Use exact agent names:** Always use `Sam`, `Maila`, `Mode`, `Memo`, and `Vault` in logs, docstrings, comments, and error messages.
3. **Protect secrets & filesystem boundaries:**
   - Never commit `.env`, `credentials.json`, `token.json`, or `data/*.db`.
   - Never perform user file operations outside `~/agent_workspace` (or the configured `AGENT_WORKSPACE`).
4. **Edit one domain agent at a time:** When instructed to work on an agent, only modify that single agent file under `agents/` (unless explicitly told otherwise).
5. **Respect voice-only UX & hardware constraints:** Keep spoken responses concise for TTS playback (`Kokoro-82M` / `edge-tts`), and optimize local inference for CPU execution (Ryzen 5 7000 series, integrated graphics, 16 GB RAM).
