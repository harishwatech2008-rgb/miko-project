"""Tests for Windows process utilities, CMD suppression, and single-instance guard."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from src.core.process import SingleInstanceGuard, build_startup_command, hidden_subprocess_kwargs


class TestProcessUtils(unittest.TestCase):
    def test_hidden_subprocess_kwargs_on_windows(self) -> None:
        kwargs = hidden_subprocess_kwargs()
        if sys.platform == "win32":
            self.assertEqual(kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
            self.assertEqual(kwargs["startupinfo"].wShowWindow, 0)
        else:
            self.assertEqual(kwargs, {})

    def test_single_instance_guard_acquire_and_release(self) -> None:
        guard1 = SingleInstanceGuard(name="Local\\TestMikoGuard_1")
        guard2 = SingleInstanceGuard(name="Local\\TestMikoGuard_1")
        try:
            self.assertTrue(guard1.acquire())
            if sys.platform == "win32":
                self.assertFalse(guard2.acquire())
                self.assertTrue(guard2.already_running)
        finally:
            guard2.release()
            guard1.release()

    def test_build_startup_command_prefers_pythonw(self) -> None:
        cmd = build_startup_command(Path("."))
        self.assertIn("main.py", cmd)
        if sys.platform == "win32" and not getattr(sys, "frozen", False):
            pythonw = Path(sys.executable).resolve().with_name("pythonw.exe")
            if pythonw.exists():
                self.assertIn("pythonw.exe", cmd.lower())


if __name__ == "__main__":
    unittest.main()
