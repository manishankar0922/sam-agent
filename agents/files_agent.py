"""Vault — Sandboxed file management specialist sub-agent.

Responsibilities:
- Creates, lists, and safely deletes files strictly inside `AGENT_WORKSPACE`
  (default: `~/agent_workspace`).
- Rejects any path traversal (`../`), escaping symlink, or absolute path
  outside the sandbox directory.
- Requires explicit confirmation before deleting any file, and moves deleted
  files to Trash (`send2trash`) or `AGENT_WORKSPACE/.trash/` (never `os.remove`).

Voice:
- Kokoro-82M voice ID: `am_michael` (deep, grounded voice)
- Output mode: Voice-only spoken replies via `voice_io.speak(..., agent_name="Vault")`.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import voice_io  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

logger = logging.getLogger(__name__)


def _get_workspace_root() -> Path:
    """Resolve and auto-create the sandboxed workspace directory."""
    raw = os.getenv("AGENT_WORKSPACE", "~/agent_workspace").strip() or "~/agent_workspace"
    root = Path(os.path.expanduser(raw)).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


WORKSPACE_ROOT: Path = _get_workspace_root()

_LIST_PHRASES = ("list files", "show files", "what files")
_CREATE_RE = re.compile(
    r"^(?:please\s+)?(?:create|make|new)\s+file\s+(.+)$",
    re.IGNORECASE,
)
_DELETE_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove)\s+file\s+(.+)$",
    re.IGNORECASE,
)


def _safe_path(relative_name: str) -> Path:
    """Resolve a path strictly inside `WORKSPACE_ROOT`, rejecting any escape.

    Args:
        relative_name: Relative file path within the workspace.

    Returns:
        Canonical `Path` guaranteed to be inside `WORKSPACE_ROOT`.

    Raises:
        ValueError: If the path is empty, targets the workspace root itself,
            or resolves outside `WORKSPACE_ROOT` (traversal, symlink, absolute).
    """
    cleaned = relative_name.strip()
    if not cleaned:
        voice_io.speak("Please provide a valid file name.", agent_name="Vault")
        raise ValueError("File name cannot be empty.")

    workspace = _get_workspace_root()
    candidate = (workspace / cleaned).resolve()

    if not candidate.is_relative_to(workspace):
        logger.warning("[Vault] Blocked sandbox escape attempt: %s -> %s", relative_name, candidate)
        voice_io.speak(
            "Access denied. That path is outside your workspace.",
            agent_name="Vault",
        )
        raise ValueError(f"Path '{relative_name}' escapes workspace '{workspace}'.")

    if candidate == workspace:
        voice_io.speak("Please specify a file name inside your workspace.", agent_name="Vault")
        raise ValueError("Cannot operate on the workspace root directory itself.")

    return candidate


def create_file(filename: str, content: str = "") -> Path:
    """Create a file (and any missing subdirectories) inside `AGENT_WORKSPACE`.

    Args:
        filename: Relative file path inside the workspace.
        content: Optional text content to write (UTF-8).

    Returns:
        The resolved `Path` of the created file.
    """
    target = _safe_path(filename)
    workspace = _get_workspace_root()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")

    rel_display = target.relative_to(workspace).as_posix()
    logger.info("[Vault] Created file: %s", target)
    voice_io.speak(f"Created {rel_display} in your workspace.", agent_name="Vault")
    return target


def list_files() -> list[str]:
    """List files inside `AGENT_WORKSPACE` and read them aloud concisely.

    Returns:
        Sorted list of relative file paths inside the workspace.
    """
    workspace = _get_workspace_root()
    trash_dir = workspace / ".trash"

    files: list[str] = []
    for path in sorted(workspace.rglob("*")):
        if path.is_dir():
            continue
        if path.is_relative_to(trash_dir):
            continue
        files.append(path.relative_to(workspace).as_posix())

    if not files:
        voice_io.speak("Your workspace folder is empty.", agent_name="Vault")
        return []

    spoken_list = ", ".join(files[:10])
    extra = f" and {len(files) - 10} more" if len(files) > 10 else ""
    voice_io.speak(
        f"Files in your workspace: {spoken_list}{extra}.",
        agent_name="Vault",
    )
    return files


def _move_to_trash(target: Path, workspace: Path) -> None:
    """Move a file to OS Trash via `send2trash`, or to `AGENT_WORKSPACE/.trash/`."""
    try:
        from send2trash import send2trash

        send2trash(str(target))
        logger.info("[Vault] Moved to system Trash: %s", target)
        return
    except ImportError:
        logger.debug("[Vault] send2trash not installed; using workspace .trash fallback.")
    except Exception as exc:
        logger.warning("[Vault] send2trash failed (%s); using workspace .trash fallback.", exc)

    trash_dir = workspace / ".trash"
    trash_dir.mkdir(parents=True, exist_ok=True)
    dest = trash_dir / target.name
    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = trash_dir / f"{target.stem}_{stamp}{target.suffix}"
    shutil.move(str(target), str(dest))
    logger.info("[Vault] Moved to workspace trash: %s", dest)


def delete_file(
    filename: str,
    confirm_callback: Callable[[str], bool] | None = None,
) -> bool:
    """Safely delete a file inside `AGENT_WORKSPACE` after explicit confirmation.

    Args:
        filename: Relative file path inside the workspace.
        confirm_callback: Optional callable receiving the relative filename and
            returning `True` to confirm deletion. When `None`, Vault asks aloud
            and listens for `"yes"` via `voice_io.listen(seconds=4)`.

    Returns:
        `True` if the file was moved to trash, `False` otherwise.
    """
    target = _safe_path(filename)
    workspace = _get_workspace_root()
    rel_display = target.relative_to(workspace).as_posix()

    if not target.exists() or target.is_dir():
        voice_io.speak(
            f"I could not find {rel_display} in your workspace.",
            agent_name="Vault",
        )
        return False

    if confirm_callback is not None:
        confirmed = bool(confirm_callback(rel_display))
    else:
        voice_io.speak(
            f"Are you sure you want to delete {rel_display}? Say yes to confirm.",
            agent_name="Vault",
        )
        reply = voice_io.listen(seconds=4).strip().lower()
        confirmed = "yes" in reply.split()

    if not confirmed:
        logger.info("[Vault] Deletion cancelled for %s.", rel_display)
        voice_io.speak("Deletion cancelled.", agent_name="Vault")
        return False

    _move_to_trash(target, workspace)
    voice_io.speak(f"Deleted {rel_display} safely.", agent_name="Vault")
    return True


def handle(command: str) -> None:
    """Route a file-management command for Vault.

    Args:
        command: Transcribed user utterance routed to Vault.
    """
    cleaned = command.strip()
    normalized = cleaned.lower()

    if any(phrase in normalized for phrase in _LIST_PHRASES):
        list_files()
        return

    create_match = _CREATE_RE.match(cleaned)
    if create_match:
        filename = create_match.group(1).strip(" .\"'")
        try:
            create_file(filename)
        except ValueError as exc:
            logger.warning("[Vault] %s", exc)
        return

    delete_match = _DELETE_RE.match(cleaned)
    if delete_match:
        filename = delete_match.group(1).strip(" .\"'")
        try:
            delete_file(filename)
        except ValueError as exc:
            logger.warning("[Vault] %s", exc)
        return

    voice_io.speak(
        "What file action would you like inside your workspace? You can create, list, or delete a file.",
        agent_name="Vault",
    )


def _cli_confirm(filename: str) -> bool:
    """Interactive y/N prompt used in CLI smoke-test mode."""
    answer = input(f"[Vault] Confirm delete '{filename}'? [y/N]: ").strip().lower()
    return answer in {"y", "yes"}


def _main() -> None:
    parser = argparse.ArgumentParser(description="Phase 4 smoke test for Vault (files_agent).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--create", type=str, help="Create a file inside AGENT_WORKSPACE.")
    group.add_argument("--list", action="store_true", help="List files inside AGENT_WORKSPACE.")
    group.add_argument("--delete", type=str, help="Safely delete a file with y/N confirmation.")
    group.add_argument(
        "--test-escape",
        action="store_true",
        help="Verify that path traversal ('../outside.txt') is blocked.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.create:
        path = create_file(args.create)
        print(f"[Vault] Created: {path}")
    elif args.list:
        files = list_files()
        print(f"[Vault] Files ({len(files)}): {files}")
    elif args.delete:
        deleted = delete_file(args.delete, confirm_callback=_cli_confirm)
        print(f"[Vault] Deleted: {deleted}")
    elif args.test_escape:
        try:
            _safe_path("../outside.txt")
        except ValueError as exc:
            print(f"[Vault] Escape blocked as expected: {exc}")
        else:
            raise SystemExit("ERROR: Sandbox failed to block '../outside.txt'!")


if __name__ == "__main__":
    _main()
