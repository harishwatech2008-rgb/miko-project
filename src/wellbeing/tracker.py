"""Personal Care & Digital Wellbeing Intelligence System for Project Miko."""

from __future__ import annotations

import ctypes
import datetime as dt
import json
import random
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def get_system_idle_seconds() -> float:
    """Return seconds since last keyboard/mouse input on Windows (0.0 on fallback)."""
    if sys.platform != "win32":
        return 0.0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick_ms = ctypes.windll.kernel32.GetTickCount()
            elapsed_ms = (tick_ms - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
    except Exception:  # noqa: BLE001
        pass
    return 0.0


@dataclass(slots=True, frozen=True)
class WellbeingReminder:
    """A caring, friend-like wellbeing nudge from Miko."""

    tier: str  # "1h" | "2h" | "4h" | "8h" | "late_night" | "welcome_back" | "custom"
    message: str
    expression: str
    cat_sound: str | None = None


@dataclass(slots=True, frozen=True)
class WellbeingStats:
    """Summary of local computer usage and break statistics."""

    today_active_sec: float
    continuous_sec: float
    breaks_today: int
    top_apps: list[tuple[str, float]]
    weekly_active_sec: float
    focus_remaining_sec: float
    muted_today: bool


class WellbeingTracker:
    """Monitors active vs idle usage, app time, breaks, and triggers adaptive reminders."""

    IDLE_THRESHOLD_SEC = 120.0  # >2 min without input = unattended/idle
    BREAK_RESET_IDLE_SEC = 180.0  # >=3 min idle counts as taking a break

    def __init__(
        self,
        db_path: Path | None = None,
        enabled: bool = True,
        rng: random.Random | None = None,
    ) -> None:
        self.enabled = enabled
        self._rng = rng or random.Random()
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._init_schema()

        self._today = dt.date.today().isoformat()
        self._continuous_sec = 0.0
        self._today_active_sec = 0.0
        self._breaks_today = 0
        self._was_on_break = False
        self._fired_tiers: set[str] = set()
        self._ignored_count = 0
        self._cooldown_until = 0.0
        self._focus_until = 0.0
        self._muted_date: str | None = None
        self._late_night_notified_date: str | None = None
        self._last_flush = time.monotonic()
        self._pending_app_sec: dict[str, float] = {}

        self._load_today()

    def _init_schema(self) -> None:
        if self._conn is None:
            return
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS wellbeing_daily (
                    day TEXT PRIMARY KEY,
                    active_sec REAL NOT NULL DEFAULT 0,
                    breaks_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS wellbeing_app_usage (
                    day TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    active_sec REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (day, app_name)
                );
                """
            )
            self._conn.commit()

    def _load_today(self) -> None:
        if self._conn is None:
            return
        with self._lock:
            row = self._conn.execute(
                "SELECT active_sec, breaks_count FROM wellbeing_daily WHERE day = ?",
                (self._today,),
            ).fetchone()
            if row:
                self._today_active_sec = float(row["active_sec"])
                self._breaks_today = int(row["breaks_count"])

    def _flush_to_db(self) -> None:
        if self._conn is None:
            return
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO wellbeing_daily (day, active_sec, breaks_count)
                VALUES (?, ?, ?)
                ON CONFLICT(day) DO UPDATE SET
                    active_sec = excluded.active_sec,
                    breaks_count = excluded.breaks_count
                """,
                (self._today, self._today_active_sec, self._breaks_today),
            )
            for app_name, sec in self._pending_app_sec.items():
                if sec <= 0:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO wellbeing_app_usage (day, app_name, active_sec)
                    VALUES (?, ?, ?)
                    ON CONFLICT(day, app_name) DO UPDATE SET
                        active_sec = wellbeing_app_usage.active_sec + excluded.active_sec
                    """,
                    (self._today, app_name, sec),
                )
            self._pending_app_sec.clear()
            self._conn.commit()

    def set_focus_mode(self, minutes: float) -> None:
        """Pause all wellbeing and autonomous interruptions for `minutes`."""
        self._focus_until = time.time() + max(0.0, minutes * 60.0)

    def clear_focus_mode(self) -> None:
        self._focus_until = 0.0

    def is_focus_active(self) -> bool:
        return time.time() < self._focus_until

    def mute_today(self) -> None:
        self._muted_date = dt.date.today().isoformat()

    def unmute(self) -> None:
        self._muted_date = None

    def is_muted_today(self) -> bool:
        return self._muted_date == dt.date.today().isoformat()

    def dismiss_reminder(self, cooldown_minutes: float = 20.0) -> str:
        """Record that user dismissed a reminder and apply a respectful cooldown."""
        self._ignored_count += 1
        self._cooldown_until = time.time() + cooldown_minutes * 60.0
        if self._ignored_count >= 2:
            return "Okay, boss, one more break reminder and I'm sitting on your keyboard."
        return "Okay~ I'll let you focus for a bit, just don't forget to blink!"

    def step(
        self,
        dt_sec: float,
        *,
        active_app: str = "Desktop",
        suppress_interruptions: bool = False,
        idle_seconds: float | None = None,
        now_dt: dt.datetime | None = None,
    ) -> WellbeingReminder | None:
        """Advance usage timers and return a WellbeingReminder if appropriate."""
        if not self.enabled or dt_sec <= 0:
            return None

        today_str = (now_dt.date() if now_dt else dt.date.today()).isoformat()
        if today_str != self._today:
            self._flush_to_db()
            self._today = today_str
            self._today_active_sec = 0.0
            self._breaks_today = 0
            self._fired_tiers.clear()

        sys_idle = idle_seconds if idle_seconds is not None else get_system_idle_seconds()

        # Detect unattended computer / break taken
        if sys_idle >= self.IDLE_THRESHOLD_SEC:
            if sys_idle >= self.BREAK_RESET_IDLE_SEC and self._continuous_sec >= 600.0:
                self._was_on_break = True
                self._breaks_today += 1
                self._continuous_sec = 0.0
                self._fired_tiers.clear()
                self._ignored_count = 0
                self._flush_to_db()
            return None

        # User is actively using the computer
        welcome_reminder: WellbeingReminder | None = None
        if self._was_on_break:
            self._was_on_break = False
            if not suppress_interruptions and not self.is_focus_active():
                welcome_reminder = WellbeingReminder(
                    tier="welcome_back",
                    message=self._rng.choice([
                        "Welcome back! Did you miss me?",
                        "Finallyyyyy! Proud of you for taking a break!",
                    ]),
                    expression="joyful",
                    cat_sound="happy",
                )

        self._today_active_sec += dt_sec
        self._continuous_sec += dt_sec
        app_key = (active_app or "Desktop").strip()[:60]
        self._pending_app_sec[app_key] = self._pending_app_sec.get(app_key, 0.0) + dt_sec

        if time.monotonic() - self._last_flush >= 30.0:
            self._flush_to_db()
            self._last_flush = time.monotonic()

        if welcome_reminder is not None:
            return welcome_reminder

        if suppress_interruptions or self.is_focus_active() or self.is_muted_today():
            return None
        if time.time() < self._cooldown_until:
            return None

        # Check adaptive break milestones
        if self._continuous_sec >= 28800.0 and "8h" not in self._fired_tiers:
            self._fired_tiers.add("8h")
            self._cooldown_until = time.time() + 1800.0
            return WellbeingReminder(
                tier="8h",
                message="You've been using your laptop for almost 8+ hours. Please take a proper break — your eyes and body deserve some rest.",
                expression="sad",
                cat_sound="meow",
            )
        if self._continuous_sec >= 14400.0 and "4h" not in self._fired_tiers:
            self._fired_tiers.add("4h")
            self._cooldown_until = time.time() + 1500.0
            return WellbeingReminder(
                tier="4h",
                message="Seriously? Four hours straight? Come on, let's take a break, drink some water, and stretch!",
                expression="begging",
                cat_sound="meow",
            )
        if self._continuous_sec >= 7200.0 and "2h" not in self._fired_tiers:
            self._fired_tiers.add("2h")
            self._cooldown_until = time.time() + 1200.0
            return WellbeingReminder(
                tier="2h",
                message="Bro, even I need to stretch. You've been sitting there forever! Stand up for two minutes?",
                expression="curious",
                cat_sound="curious",
            )
        if self._continuous_sec >= 3600.0 and "1h" not in self._fired_tiers:
            self._fired_tiers.add("1h")
            self._cooldown_until = time.time() + 1200.0
            return WellbeingReminder(
                tier="1h",
                message=self._rng.choice([
                    "Heyyy, you've been staring at that screen for an hour. Rest your eyes for 20 seconds?",
                    "Your laptop is getting more attention than me. Unbelievable! Tiny water & stretch break?",
                ]),
                expression="happy_wink",
                cat_sound="chirp",
            )

        # Late-night check (23:30 .. 04:30)
        cur_dt = now_dt or dt.datetime.now()
        if (cur_dt.hour >= 23 and cur_dt.minute >= 30) or cur_dt.hour < 4:
            if self._late_night_notified_date != self._today:
                self._late_night_notified_date = self._today
                self._cooldown_until = time.time() + 1800.0
                return WellbeingReminder(
                    tier="late_night",
                    message="Are we coding or trying to become nocturnal cats? Don't forget to get some sleep!",
                    expression="sleepy",
                    cat_sound="sleepy",
                )

        return None

    def get_stats(self) -> WellbeingStats:
        """Return current daily & weekly wellbeing statistics."""
        self._flush_to_db()
        top_apps: list[tuple[str, float]] = []
        weekly_sec = self._today_active_sec
        if self._conn is not None:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT app_name, active_sec FROM wellbeing_app_usage WHERE day = ? ORDER BY active_sec DESC LIMIT 5",
                    (self._today,),
                ).fetchall()
                top_apps = [(str(r["app_name"]), float(r["active_sec"])) for r in rows]

                week_start = (dt.date.today() - dt.timedelta(days=6)).isoformat()
                wrow = self._conn.execute(
                    "SELECT COALESCE(SUM(active_sec), 0) AS total FROM wellbeing_daily WHERE day >= ?",
                    (week_start,),
                ).fetchone()
                if wrow:
                    weekly_sec = float(wrow["total"])

        return WellbeingStats(
            today_active_sec=self._today_active_sec,
            continuous_sec=self._continuous_sec,
            breaks_today=self._breaks_today,
            top_apps=top_apps,
            weekly_active_sec=weekly_sec,
            focus_remaining_sec=max(0.0, self._focus_until - time.time()),
            muted_today=self.is_muted_today(),
        )

    def export_json(self, out_path: Path) -> Path:
        """Export local wellbeing history to a JSON file."""
        self._flush_to_db()
        data: dict[str, object] = {"daily": [], "app_usage": []}
        if self._conn is not None:
            with self._lock:
                data["daily"] = [
                    dict(r)
                    for r in self._conn.execute("SELECT * FROM wellbeing_daily ORDER BY day DESC").fetchall()
                ]
                data["app_usage"] = [
                    dict(r)
                    for r in self._conn.execute("SELECT * FROM wellbeing_app_usage ORDER BY day DESC, active_sec DESC").fetchall()
                ]
        out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return out_path

    def clear_history(self) -> None:
        """Delete all stored wellbeing usage history."""
        self._today_active_sec = 0.0
        self._continuous_sec = 0.0
        self._breaks_today = 0
        self._pending_app_sec.clear()
        if self._conn is not None:
            with self._lock:
                self._conn.execute("DELETE FROM wellbeing_daily")
                self._conn.execute("DELETE FROM wellbeing_app_usage")
                self._conn.commit()

    def close(self) -> None:
        self._flush_to_db()
        if self._conn is not None:
            with self._lock:
                self._conn.close()
                self._conn = None
