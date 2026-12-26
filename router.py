"""Sam — Supervisor and intent router for the voice-first personal assistant.

Responsibilities:
- Receives transcribed user speech from `voice_io.py` (or `--text` CLI input).
- Classifies intent using fast zero-cost keyword matching first, falling back
  to OpenRouter (`openrouter/free`) only when ambiguous.
- Dispatches each command to exactly one specialist sub-agent:
  - Maila (`agents/comms_agent.py`): Gmail & Google Calendar
  - Mode  (`agents/workspace_agent.py`): Development & Relaxing / Feel modes
  - Memo  (`agents/memory_agent.py`): Quick notes & timed reminders
  - Vault (`agents/files_agent.py`): Sandboxed file create/list/delete
- Starts Memo's background reminder watcher daemon on startup.

Voice:
- Kokoro-82M voice ID: `af_heart` (calm, neutral lead voice)
- Output mode: Voice-only spoken replies via `voice_io.speak(..., agent_name="Sam")`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable

from dotenv import load_dotenv

import voice_io
from agents import comms_agent, files_agent, memory_agent, workspace_agent

load_dotenv()

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "openrouter/free"

VALID_INTENTS = frozenset({"maila", "mode", "memo", "vault", "unknown"})
EXIT_PHRASES = ("exit", "quit", "goodbye", "stop sam")

_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "maila",
        ("email", "mail", "inbox", "unread", "calendar", "schedule", "meeting", "event"),
    ),
    (
        "mode",
        (
            "dev mode",
            "development mode",
            "coding mode",
            "relaxing mode",
            "relax mode",
            "relax",
            "feel mode",
            "music",
            "youtube",
        ),
    ),
    (
        "memo",
        ("note", "remember", "remind", "reminder", "alert"),
    ),
    (
        "vault",
        ("file", "folder", "workspace", "create file", "delete file", "list files"),
    ),
)

_COMPILED_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        intent,
        re.compile(
            r"\b(?:" + "|".join(re.escape(kw) for kw in keywords) + r")\b",
            re.IGNORECASE,
        ),
    )
    for intent, keywords in _KEYWORD_RULES
)

_AGENT_HANDLERS: dict[str, tuple[str, Callable[[str], None]]] = {
    "maila": ("Maila", comms_agent.handle),
    "mode": ("Mode", workspace_agent.handle),
    "memo": ("Memo", memory_agent.handle),
    "vault": ("Vault", files_agent.handle),
}


def _classify_with_openrouter(text: str) -> str:
    """Classify an ambiguous command using OpenRouter (`openrouter/free`)."""
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        logger.debug("[Sam] OPENROUTER_API_KEY not set; returning 'unknown'.")
        return "unknown"

    payload = json.dumps(
        {
            "model": OPENROUTER_MODEL,
            "temperature": 0,
            "max_tokens": 8,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Classify the user request into exactly one word: "
                        "maila (email or calendar), mode (dev mode or relaxing music), "
                        "memo (notes or reminders), vault (files in workspace), or unknown. "
                        "Reply with only that single lowercase word."
                    ),
                },
                {"role": "user", "content": text},
            ],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        OPENROUTER_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://localhost/sam-agent",
            "X-Title": "Sam Voice Assistant",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        raw = body["choices"][0]["message"]["content"].strip().lower()
        first_word = re.sub(r"[^a-z]", "", raw.split()[0]) if raw else ""
        if first_word in VALID_INTENTS:
            return first_word
        logger.debug("[Sam] Unexpected OpenRouter classification '%s'; returning 'unknown'.", raw)
        return "unknown"
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
        logger.warning("[Sam] OpenRouter fallback failed (%s); returning 'unknown'.", exc)
        return "unknown"


def classify_intent(text: str) -> str:
    """Classify a user command into a specialist agent key.

    Uses zero-cost keyword matching first, falling back to OpenRouter
    (`openrouter/free`) when no keyword matches.

    Args:
        text: Transcribed or typed user command.

    Returns:
        One of `"maila"`, `"mode"`, `"memo"`, `"vault"`, or `"unknown"`.
    """
    cleaned = text.strip()
    if not cleaned:
        return "unknown"

    for intent, pattern in _COMPILED_RULES:
        if pattern.search(cleaned):
            return intent

    return _classify_with_openrouter(cleaned)


def _is_exit_command(command: str) -> bool:
    """Return True if the command is an explicit exit/shutdown phrase."""
    normalized = re.sub(r"[^\w\s]", "", command.strip().lower())
    return any(
        normalized == phrase or normalized.startswith(f"{phrase} ")
        for phrase in EXIT_PHRASES
    )


def route(command: str) -> None:
    """Route a single user command to the matching specialist agent or Sam.

    Args:
        command: Transcribed or typed user command.
    """
    cleaned = command.strip()
    if not cleaned:
        return

    if _is_exit_command(cleaned):
        logger.debug('[Sam] → Exit phrase "%s" detected.', cleaned)
        voice_io.speak("Goodbye.", agent_name="Sam")
        return

    intent = classify_intent(cleaned)
    if intent in _AGENT_HANDLERS:
        agent_name, handler = _AGENT_HANDLERS[intent]
        logger.debug('[Sam] → Routing "%s" to %s...', cleaned, agent_name)
        handler(cleaned)
        return

    logger.debug('[Sam] → No specialist matched "%s" (intent=unknown).', cleaned)
    voice_io.speak(
        "I did not catch which assistant you need. Try asking for Maila, Mode, Memo, or Vault.",
        agent_name="Sam",
    )


def main() -> None:
    """Entry point for Sam: starts Memo's watcher and runs voice or CLI mode."""
    parser = argparse.ArgumentParser(description="Sam — Voice-First Personal Assistant")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--once",
        action="store_true",
        help="Listen once (6s), route the command, and exit (ideal for Super+Space hotkey).",
    )
    group.add_argument(
        "--text",
        type=str,
        help="Skip the microphone and route a typed command directly.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging (shows [Sam] routing and STT logs).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    memory_agent.start_watcher(interval_seconds=30)

    if args.text is not None:
        route(args.text)
        return

    if args.once:
        transcript = voice_io.listen(seconds=6)
        if not transcript:
            voice_io.speak("I did not catch anything.", agent_name="Sam")
            return
        route(transcript)
        return

    voice_io.speak("Sam is ready. What can I help you with?", agent_name="Sam")
    try:
        while True:
            transcript = voice_io.listen(seconds=6)
            if not transcript:
                continue
            route(transcript)
            if _is_exit_command(transcript):
                break
    except KeyboardInterrupt:
        print("\n[Sam] Shutting down.")
        voice_io.speak("Goodbye.", agent_name="Sam")


if __name__ == "__main__":
    main()
