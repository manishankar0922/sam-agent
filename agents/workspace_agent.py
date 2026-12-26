"""Mode — Workspace modes and environment specialist sub-agent.

Responsibilities:
- Development Mode: Launch VS Code (`code`) and open ChatGPT and Gemini
  in the default browser.
- Relaxing / Feel Mode: Ask the user for their mood or genre, save the
  preference to SQLite (`data/agent_memory.db`), and open a matching
  YouTube search.

Voice:
- Kokoro-82M voice ID: `am_adam` (relaxed, upbeat voice)
- Output mode: Voice-only spoken replies via `voice_io.speak(..., agent_name="Mode")`.
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import subprocess
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import voice_io  # noqa: E402

logger = logging.getLogger(__name__)

DB_PATH = PROJECT_ROOT / "data" / "agent_memory.db"

DEV_KEYWORDS = ("dev", "development", "coding")
RELAX_KEYWORDS = ("relax", "feel", "music", "youtube")

CHATGPT_URL = "https://chatgpt.com"
GEMINI_URL = "https://gemini.google.com"


def _init_db() -> None:
    """Ensure `data/agent_memory.db` and the `mood_preferences` table exist."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mood_preferences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mood TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _get_last_mood() -> str | None:
    """Return the most recently saved mood/genre preference, or None."""
    _init_db()
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT mood FROM mood_preferences ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return str(row[0]) if row else None


def _save_mood(mood: str) -> None:
    """Persist a mood/genre preference with a UTC ISO-8601 timestamp."""
    _init_db()
    timestamp = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO mood_preferences (mood, created_at) VALUES (?, ?)",
            (mood, timestamp),
        )
        conn.commit()


def activate_dev_mode() -> None:
    """Launch VS Code and open ChatGPT and Gemini in the default browser."""
    vscode_ok = False
    try:
        subprocess.Popen(["code"])
        vscode_ok = True
        logger.info("[Mode] Launched VS Code.")
    except FileNotFoundError:
        logger.warning("[Mode] VS Code command 'code' was not found on PATH.")
        voice_io.speak(
            "I could not find VS Code on your system, but I will open ChatGPT and Gemini.",
            agent_name="Mode",
        )
    except OSError as exc:
        logger.error("[Mode] Failed to launch VS Code: %s", exc)
        voice_io.speak(
            "Something went wrong launching VS Code, so I will open your browser tabs instead.",
            agent_name="Mode",
        )

    webbrowser.open(CHATGPT_URL)
    webbrowser.open(GEMINI_URL)
    logger.info("[Mode] Opened ChatGPT and Gemini in the default browser.")

    if vscode_ok:
        voice_io.speak(
            "Development mode ready. VS Code, ChatGPT, and Gemini are open.",
            agent_name="Mode",
        )


def activate_relax_mode(mood_input: str | None = None) -> None:
    """Prompt for a mood or genre, save it to SQLite, and open a YouTube search.

    Args:
        mood_input: Optional pre-captured mood/genre string. If omitted,
            Mode asks the user aloud and records a 5-second reply.
    """
    mood = mood_input.strip() if mood_input else ""

    if not mood:
        last_mood = _get_last_mood()
        if last_mood:
            prompt = f"What vibe or genre do you want today? Last time you chose {last_mood}."
        else:
            prompt = "What vibe or genre do you want today?"

        voice_io.speak(prompt, agent_name="Mode")
        mood = voice_io.listen(seconds=5).strip()

    if not mood:
        logger.info("[Mode] No mood captured; cancelling Relaxing Mode.")
        voice_io.speak(
            "I did not catch a mood or genre. Try Relaxing Mode again when you are ready.",
            agent_name="Mode",
        )
        return

    _save_mood(mood)
    logger.info("[Mode] Saved mood preference: %s", mood)

    search_url = f"https://www.youtube.com/results?search_query={quote_plus(mood)}"
    webbrowser.open(search_url)
    logger.info("[Mode] Opened YouTube search for '%s'.", mood)

    voice_io.speak(
        f"Opening YouTube for {mood}. Enjoy your break.",
        agent_name="Mode",
    )


def handle(command: str) -> None:
    """Route a workspace command to Development Mode or Relaxing Mode.

    Args:
        command: Transcribed user utterance for Mode.
    """
    normalized = command.strip().lower()
    if any(keyword in normalized for keyword in DEV_KEYWORDS):
        activate_dev_mode()
    elif any(keyword in normalized for keyword in RELAX_KEYWORDS):
        activate_relax_mode()
    else:
        voice_io.speak(
            "Do you want Development Mode or Relaxing Mode?",
            agent_name="Mode",
        )


def _main() -> None:
    parser = argparse.ArgumentParser(description="Phase 2 smoke test for Mode (workspace_agent).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--dev",
        action="store_true",
        help="Launch Development Mode (VS Code, ChatGPT, and Gemini).",
    )
    group.add_argument(
        "--relax",
        action="store_true",
        help="Launch Relaxing / Feel Mode (ask mood, save to SQLite, open YouTube).",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.dev:
        activate_dev_mode()
    elif args.relax:
        activate_relax_mode()


if __name__ == "__main__":
    _main()
