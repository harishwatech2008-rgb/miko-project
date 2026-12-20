"""Win32 active window inspection, activity classification, and fullscreen detection."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True, frozen=True)
class ActiveWindowInfo:
    """Metadata about a visible desktop window."""

    hwnd: int
    title: str
    process_name: str
    rect: tuple[int, int, int, int]  # (left, top, right, bottom)
    is_fullscreen: bool
    category: str  # "coding"|"browsing"|"video"|"gaming"|"meeting"|"document"|"desktop"


def classify_activity(process_name: str, title: str) -> str:
    """Classify user activity from process name and window title."""
    proc = process_name.lower()
    t = title.lower()

    if any(k in proc for k in ("code.exe", "devenv.exe", "pycharm", "idea64", "windsurf", "cursor", "antigravity")) or any(
        k in t for k in ("visual studio code", "pycharm", ".py -", ".c -", ".cpp -", ".ts -")
    ):
        return "coding"
    if any(k in proc for k in ("zoom.exe", "teams.exe", "ms-teams.exe", "webex")) or any(
        k in t for k in ("zoom meeting", "google meet", "microsoft teams")
    ):
        return "meeting"
    if any(k in t for k in ("youtube", "netflix", "prime video", "twitch", "vlc", "media player")) or "vlc.exe" in proc:
        return "video"
    if any(k in proc for k in ("steam", "valorant", "cs2", "minecraft", "eldenring", "fortnite", "roblox")):
        return "gaming"
    if any(k in proc for k in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")):
        return "browsing"
    if any(k in proc for k in ("winword.exe", "excel.exe", "powerpnt.exe", "acrord32.exe", "notepad.exe", "obsidian.exe")):
        return "document"
    return "desktop"


def _get_process_name(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    pid = wt.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wt.DWORD(512)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
    return ""


def _get_window_title(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _is_window_fullscreen(hwnd: int, rect: tuple[int, int, int, int], proc: str) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    if proc.lower() in ("explorer.exe", "shellexperiencehost.exe", "searchhost.exe"):
        return False
    try:
        monitor = ctypes.windll.user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not monitor:
            return False

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.DWORD),
                ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD),
            ]

        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
            m = mi.rcMonitor
            return (
                rect[0] <= m.left + 2
                and rect[1] <= m.top + 2
                and rect[2] >= m.right - 2
                and rect[3] >= m.bottom - 2
            )
    except Exception:  # noqa: BLE001
        pass
    return False


def get_active_window_info() -> ActiveWindowInfo:
    """Return metadata about the current foreground window on Windows."""
    if sys.platform != "win32":
        return ActiveWindowInfo(0, "Desktop", "", (0, 0, 1920, 1080), False, "desktop")
    try:
        hwnd = int(ctypes.windll.user32.GetForegroundWindow())
        if not hwnd:
            return ActiveWindowInfo(0, "Desktop", "", (0, 0, 1920, 1080), False, "desktop")
        r = wt.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        rect = (r.left, r.top, r.right, r.bottom)
        title = _get_window_title(hwnd) or "Desktop"
        proc = _get_process_name(hwnd)
        full = _is_window_fullscreen(hwnd, rect, proc)
        cat = classify_activity(proc, title)
        return ActiveWindowInfo(
            hwnd=hwnd,
            title=title,
            process_name=proc,
            rect=rect,
            is_fullscreen=full,
            category=cat,
        )
    except Exception:  # noqa: BLE001
        return ActiveWindowInfo(0, "Desktop", "", (0, 0, 1920, 1080), False, "desktop")
