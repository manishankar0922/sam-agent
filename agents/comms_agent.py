"""Maila — Gmail and Google Calendar specialist sub-agent.

Responsibilities:
- Authenticates with Gmail and Google Calendar via OAuth 2.0
  (`GOOGLE_CREDENTIALS_PATH` -> `./credentials.json`, token cached at
  `./token.json`).
- Summarizes unread Gmail messages in 2-3 spoken-friendly sentences using
  the Google Gemini API (`google-genai` SDK, free-tier Flash model).
- Lists upcoming Google Calendar events and creates new events with
  explicit user confirmation.

Voice:
- Kokoro-82M voice ID: `af_bella` (crisp, warm professional voice)
- Output mode: Voice-only spoken replies via `voice_io.speak(..., agent_name="Maila")`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import voice_io  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]
TOKEN_PATH = PROJECT_ROOT / "token.json"
GEMINI_MODEL = "gemini-2.5-flash"

_EMAIL_KEYWORDS = ("email", "mail", "inbox", "unread")
_CALENDAR_KEYWORDS = ("schedule", "calendar", "events", "event", "meeting")
_CREATE_EVENT_TRIGGERS = ("add", "create", "schedule a", "book", "new event", "new meeting")


def _resolve_credentials_path() -> Path:
    """Resolve `GOOGLE_CREDENTIALS_PATH` relative to `PROJECT_ROOT`."""
    raw = os.getenv("GOOGLE_CREDENTIALS_PATH", "./credentials.json").strip() or "./credentials.json"
    path = Path(os.path.expanduser(raw))
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def get_google_services() -> tuple[Any, Any]:
    """Authenticate and return `(gmail_service, calendar_service)` resources.

    Uses minimal OAuth scopes (`gmail.readonly` and `calendar.events`),
    storing/refreshing the user token at `./token.json`.

    Returns:
        Tuple of `(gmail_resource, calendar_resource)`.

    Raises:
        FileNotFoundError: If `credentials.json` is missing.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds: Credentials | None = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            logger.info("[Maila] Refreshing expired Google OAuth token.")
            creds.refresh(Request())
        else:
            creds_path = _resolve_credentials_path()
            if not creds_path.exists():
                logger.error("[Maila] Missing Google OAuth credentials at %s", creds_path)
                voice_io.speak(
                    "Google credentials are missing. Please add credentials dot json to use Maila.",
                    agent_name="Maila",
                )
                raise FileNotFoundError(f"Missing Google credentials file: {creds_path}")

            flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
            creds = flow.run_local_server(port=0)

        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")

    gmail_service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    calendar_service = build("calendar", "v3", credentials=creds, cache_discovery=False)
    return gmail_service, calendar_service


def _get_gemini_client() -> Any:
    """Create a Google GenAI client using `GEMINI_API_KEY` from `.env`."""
    from google import genai

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env.")
    return genai.Client(api_key=api_key)


def _extract_header(headers: list[dict[str, str]], name: str) -> str:
    """Extract a header value by case-insensitive name."""
    target = name.lower()
    for header in headers:
        if header.get("name", "").lower() == target:
            return header.get("value", "")
    return ""


def read_unread_emails(max_results: int = 5) -> str:
    """Fetch unread Gmail messages and speak a 2-3 sentence Gemini summary.

    Args:
        max_results: Maximum number of unread messages to inspect (default: 5).

    Returns:
        The spoken summary string.
    """
    try:
        gmail, _calendar = get_google_services()
    except FileNotFoundError:
        return ""
    except Exception as exc:
        logger.error("[Maila] Google authentication failed: %s", exc)
        voice_io.speak("I could not connect to your Google account.", agent_name="Maila")
        return ""

    list_resp = (
        gmail.users()
        .messages()
        .list(userId="me", q="is:unread", maxResults=max_results)
        .execute()
    )
    messages = list_resp.get("messages", [])
    if not messages:
        reply = "Your inbox is clear. No unread emails."
        voice_io.speak(reply, agent_name="Maila")
        return reply

    email_items: list[dict[str, str]] = []
    for msg in messages:
        detail = (
            gmail.users()
            .messages()
            .get(
                userId="me",
                id=msg["id"],
                format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            )
            .execute()
        )
        headers = detail.get("payload", {}).get("headers", [])
        email_items.append(
            {
                "from": _extract_header(headers, "From"),
                "subject": _extract_header(headers, "Subject") or "(no subject)",
                "date": _extract_header(headers, "Date"),
                "snippet": detail.get("snippet", ""),
            }
        )

    prompt = (
        "Summarize these unread emails in 2 to 3 crisp, natural spoken sentences. "
        "Do not use markdown, bullet points, asterisks, or URLs.\n\n"
        f"{json.dumps(email_items, ensure_ascii=False)}"
    )

    try:
        client = _get_gemini_client()
        response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        summary = (response.text or "").strip()
    except Exception as exc:
        logger.warning("[Maila] Gemini summary failed (%s); using fallback readout.", exc)
        summary = ""

    if not summary:
        top = email_items[0]
        summary = (
            f"You have {len(email_items)} unread emails. "
            f"The latest is from {top['from']} about {top['subject']}."
        )

    voice_io.speak(summary, agent_name="Maila")
    return summary


