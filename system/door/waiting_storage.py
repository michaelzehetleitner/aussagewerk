"""Atomic publication and the shared lock for waiting-room lifecycle writes."""

from __future__ import annotations

import fcntl
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .store import StoreError


def check_room_paths(root: Path) -> None:
    """Do not follow a redirected waiting or harvested directory."""
    for name in ("waiting", "harvested"):
        path = Path(root) / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise StoreError(f"{name} must be a directory, not a symlink or file")


@contextmanager
def read_waiting_room(root: Path):
    """Keep a managed list's status consistent without creating any files."""
    check_room_paths(root)
    try:
        descriptor = os.open(
            Path(root) / "waiting" / ".waiting.lock",
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
    except FileNotFoundError:
        yield  # legacy room, before its first managed write
        return
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise StoreError("the waiting-room lock must be a regular file")
        fcntl.flock(descriptor, fcntl.LOCK_SH)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


@contextmanager
def lock_waiting_room(root: Path):
    """Serialize publication, answers and archival; only writing callers use this."""
    check_room_paths(root)
    room = Path(root) / "waiting"
    room.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(room / ".waiting.lock", flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise StoreError("the waiting-room lock must be a regular file")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def publish_note(path: Path, text: str) -> str | None:
    """Expose a completed, flushed note in one no-overwrite operation.

    The hard link is an atomic exclusive create on the same filesystem. An
    interrupted write leaves at most a hidden temporary file, never a partial
    visible note. The caller owns the waiting-room lock.
    """
    descriptor, temporary = tempfile.mkstemp(
        prefix=".waiting-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError as error:
            return f"the complete list is visible but directory durability could not be confirmed: {error}"
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            # Cleanup must not turn a completed, durable publication into an
            # apparent refusal. A hidden leftover is safe to remove later.
            pass
    return None
