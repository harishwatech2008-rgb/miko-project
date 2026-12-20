"""Windows process utilities: CMD suppression, single-instance guard, and startup registration."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_STARTUP_VALUE_NAME = "ProjectMiko"


def hidden_subprocess_kwargs() -> dict[str, Any]:
    """Return subprocess keyword arguments that prevent console windows on Windows."""
    if sys.platform != "win32":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 0  # SW_HIDE
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": startupinfo,
    }


def run_hidden(
    cmd: list[str],
    *,
    timeout: float = 20.0,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a background CLI command without spawning a visible CMD window."""
    kwargs = hidden_subprocess_kwargs()
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
        check=False,
        **kwargs,
    )


class SingleInstanceGuard:
    """Prevents multiple Project Miko instances from running simultaneously on Windows."""

    def __init__(self, name: str = "Global\\ProjectMiko_SingleInstance_Mutex") -> None:
        self._name = name
        self._handle: int | None = None
        self.already_running = False

    def acquire(self) -> bool:
        """Attempt to acquire the single-instance mutex. Returns True if acquired."""
        if sys.platform != "win32":
            return True
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, self._name)
            last_err = kernel32.GetLastError()
            if not handle:
                return True  # fail-open if OS denies mutex creation
            self._handle = int(handle)
            # ERROR_ALREADY_EXISTS == 183
            if last_err == 183:
                self.already_running = True
                return False
            return True
        except Exception:  # noqa: BLE001
            return True

    def release(self) -> None:
        """Release the OS mutex handle on clean shutdown."""
        if sys.platform != "win32" or self._handle is None:
            return
        try:
            ctypes.windll.kernel32.CloseHandle(self._handle)
        except Exception:  # noqa: BLE001
            pass
        self._handle = None


def build_startup_command(project_root: Path) -> str:
    """Build a windowless Windows startup command (pythonw.exe or frozen .exe)."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'

    exe = Path(sys.executable).resolve()
    pythonw = exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else exe
    main_py = (project_root / "main.py").resolve()
    return f'"{launcher}" "{main_py}"'


def is_startup_enabled() -> bool:
    """Return True if Project Miko is registered in Windows HKCU Run."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, _STARTUP_VALUE_NAME)
            return True
    except OSError:
        return False


def set_startup_enabled(enabled: bool, project_root: Path) -> bool:
    """Enable or disable automatic launch on Windows sign-in."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                cmd = build_startup_command(project_root)
                winreg.SetValueEx(key, _STARTUP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, _STARTUP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
