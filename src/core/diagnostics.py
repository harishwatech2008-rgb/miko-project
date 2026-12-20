"""Privacy-safe self-diagnostics, SQLite integrity checks, and atomic database backup."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any


def check_sqlite_integrity(db_path: Path) -> str:
    """Run SQLite PRAGMA integrity_check on `db_path` and return status string."""
    if not db_path.exists():
        return "not_created"
    try:
        conn = sqlite3.connect(str(db_path), timeout=3.0)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            return str(row[0]) if row else "unknown"
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return f"error: {exc}"


def backup_database(db_path: Path, backup_dir: Path) -> Path | None:
    """Atomically back up `db_path` using SQLite's online backup API."""
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"{db_path.stem}_{ts}.db"
    src_conn = sqlite3.connect(str(db_path), timeout=5.0)
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dest


def collect_diagnostics(
    *,
    project_root: Path,
    data_root: Path,
    db_path: Path,
    mic_count: int,
    tts_voice_count: int,
    ollama_status: str,
    render_mode: str,
    fps: int,
) -> dict[str, Any]:
    """Collect a privacy-safe system & subsystem health report (no user chat/facts)."""
    usage = shutil.disk_usage(str(data_root))
    return {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "frozen": bool(getattr(sys, "frozen", False)),
        "disk_free_gb": round(usage.free / (1024**3), 2),
        "database_integrity": check_sqlite_integrity(db_path),
        "audio_input_devices": mic_count,
        "tts_voices_available": tts_voice_count,
        "ollama_status": ollama_status,
        "render_mode": render_mode,
        "target_fps": fps,
        "project_root_exists": project_root.exists(),
    }


def export_diagnostics_report(report: dict[str, Any], out_path: Path) -> Path:
    """Write a formatted JSON diagnostic report."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return out_path
