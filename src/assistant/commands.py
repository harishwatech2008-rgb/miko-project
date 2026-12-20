"""Safe desktop assistant commands, app launcher, and utility queries for Miko."""

from __future__ import annotations

import ctypes
import datetime as dt
import os
import re
import subprocess
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from src.assistant.app_discovery import find_installed_app
from src.assistant.automation import (
    RiskLevel,
    adjust_system_volume,
    control_media,
    find_user_files,
    manage_foreground_window,
    mouse_scroll,
    take_screenshot_file,
)
from src.assistant.reminders import ReminderManager, format_duration, parse_duration_seconds
from src.core.process import run_hidden
from src.personality.mood import MoodReaction


@dataclass(slots=True, frozen=True)
class AppEntry:
    """Whitelisted desktop application safe to launch on request."""

    key: str
    display_name: str
    command: list[str] | None = None
    uri: str | None = None
    aliases: tuple[str, ...] = ()


SAFE_APP_CATALOG: tuple[AppEntry, ...] = (
    AppEntry(
        key="notepad",
        display_name="Notepad",
        command=["notepad.exe"],
        aliases=("notepad", "text editor", "notes"),
    ),
    AppEntry(
        key="calculator",
        display_name="Calculator",
        command=["calc.exe"],
        aliases=("calculator", "calc"),
    ),
    AppEntry(
        key="paint",
        display_name="Paint",
        command=["mspaint.exe"],
        aliases=("paint", "mspaint"),
    ),
    AppEntry(
        key="explorer",
        display_name="File Explorer",
        command=["explorer.exe"],
        aliases=("explorer", "file explorer", "files", "my computer"),
    ),
    AppEntry(
        key="terminal",
        display_name="Command Prompt",
        command=["cmd.exe"],
        aliases=("terminal", "command prompt", "cmd"),
    ),
    AppEntry(
        key="taskmgr",
        display_name="Task Manager",
        command=["taskmgr.exe"],
        aliases=("task manager", "taskmgr"),
    ),
    AppEntry(
        key="settings",
        display_name="Windows Settings",
        uri="ms-settings:",
        aliases=("settings", "windows settings"),
    ),
    AppEntry(
        key="chrome",
        display_name="Google Chrome",
        command=["cmd", "/c", "start", "", "chrome"],
        aliases=("chrome", "google chrome", "browser"),
    ),
    AppEntry(
        key="edge",
        display_name="Microsoft Edge",
        command=["cmd", "/c", "start", "", "msedge"],
        aliases=("edge", "microsoft edge"),
    ),
    AppEntry(
        key="vscode",
        display_name="VS Code",
        command=["cmd", "/c", "start", "", "code"],
        aliases=("vs code", "vscode", "visual studio code", "code"),
    ),
    AppEntry(
        key="whatsapp",
        display_name="WhatsApp",
        uri="whatsapp:",
        aliases=("whatsapp", "whats app", "whatsapp desktop"),
    ),
)


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def get_battery_status_text() -> str:
    """Query Windows battery percentage and charging status cleanly."""
    try:
        status = _SYSTEM_POWER_STATUS()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
        if not ok:
            return "I couldn't read the system battery status right now."
        pct = status.BatteryLifePercent
        plugged = status.ACLineStatus == 1
        if pct == 255:
            return "Looks like this PC has no battery (running on AC power)!"
        state = "plugged in and charging" if plugged else "on battery"
        return f"Battery is at {pct}% ({state})!"
    except Exception:  # noqa: BLE001
        return "Battery status isn't available on this environment."


def resolve_whitelisted_app(query: str) -> AppEntry | None:
    """Match a user app request against SAFE_APP_CATALOG."""
    lower = query.lower().strip()
    for entry in SAFE_APP_CATALOG:
        for alias in entry.aliases:
            if re.search(rf"\b{re.escape(alias)}\b", lower):
                return entry
    return None


@dataclass(slots=True, frozen=True)
class PendingAction:
    """An external action awaiting user confirmation before execution."""

    prompt_text: str
    execute: Callable[[], MoodReaction]
    risk: RiskLevel = RiskLevel.MEDIUM


@dataclass(slots=True, frozen=True)
class AssistantResult:
    """Outcome from AssistantEngine.try_handle()."""

    handled: bool
    reaction: MoodReaction | None = None
    pending_confirmation: PendingAction | None = None