def _format_event_time(start_raw: str) -> str:
    """Format an ISO date or datetime into a concise spoken string."""
    if not start_raw:
        return "an unspecified time"
    if "T" not in start_raw:
        return start_raw
    try:
        dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return start_raw


def list_upcoming_events(hours: int = 24) -> list[dict]:
    """Fetch upcoming events from the primary calendar and speak a concise summary.

    Args:
        hours: Lookahead window in hours from now (default: 24).

    Returns:
        List of Google Calendar event dictionaries.
    """
    try:
        _gmail, calendar = get_google_services()
    except FileNotFoundError:
        return []
    except Exception as exc:
        logger.error("[Maila] Google Calendar connection failed: %s", exc)
        voice_io.speak("I could not connect to your Google Calendar.", agent_name="Maila")
        return []

    now = datetime.now().astimezone()
    end_window = now + timedelta(hours=hours)

    resp = (
        calendar.events()
        .list(
            calendarId="primary",
            timeMin=now.isoformat(),
            timeMax=end_window.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=10,
        )
        .execute()
    )
    events = resp.get("items", [])
    if not events:
        voice_io.speak("You have no upcoming events today.", agent_name="Maila")
        return []

    parts = [
        f"{ev.get('summary', 'Untitled event')} at "
        f"{_format_event_time(ev.get('start', {}).get('dateTime') or ev.get('start', {}).get('date', ''))}"
        for ev in events[:5]
    ]
    voice_io.speak(
        f"You have {len(events)} upcoming event{'s' if len(events) != 1 else ''}: "
        + ", ".join(parts)
        + ".",
        agent_name="Maila",
    )
    return events


def _ensure_tz_iso(iso_str: str) -> datetime:
    """Parse an ISO-8601 datetime string, attaching the local timezone if naive."""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def create_event(
    summary: str,
    start_iso: str,
    end_iso: str | None = None,
    confirm_callback: Callable[[str], bool] | None = None,
) -> dict | None:
    """Create a Google Calendar event after explicit user confirmation.

    Args:
        summary: Event title.
        start_iso: Event start in ISO-8601 format.
        end_iso: Optional event end in ISO-8601 format (defaults to +1 hour).
        confirm_callback: Optional callable receiving a short event description
            and returning `True` to confirm. When `None`, Maila asks aloud and
            listens for `"yes"` via `voice_io.listen(seconds=4)`.

    Returns:
        Created event dictionary, or `None` if cancelled or failed.
    """
    try:
        _gmail, calendar = get_google_services()
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.error("[Maila] Google Calendar connection failed: %s", exc)
        voice_io.speak("I could not connect to your Google Calendar.", agent_name="Maila")
        return None

    start_dt = _ensure_tz_iso(start_iso)
    end_dt = _ensure_tz_iso(end_iso) if end_iso else start_dt + timedelta(hours=1)
    spoken_time = start_dt.strftime("%A at %I:%M %p").replace(" 0", " ")
    description = f"{summary} on {spoken_time}"

    if confirm_callback is not None:
        confirmed = bool(confirm_callback(description))
    else:
        voice_io.speak(
            f"Should I add {description} to your calendar? Say yes to confirm.",
            agent_name="Maila",
        )
        reply = voice_io.listen(seconds=4).strip().lower()
        confirmed = "yes" in reply.split()

    if not confirmed:
        logger.info("[Maila] Event creation cancelled: %s", description)
        voice_io.speak("Event cancelled.", agent_name="Maila")
        return None

    body = {
        "summary": summary,
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()},
    }
    created = calendar.events().insert(calendarId="primary", body=body).execute()
    logger.info("[Maila] Created calendar event: %s", created.get("id"))
    voice_io.speak("Event added to your calendar.", agent_name="Maila")
    return created


