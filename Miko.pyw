"""Windowless launcher for Project Miko (runs via pythonw.exe without a CMD window)."""

from __future__ import annotations

from main import main

if __name__ == "__main__":
    raise SystemExit(main())