def _launch_whatsapp() -> bool:
    """Discover and launch WhatsApp Desktop (UWP/protocol), falling back to WhatsApp Web."""
    try:
        proc = run_hidden(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$p = Get-AppxPackage -Name '*WhatsApp*' | Select-Object -First 1; "
                "if ($p) { $id = ($p.PackageFamilyName + '!App'); "
                "Start-Process ('shell:AppsFolder\\' + $id); 'OK' } else { 'MISSING' }",
            ],
            timeout=10,
        )
        if proc.returncode == 0 and "OK" in proc.stdout:
            return True
    except Exception:  # noqa: BLE001
        pass
    if QDesktopServices.openUrl(QUrl("whatsapp:")):
        return True
    QDesktopServices.openUrl(QUrl("https://web.whatsapp.com"))
    return False


def _default_app_launcher(entry: AppEntry) -> None:
    if entry.key == "whatsapp":
        _launch_whatsapp()
        return
    if entry.uri:
        target_path = Path(entry.uri)
        if target_path.exists():
            os.startfile(str(target_path))  # type: ignore[attr-defined]
            return
        QDesktopServices.openUrl(QUrl(entry.uri))
        return
    if entry.command:
        kwargs: dict[str, object] = {}
        if len(entry.command) >= 3 and entry.command[0].lower() == "cmd" and entry.command[1] == "/c":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        subprocess.Popen(entry.command, shell=False, **kwargs)  # type: ignore[arg-type]


