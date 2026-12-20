"""Secure, risk-classified Windows desktop, window, input, and file automation."""

from __future__ import annotations

import ctypes
import datetime as dt
import os
import sys
from enum import Enum
from pathlib import Path

from PIL import ImageGrab


class RiskLevel(str, Enum):
    """Security risk tier for desktop automation operations."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_KEYUP = 0x0002

_WM_SYSCOMMAND = 0x0112
_SC_MINIMIZE = 0xF020
_SC_MAXIMIZE = 0xF030
_SC_RESTORE = 0xF120
_SC_CLOSE = 0xF060


def adjust_system_volume(action: str, steps: int = 3) -> str:
    """Adjust Windows master volume ('up', 'down', or 'mute') via virtual key events."""
    if sys.platform != "win32":
        return "Volume control is only supported on Windows."
    act = action.lower().strip()
    if act == "mute":
        ctypes.windll.user32.keybd_event(_VK_VOLUME_MUTE, 0, 0, 0)
        ctypes.windll.user32.keybd_event(_VK_VOLUME_MUTE, 0, _KEYEVENTF_KEYUP, 0)
        return "Toggled mute!"
    vk = _VK_VOLUME_UP if act == "up" else _VK_VOLUME_DOWN
    for _ in range(max(1, min(10, steps))):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
    return "Turned the volume up!" if act == "up" else "Turned the volume down!"


def manage_foreground_window(action: str) -> str:
    """Minimize, maximize, restore, or close the active foreground window."""
    if sys.platform != "win32":
        return "Window management is only supported on Windows."
    hwnd = int(ctypes.windll.user32.GetForegroundWindow())
    if not hwnd:
        return "No active window found."
    act = action.lower().strip()
    cmd_map = {
        "minimize": _SC_MINIMIZE,
        "maximize": _SC_MAXIMIZE,
        "restore": _SC_RESTORE,
        "close": _SC_CLOSE,
    }
    sc = cmd_map.get(act)
    if sc is None:
        return f"Unknown window action: {action}"
    ctypes.windll.user32.PostMessageW(hwnd, _WM_SYSCOMMAND, sc, 0)
    return f"Window {act}d!"


def take_screenshot_file(out_dir: Path) -> Path:
    """Capture the desktop to a timestamped PNG in `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    target = out_dir / f"miko_screenshot_{ts}.png"
    img = ImageGrab.grab(all_screens=False)
    img.save(target, format="PNG")
    return target


def find_user_files(query: str, max_results: int = 6, extra_roots: list[Path] | None = None) -> list[Path]:
    """Safely search user Documents, Desktop, Downloads, and optional roots for matching files."""
    q = query.lower().strip()
    if not q:
        return []

    home = Path.home()
    roots = [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
    ]
    if extra_roots:
        roots.extend(extra_roots)

    matches: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                # Skip hidden / heavy dependency folders
                dirnames[:] = [
                    d for d in dirnames
                    if not d.startswith(".") and d.lower() not in ("node_modules", "__pycache__", ".venv", "venv")
                ]
                for fname in filenames:
                    if q in fname.lower():
                        matches.append(Path(dirpath) / fname)
                        if len(matches) >= max_results:
                            return matches
        except OSError:
            continue
    return matches


def mouse_scroll(clicks: int = -3) -> None:
    """Scroll vertically (negative = down, positive = up)."""
    if sys.platform != "win32":
        return
    MOUSEEVENTF_WHEEL = 0x0800
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(clicks * 120), 0)


def control_media(action: str) -> str:
    """Control Windows media playback ('play_pause', 'next', or 'prev')."""
    if sys.platform != "win32":
        return "Media control is only supported on Windows."
    act = action.lower().strip()
    vk_map = {
        "play_pause": _VK_MEDIA_PLAY_PAUSE,
        "next": _VK_MEDIA_NEXT_TRACK,
        "prev": _VK_MEDIA_PREV_TRACK,
    }
    vk = vk_map.get(act)
    if vk is None:
        return f"Unknown media action: {action}"
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
    labels = {"play_pause": "Toggled play/pause!", "next": "Skipped to next track!", "prev": "Went to previous track!"}
    return labels[act]


def send_hotkey(*vk_codes: int) -> None:
    """Press and release a combination of Win32 virtual key codes."""
    if sys.platform != "win32" or not vk_codes:
        return
    for vk in vk_codes:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vk_codes):
        ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
