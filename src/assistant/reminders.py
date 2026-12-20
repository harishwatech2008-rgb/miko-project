"""Persistent SQLite reminders and timers for Project Miko (Phase 9)."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal


@dataclass(slots=True, frozen=True)
class ReminderItem:
    """A scheduled reminder stored in SQLite."""

    id: int
    message: str
    due_at: float
    created_at: float
    completed: bool = False


def parse_duration_seconds(text: str) -> float | None:
    """Parse human durations like '10 minutes', '30s', '1.5 hours' into seconds."""
    pattern = re.compile(
        r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b",
        flags=re.IGNORECASE,
    )
    matches = list(pattern.finditer(text))
    if not matches:
        return None

    total = 0.0
    for match in matches:
        value = float(match.group(1))
        unit = match.group(2).lower()
        if unit.startswith("h"):
            total += value * 3600.0
        elif unit.startswith("m"):
            total += value * 60.0
        else:
            total += value
    return total if total > 0.0 else None


def format_duration(seconds: float) -> str:
    """Format a duration in seconds into a concise friendly string."""
    secs = max(1, int(round(seconds)))
    hours, rem = divmod(secs, 3600)
    mins, rem_secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if mins:
        parts.append(f"{mins}m")
    if rem_secs or not parts:
        parts.append(f"{rem_secs}s")
    return " ".join(parts)


class ReminderManager(QObject):
    """Persists reminders in SQLite and emits `reminder_due` when due."""

    reminder_due = Signal(object)  # ReminderItem

    def __init__(self, db_path: Path | None = None, poll_interval_ms: int = 1000) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._closed = False
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn_target = str(db_path)
        else:
            conn_target = ":memory:"
        self._conn = sqlite3.connect(conn_target, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

        self._timer = QTimer(self)
        self._timer.setInterval(max(100, poll_interval_ms))
        self._timer.timeout.connect(self.check_due_reminders)
        self._timer.start()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    due_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.commit()

    def add_reminder(self, message: str, delay_seconds: float) -> ReminderItem:
        """Schedule and persist a reminder `delay_seconds` from now."""
        cleaned = re.sub(r"\s+", " ", message).strip() or "Time is up!"
        now = time.time()
        due_at = now + max(1.0, float(delay_seconds))
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO reminders (message, due_at, created_at, completed)
                VALUES (?, ?, ?, 0)
                """,
                (cleaned, due_at, now),
            )
            self._conn.commit()
            rid = int(cur.lastrowid)
        return ReminderItem(id=rid, message=cleaned, due_at=due_at, created_at=now, completed=False)

    def list_pending(self) -> list[ReminderItem]:
        """Return all uncompleted reminders ordered by due time."""
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                """
                SELECT id, message, due_at, created_at, completed
                FROM reminders
                WHERE completed = 0
                ORDER BY due_at ASC
                """
            ).fetchall()
        return [
            ReminderItem(
                id=int(r["id"]),
                message=str(r["message"]),
                due_at=float(r["due_at"]),
                created_at=float(r["created_at"]),
                completed=bool(r["completed"]),
            )
            for r in rows
        ]

    def clear_pending(self) -> int:
        """Cancel all pending reminders; returns number of cleared items."""
        with self._lock:
            cur = self._conn.execute("UPDATE reminders SET completed = 1 WHERE completed = 0")
            self._conn.commit()
            return int(cur.rowcount)

    def check_due_reminders(self, now: float | None = None) -> list[ReminderItem]:
        """Mark any due reminders completed and emit `reminder_due` for each."""
        ts = time.time() if now is None else float(now)
        due_items: list[ReminderItem] = []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, message, due_at, created_at
                FROM reminders
                WHERE completed = 0 AND due_at <= ?
                ORDER BY due_at ASC
                """,
                (ts,),
            ).fetchall()
            if rows:
                ids = [(int(r["id"]),) for r in rows]
                self._conn.executemany("UPDATE reminders SET completed = 1 WHERE id = ?", ids)
                self._conn.commit()
                due_items = [
                    ReminderItem(
                        id=int(r["id"]),
                        message=str(r["message"]),
                        due_at=float(r["due_at"]),
                        created_at=float(r["created_at"]),
                        completed=True,
                    )
                    for r in rows
                ]

        for item in due_items:
            self.reminder_due.emit(item)
        return due_items

    def shutdown(self) -> None:
        """Stop the polling timer and close SQLite cleanly."""
        self._timer.stop()
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()
