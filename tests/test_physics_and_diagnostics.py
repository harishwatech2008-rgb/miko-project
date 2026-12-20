"""Tests for spring-damper physics, hierarchical bone transforms, media controls, and diagnostics."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.animation.physics import SecondaryPhysicsSolver, SpringValue
from src.assistant.automation import control_media
from src.core.diagnostics import (
    backup_database,
    check_sqlite_integrity,
    collect_diagnostics,
    export_diagnostics_report,
)


class TestPhysicsAndDiagnostics(unittest.TestCase):
    def test_spring_value_and_secondary_physics(self) -> None:
        s = SpringValue(value=0.0, stiffness=200.0, damping=18.0)
        for _ in range(60):
            s.step(1.0, 0.016)
        self.assertGreater(s.value, 0.8)

        solver = SecondaryPhysicsSolver()
        solver.trigger_impact(1.0)
        out = solver.step(0.016, vx=120.0, vy=0.0, target_squash=-0.05, target_lean=4.0)
        self.assertIn("squash", out)
        self.assertIn("tail_lag", out)
        self.assertIn("bell_lag", out)

    def test_diagnostics_and_atomic_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "miko.db"
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE t (x INT)")
            conn.execute("INSERT INTO t VALUES (42)")
            conn.commit()
            conn.close()

            self.assertEqual(check_sqlite_integrity(db), "ok")
            bkp = backup_database(db, root / "backups")
            self.assertIsNotNone(bkp)
            self.assertTrue(bkp.exists())

            rep = collect_diagnostics(
                project_root=root,
                data_root=root,
                db_path=db,
                mic_count=1,
                tts_voice_count=2,
                ollama_status="offline",
                render_mode="puppet",
                fps=60,
            )
            self.assertEqual(rep["database_integrity"], "ok")
            out_json = export_diagnostics_report(rep, root / "diag.json")
            self.assertTrue(out_json.exists())

    def test_control_media_invalid_action(self) -> None:
        res = control_media("invalid_action")
        self.assertIn("Unknown", res)


if __name__ == "__main__":
    unittest.main()