def _parse_event_with_gemini(command: str) -> dict[str, str | None]:
    """Use Gemini to parse a natural-language event request into JSON."""
    now_local = datetime.now().astimezone().isoformat(timespec="seconds")
    prompt = (
        f"Current local datetime: {now_local}\n"
        "Extract the calendar event from this user request and return ONLY valid JSON "
        'with keys "summary" (string), "start_iso" (ISO-8601 with timezone offset), '
        'and "end_iso" (ISO-8601 string or null).\n'
        f"Request: {command}"
    )

    client = _get_gemini_client()
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    raw = (response.text or "").strip()
    data = json.loads(raw)
    if not isinstance(data, dict) or not data.get("summary") or not data.get("start_iso"):
        raise ValueError(f"Incomplete event JSON from Gemini: {raw}")
    return {
        "summary": str(data["summary"]),
        "start_iso": str(data["start_iso"]),
        "end_iso": str(data["end_iso"]) if data.get("end_iso") else None,
    }


def _schedule_from_command(
    command: str,
    confirm_callback: Callable[[str], bool] | None = None,
) -> dict | None:
    """Parse event details via Gemini and create the calendar event."""
    try:
        parsed = _parse_event_with_gemini(command)
    except Exception as exc:
        logger.error("[Maila] Failed to parse event request: %s", exc)
        voice_io.speak(
            "I could not understand the event details. Please include a title, date, and time.",
            agent_name="Maila",
        )
        return None

    return create_event(
        summary=parsed["summary"] or "New Event",
        start_iso=parsed["start_iso"] or "",
        end_iso=parsed["end_iso"],
        confirm_callback=confirm_callback,
    )


def handle(command: str) -> None:
    """Route an email or calendar command for Maila.

    Args:
        command: Transcribed user utterance routed to Maila.
    """
    normalized = command.strip().lower()
    if not normalized:
        voice_io.speak(
            "Would you like me to check your emails or your calendar?",
            agent_name="Maila",
        )
        return

    if any(kw in normalized for kw in _EMAIL_KEYWORDS):
        read_unread_emails()
        return

    is_create = any(trigger in normalized for trigger in _CREATE_EVENT_TRIGGERS)
    has_calendar_kw = any(kw in normalized for kw in _CALENDAR_KEYWORDS)

    if is_create and has_calendar_kw:
        _schedule_from_command(command)
        return

    if has_calendar_kw:
        list_upcoming_events()
        return

    voice_io.speak(
        "Would you like me to check your emails or your calendar?",
        agent_name="Maila",
    )


def _cli_confirm(description: str) -> bool:
    """Interactive y/N prompt used in CLI smoke-test mode."""
    answer = input(f"[Maila] Confirm adding '{description}'? [y/N]: ").strip().lower()
    return answer in {"y", "yes"}


def _main() -> None:
    parser = argparse.ArgumentParser(description="Phase 5 smoke test for Maila (comms_agent).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--emails", action="store_true", help="Summarize unread Gmail messages.")
    group.add_argument("--calendar", action="store_true", help="List upcoming calendar events.")
    group.add_argument(
        "--add-event",
        type=str,
        help='Parse and add a calendar event (e.g., --add-event "Meeting with team tomorrow at 3 PM").',
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.emails:
        summary = read_unread_emails()
        if summary:
            print(f"[Maila] {summary}")
    elif args.calendar:
        events = list_upcoming_events()
        print(f"[Maila] Found {len(events)} upcoming event(s).")
    elif args.add_event:
        created = _schedule_from_command(args.add_event, confirm_callback=_cli_confirm)
        print(f"[Maila] Created: {bool(created)}")


if __name__ == "__main__":
    _main()
