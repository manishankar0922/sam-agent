"""Memo — Quick notes and timed reminders specialist sub-agent.

Responsibilities:
- Saves quick notes and timed reminders (e.g., "remind me at 2:00 PM",
  "in 10 minutes") in `data/agent_memory.db` (SQLite) using parameterized
  queries only.
- Polls due reminders and triggers native Ubuntu desktop alerts using
  `notify-send` alongside spoken notifications.

Voice:
- Kokoro-82M voice ID: `af_nicole` (clear, steady voice)
- Output mode: Voice-only spoken replies via `voice_io.speak(..., agent_name="Memo")`.
"""

from __future__ import annotations

import argparse
import logging
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import voice_io  # noqa: E402

logger = logging.getLogger(__name__)

DB_PATH = PROJECT_ROOT / "data" / "agent_memory.db"

_RELATIVE_TIME_RE = re.compile(
    r"\bin\s+(\d+)\s+(minute|minutes|min|mins|hour|hours|hr|hrs)\b",
    re.IGNORECASE,
)
_CLOCK_TIME_RE = re.compile(
    r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
    re.IGNORECASE,
)
_LIST_NOTE_PHRASES = ("list notes", "show notes", "read notes", "my notes")
_REMINDER_PHRASES = ("remind me", "reminder", "alert me")
_NOTE_PREFIX_RE = re.compile(r"^(?:note|remember|save)\b[\s:,-]*", re.IGNORECASE)
_REMINDER_PREFIX_RE = re.compile(
    r"^(?:remind me(?:\s+to)?|set (?:a )?reminder(?:\s+to|\s+for)?|reminder(?:\s+to|\s+for)?|alert me(?:\s+to)?)\s*",
    re.IGNORECASE,
)


def _init_db() -> None:
    """Create `data/` directory and initialize `notes` and `reminders` tables."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                remind_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _format_spoken_time(dt: datetime) -> str:
    """Format a datetime concisely for spoken TTS playback (e.g., '2:00 PM')."""
    return dt.strftime("%I:%M %p").lstrip("0")


def save_note(content: str) -> int:
    """Save a quick note into SQLite and confirm aloud via Memo.

    Args:
        content: Note text to store.

    Returns:
        The newly inserted row ID from the `notes` table.
    """
    cleaned = content.strip()
    if not cleaned:
        voice_io.speak("I did not catch anything to save as a note.", agent_name="Memo")
        return -1

    _init_db()
    created_at = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            "INSERT INTO notes (content, created_at) VALUES (?, ?)",
            (cleaned, created_at),
        )
        conn.commit()
        note_id = int(cursor.lastrowid)

    logger.info("[Memo] Saved note #%d: %s", note_id, cleaned)
    voice_io.speak("Got it. Note saved.", agent_name="Memo")
    return note_id


def list_notes(limit: int = 5) -> list[dict]:
    """Fetch the most recent notes and read them aloud via Memo.

    Args:
        limit: Maximum number of recent notes to retrieve (default: 5).

    Returns:
        List of note dictionaries with `id`, `content`, and `created_at`.
    """
    _init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, content, created_at FROM notes ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    notes = [dict(row) for row in rows]
    if not notes:
        voice_io.speak("You have no saved notes yet.", agent_name="Memo")
        return []

    spoken_items = ". ".join(
        f"Note {idx}: {note['content']}" for idx, note in enumerate(notes, start=1)
    )
    voice_io.speak(f"Here are your latest notes. {spoken_items}.", agent_name="Memo")
    return notes


def parse_reminder_time(text: str) -> datetime | None:
    """Parse a simple natural-language reminder time without an LLM call.

    Supports:
    - Relative offsets: `"in 10 minutes"`, `"in 2 hours"`
    - Explicit clock times: `"at 2:00 PM"`, `"at 14:30"`, `"at 9 am"`
      (scheduled for the next day if that time has already passed today).

    Args:
        text: User command containing a time phrase.

    Returns:
        A local `datetime` object, or `None` if no supported time phrase is found.
    """
    now = datetime.now()

    rel_match = _RELATIVE_TIME_RE.search(text)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2).lower()
        if unit.startswith("h"):
            return now + timedelta(hours=amount)
        return now + timedelta(minutes=amount)

    clock_match = _CLOCK_TIME_RE.search(text)
    if clock_match:
        hour = int(clock_match.group(1))
        minute = int(clock_match.group(2)) if clock_match.group(2) else 0
        meridiem = clock_match.group(3).lower() if clock_match.group(3) else None

        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0

        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None

        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target

    return None


def _extract_reminder_content(text: str) -> str:
    """Strip reminder trigger phrases and matched time expressions from text."""
    cleaned = _RELATIVE_TIME_RE.sub("", text)
    cleaned = _CLOCK_TIME_RE.sub("", cleaned)
    cleaned = _REMINDER_PREFIX_RE.sub("", cleaned.strip())
    cleaned = re.sub(r"^\s*to\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.-:")
    return cleaned or "Reminder"


def set_reminder(content: str, remind_at: datetime) -> int:
    """Persist a pending timed reminder in SQLite and confirm aloud via Memo.

    Args:
        content: Short description of the reminder.
        remind_at: Local `datetime` when the reminder should fire.

    Returns:
        The newly inserted row ID from the `reminders` table.
    """
    cleaned = content.strip() or "Reminder"
    _init_db()

    remind_at_iso = remind_at.isoformat(timespec="seconds")
    created_at_iso = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """
            INSERT INTO reminders (content, remind_at, status, created_at)
            VALUES (?, ?, 'pending', ?)
            """,
            (cleaned, remind_at_iso, created_at_iso),
        )
        conn.commit()
        reminder_id = int(cursor.lastrowid)

    spoken_time = _format_spoken_time(remind_at)
    logger.info("[Memo] Reminder #%d set for %s: %s", reminder_id, remind_at_iso, cleaned)
    voice_io.speak(
        f"Reminder set for {spoken_time}: {cleaned}.",
        agent_name="Memo",
    )
    return reminder_id


def check_due_reminders() -> list[dict]:
    """Check for due pending reminders, notify via `notify-send` and speech, and mark done.

    Returns:
        List of reminder dictionaries that were triggered during this check.
    """
    _init_db()
    now_iso = datetime.now().isoformat(timespec="seconds")

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, content, remind_at, status, created_at
            FROM reminders
            WHERE status = 'pending' AND remind_at <= ?
            ORDER BY remind_at ASC
            """,
            (now_iso,),
        ).fetchall()

        due = [dict(row) for row in rows]
        for reminder in due:
            content = str(reminder["content"])
            try:
                subprocess.run(
                    ["notify-send", "Sam Reminder — Memo", content],
                    check=False,
                )
            except FileNotFoundError:
                logger.warning("[Memo] 'notify-send' not found; skipping desktop notification.")
            except OSError as exc:
                logger.warning("[Memo] Failed to send desktop notification: %s", exc)

            logger.info("[Memo] Firing reminder #%d: %s", reminder["id"], content)
            voice_io.speak(f"Reminder: {content}", agent_name="Memo")

            conn.execute(
                "UPDATE reminders SET status = 'done' WHERE id = ?",
                (reminder["id"],),
            )
            reminder["status"] = "done"

        if due:
            conn.commit()

    return due