def _default_url_opener(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


class AssistantEngine:
    """Parses and executes safe desktop assistant commands with optional confirmation."""

    def __init__(
        self,
        reminders: ReminderManager,
        enabled: bool = True,
        confirm_actions: bool = True,
        app_launcher: Callable[[AppEntry], None] | None = None,
        url_opener: Callable[[str], None] | None = None,
        screen_explainer: Callable[[bool], str] | None = None,
        focus_handler: Callable[[float | None, bool], str] | None = None,
        screenshot_dir: Path | None = None,
    ) -> None:
        self._reminders = reminders
        self.enabled = enabled
        self.confirm_actions = confirm_actions
        self._app_launcher = app_launcher or _default_app_launcher
        self._url_opener = url_opener or _default_url_opener
        self._screen_explainer = screen_explainer
        self._focus_handler = focus_handler
        self._screenshot_dir = screenshot_dir or (Path.home() / "Pictures" / "Miko Screenshots")
        self._last_app_key: str | None = None

    def try_handle(self, user_text: str) -> AssistantResult:
        """Attempt to handle `user_text` as a desktop assistant command."""
        if not self.enabled:
            return AssistantResult(handled=False)

        cleaned = re.sub(r"\s+", " ", user_text).strip()
        if not cleaned:
            return AssistantResult(handled=False)
        lower = cleaned.lower()

        # 1. List / cancel reminders
        if any(p in lower for p in ("list reminders", "my reminders", "show reminders", "pending reminders")):
            pending = self._reminders.list_pending()
            if not pending:
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(
                        expression="curious",
                        line="You have no pending reminders right now!",
                        mood_label="Helpful",
                        duration_sec=2.8,
                    ),
                )
            now = time.time()
            items = [
                f"{item.message} (in {format_duration(max(1.0, item.due_at - now))})"
                for item in pending[:3]
            ]
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"Pending reminders ({len(pending)}): " + "; ".join(items),
                    mood_label="Helpful",
                    duration_sec=3.6,
                ),
            )

        if any(p in lower for p in ("cancel reminders", "clear reminders", "delete reminders")):
            cleared = self._reminders.clear_pending()
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"Cleared {cleared} pending reminder(s) for you!",
                    mood_label="Helpful",
                    duration_sec=2.6,
                ),
            )

        # 2. Schedule reminder / timer
        if re.search(r"\b(remind\s+me|set\s+(?:a\s+)?timer|timer\s+for)\b", lower):
            delay_sec = parse_duration_seconds(cleaned)
            if delay_sec is None:
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(
                        expression="curious",
                        line="Tell me how long! For example: 'remind me in 10 minutes to stretch'.",
                        mood_label="Helpful",
                        duration_sec=3.2,
                    ),
                )
            msg = self._extract_reminder_message(cleaned)
            item = self._reminders.add_reminder(msg, delay_sec)
            friendly = format_duration(delay_sec)
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"Got it! I'll remind you in {friendly}: {item.message}",
                    mood_label="Helpful",
                    duration_sec=3.2,
                    action_hint="tap_fx",
                ),
            )

        # 3. Current time / date
        if re.search(r"\b(what\s+time\s+is\s+it|current\s+time|tell\s+me\s+the\s+time)\b", lower):
            now_str = dt.datetime.now().strftime("%I:%M %p").lstrip("0")
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"It's {now_str} right now!",
                    mood_label="Helpful",
                    duration_sec=2.8,
                ),
            )

        if re.search(r"\b(what(?:'s|\s+is)\s+(?:the\s+)?date|what\s+day\s+is\s+it|today'?s\s+date)\b", lower):
            today_str = dt.datetime.now().strftime("%A, %B %d, %Y")
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"Today is {today_str}!",
                    mood_label="Helpful",
                    duration_sec=2.8,
                ),
            )

        # 4. Battery status
        if re.search(r"\b(battery|power\s+status|charging)\b", lower) and "?" in cleaned or lower in (
            "battery",
            "battery status",
            "check battery",
        ):
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="curious",
                    line=get_battery_status_text(),
                    mood_label="Helpful",
                    duration_sec=3.2,
                ),
            )

        # 4b. Focus / Wellbeing voice controls
        if self._focus_handler is not None:
            if any(p in lower for p in ("stop reminding me for today", "mute reminders today", "no more reminders today")):
                reply = self._focus_handler(None, True)
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(expression="happy_wink", line=reply, mood_label="Caring", duration_sec=3.0),
                )
            if any(p in lower for p in ("don't disturb", "do not disturb", "focus mode", "i'm studying", "i am studying")):
                dur_sec = parse_duration_seconds(cleaned) or 3600
                reply = self._focus_handler(dur_sec / 60.0, False)
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(expression="happy_wink", line=reply, mood_label="Caring", duration_sec=3.0),
                )

        # 4c. Screen awareness & error reading
        if self._screen_explainer is not None:
            if re.search(r"\b(what(?:'s|\s+is)\s+(?:happening\s+)?on\s+my\s+screen|explain\s+(?:what\s+is\s+)?on\s+my\s+screen)\b", lower):
                summary = self._screen_explainer(False)
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(expression="curious", line=summary, mood_label="Observant", duration_sec=4.2),
                )
            if re.search(r"\b(read\s+that\s+error|fix\s+this\s+error|what(?:'s|\s+is)\s+that\s+error)\b", lower):
                summary = self._screen_explainer(True)
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(expression="curious", line=summary, mood_label="Helpful", duration_sec=4.4),
                )

        # 4d. Volume, screenshot, scroll, window management, file search
        if re.search(r"\b(increase|raise|turn\s+up)\s+(?:the\s+)?volume\b", lower):
            msg = adjust_system_volume("up", steps=4)
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=msg, mood_label="Helpful", duration_sec=2.2))
        if re.search(r"\b(decrease|lower|turn\s+down)\s+(?:the\s+)?volume\b", lower):
            msg = adjust_system_volume("down", steps=4)
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=msg, mood_label="Helpful", duration_sec=2.2))
        if re.search(r"\bmute\s+(?:the\s+)?volume\b", lower):
            msg = adjust_system_volume("mute")
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=msg, mood_label="Helpful", duration_sec=2.2))

        if re.search(r"\b(play|pause|resume)\s+(?:music|media|video|playback)\b|^play\s+pause$", lower):
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=control_media("play_pause"), mood_label="Helpful", duration_sec=2.0))
        if re.search(r"\b(next|skip)\s+(?:track|song|music)\b", lower):
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=control_media("next"), mood_label="Helpful", duration_sec=2.0))
        if re.search(r"\b(previous|prev|last)\s+(?:track|song|music)\b", lower):
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line=control_media("prev"), mood_label="Helpful", duration_sec=2.0))

        if re.search(r"\b(take\s+(?:a\s+)?screenshot|capture\s+screen)\b", lower):
            shot = take_screenshot_file(self._screenshot_dir)
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=f"Snapped a screenshot! Saved to {shot.name}.",
                    mood_label="Helpful",
                    duration_sec=3.0,
                    action_hint="tap_fx",
                ),
            )

        if re.search(r"\bscroll\s+down\b", lower):
            mouse_scroll(-4)
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line="Scrolled down!", mood_label="Helpful", duration_sec=1.6))
        if re.search(r"\bscroll\s+up\b", lower):
            mouse_scroll(4)
            return AssistantResult(handled=True, reaction=MoodReaction(expression="happy_wink", line="Scrolled up!", mood_label="Helpful", duration_sec=1.6))

        win_match = re.search(r"\b(minimize|maximize|restore|close)\s+(?:that\s+|this\s+|the\s+)?window\b", lower)
        if win_match:
            act = win_match.group(1)
            if act == "close" and self.confirm_actions:
                return AssistantResult(
                    handled=True,
                    pending_confirmation=PendingAction(
                        prompt_text="Allow Miko to close the active window?",
                        execute=lambda: MoodReaction(
                            expression="happy_wink",
                            line=manage_foreground_window("close"),
                            mood_label="Helpful",
                            duration_sec=2.4,
                        ),
                        risk=RiskLevel.MEDIUM,
                    ),
                )
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(
                    expression="happy_wink",
                    line=manage_foreground_window(act),
                    mood_label="Helpful",
                    duration_sec=2.2,
                ),
            )

        find_match = re.match(r"^(?:please\s+)?(?:find|locate)\s+(?:my\s+)?(.+)$", lower)
        if find_match:
            q = find_match.group(1).strip(" ?.")
            if q in ("pdf", "my pdf"):
                q = ".pdf"
            found = find_user_files(q, max_results=3)
            if not found:
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(expression="curious", line=f"I couldn't find any file matching '{q}' in Desktop, Documents, or Downloads.", mood_label="Helpful", duration_sec=3.2),
                )
            names = ", ".join(p.name for p in found)
            return AssistantResult(
                handled=True,
                reaction=MoodReaction(expression="excited", line=f"Found: {names}", mood_label="Helpful", duration_sec=3.6),
            )

        # 5. Safe whitelisted + dynamically discovered Windows app launch
        cleaned_launch = re.sub(r"\s+instead$", "", lower).strip()
        launch_match = re.match(r"^(?:please\s+)?(?:open|launch|start)\s+(.+)$", cleaned_launch)
        if launch_match:
            target_phrase = launch_match.group(1).strip()
            entry = resolve_whitelisted_app(target_phrase)
            if entry is None:
                discovered = find_installed_app(target_phrase)
                if discovered is not None:
                    entry = AppEntry(
                        key=discovered.name.lower().replace(" ", "_"),
                        display_name=discovered.name,
                        uri=discovered.launch_target,
                    )
            if entry is None:
                supported = ", ".join(e.display_name for e in SAFE_APP_CATALOG)
                return AssistantResult(
                    handled=True,
                    reaction=MoodReaction(
                        expression="curious",
                        line=f"I couldn't find '{target_phrase}'. I can safely open: {supported}.",
                        mood_label="Helpful",
                        duration_sec=3.4,
                    ),
                )

            def _do_launch(app: AppEntry = entry) -> MoodReaction:
                self._app_launcher(app)
                return MoodReaction(
                    expression="excited",
                    line=f"Opening {app.display_name} for you!",
                    mood_label="Helpful",
                    duration_sec=2.8,
                    action_hint="tap_fx",
                )

            if self.confirm_actions:
                return AssistantResult(
                    handled=True,
                    pending_confirmation=PendingAction(
                        prompt_text=f"Allow Miko to open {entry.display_name}?",
                        execute=_do_launch,
                    ),
                )
            return AssistantResult(handled=True, reaction=_do_launch())

        # 6. Safe web search
        search_match = re.match(
            r"^(?:please\s+)?(?:search(?:\s+for|\s+the\s+web\s+for)?|google)\s+(.+)$",
            cleaned,
            flags=re.IGNORECASE,
        )
        if search_match:
            query = search_match.group(1).strip(" \"'")
            if query:
                url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"

                def _do_search(q: str = query, target_url: str = url) -> MoodReaction:
                    self._url_opener(target_url)
                    return MoodReaction(
                        expression="curious",
                        line=f"Opening a web search for '{q}'!",
                        mood_label="Helpful",
                        duration_sec=2.8,
                        action_hint="tap_fx",
                    )

                if self.confirm_actions:
                    return AssistantResult(
                        handled=True,
                        pending_confirmation=PendingAction(
                            prompt_text=f"Allow Miko to open your browser and search for:\n'{query}'?",
                            execute=_do_search,
                        ),
                    )
                return AssistantResult(handled=True, reaction=_do_search())

        return AssistantResult(handled=False)

    @staticmethod
    def _extract_reminder_message(cleaned: str) -> str:
        # Remove leading command words and duration phrases to keep the task text clean
        stripped = re.sub(
            r"^(?:please\s+)?(?:remind\s+me|set\s+(?:a\s+)?timer(?:\s+for)?|timer\s+for)\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(
            r"\b(?:in\s+)?\d+(?:\.\d+)?\s*(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b",
            "",
            stripped,
            flags=re.IGNORECASE,
        )
        stripped = re.sub(r"^\s*(?:to|for|about)\b\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s+", " ", stripped).strip(" .!?,")
        return stripped or "Timer finished!"