def start_watcher(interval_seconds: int = 30) -> threading.Thread:
    """Start a lightweight daemon thread that polls due reminders periodically.

    Args:
        interval_seconds: Polling interval in seconds (default: 30).

    Returns:
        The started daemon `threading.Thread`.
    """
    _init_db()

    def _watch_loop() -> None:
        logger.info("[Memo] Reminder watcher started (interval=%ds).", interval_seconds)
        while True:
            try:
                check_due_reminders()
            except Exception as exc:
                logger.error("[Memo] Reminder watcher error: %s", exc)
            time.sleep(interval_seconds)

    thread = threading.Thread(target=_watch_loop, name="MemoReminderWatcher", daemon=True)
    thread.start()
    return thread


def handle(command: str) -> None:
    """Dispatch a note or reminder command for Memo.

    Args:
        command: Transcribed user utterance routed to Memo.
    """
    normalized = command.strip().lower()
    if not normalized:
        voice_io.speak("I did not catch your note or reminder.", agent_name="Memo")
        return

    if any(phrase in normalized for phrase in _LIST_NOTE_PHRASES):
        list_notes()
        return

    has_time_phrase = bool(_RELATIVE_TIME_RE.search(command) or _CLOCK_TIME_RE.search(command))
    is_reminder = any(phrase in normalized for phrase in _REMINDER_PHRASES) or has_time_phrase
    if is_reminder:
        remind_at = parse_reminder_time(command)
        if remind_at is None:
            voice_io.speak(
                "What time should I set that reminder for?",
                agent_name="Memo",
            )
            return
        content = _extract_reminder_content(command)
        set_reminder(content, remind_at)
        return

    if _NOTE_PREFIX_RE.match(command):
        note_content = _NOTE_PREFIX_RE.sub("", command, count=1).strip()
        save_note(note_content)
        return

    voice_io.speak(
        "Would you like me to save a note, list your notes, or set a reminder?",
        agent_name="Memo",
    )


def _main() -> None:
    parser = argparse.ArgumentParser(description="Phase 3 smoke test for Memo (memory_agent).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--note", type=str, help="Save a quick note (e.g., --note \"test note\").")
    group.add_argument(
        "--remind",
        type=str,
        help="Set a timed reminder (e.g., --remind \"in 1 minute stretch\").",
    )
    group.add_argument("--list", action="store_true", help="List and read the latest notes aloud.")
    group.add_argument(
        "--check",
        action="store_true",
        help="Check and fire any due reminders immediately.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.note:
        save_note(args.note)
    elif args.remind:
        remind_at = parse_reminder_time(args.remind)
        if remind_at is None:
            voice_io.speak("What time should I set that reminder for?", agent_name="Memo")
        else:
            content = _extract_reminder_content(args.remind)
            set_reminder(content, remind_at)
    elif args.list:
        notes = list_notes()
        for note in notes:
            print(f"[{note['id']}] ({note['created_at']}) {note['content']}")
    elif args.check:
        fired = check_due_reminders()
        print(f"[Memo] Fired {len(fired)} due reminder(s).")


# Initialize database tables on module import
_init_db()

if __name__ == "__main__":
    _main()
