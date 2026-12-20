"""Tests for Personal Care & Digital Wellbeing Tracker."""

from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from src.wellbeing.tracker import WellbeingTracker


class TestWellbeingTracker(unittest.TestCase):
    def test_idle_unattended_not_counted_and_break_resets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "wb.db"
            tracker = WellbeingTracker(db_path=db, enabled=True)
            try:
                # 15 min active
                rem = tracker.step(900.0, active_app="VS Code", idle_seconds=1.0)
                self.assertIsNone(rem)
                self.assertAlmostEqual(tracker.get_stats().continuous_sec, 900.0, places=1)

                # Unattended for 4 minutes -> triggers break reset
                rem2 = tracker.step(60.0, active_app="VS Code", idle_seconds=240.0)
                self.assertIsNone(rem2)
                self.assertEqual(tracker.get_stats().breaks_today, 1)
                self.assertEqual(tracker.get_stats().continuous_sec, 0.0)

                # User returns -> welcome back!
                rem3 = tracker.step(1.0, active_app="VS Code", idle_seconds=0.5)
                self.assertIsNotNone(rem3)
                self.assertEqual(rem3.tier, "welcome_back")
            finally:
                tracker.close()

    def test_adaptive_reminders_focus_and_mute(self) -> None:
        tracker = WellbeingTracker(db_path=None, enabled=True)
        day_dt = dt.datetime(2026, 12, 10, 14, 0, 0)
        rem = tracker.step(3605.0, active_app="Chrome", idle_seconds=0.0, now_dt=day_dt)
        self.assertIsNotNone(rem)
        self.assertEqual(rem.tier, "1h")

        # Dismiss twice -> playful keyboard warning
        _ = tracker.dismiss_reminder(cooldown_minutes=0.0)
        warn = tracker.dismiss_reminder(cooldown_minutes=0.0)
        self.assertIn("keyboard", warn.lower())

        # Focus mode suppresses 2h reminder
        tracker.set_focus_mode(30.0)
        rem_suppressed = tracker.step(3605.0, active_app="Chrome", idle_seconds=0.0, now_dt=day_dt)
        self.assertIsNone(rem_suppressed)
        tracker.clear_focus_mode()

        # Now 2h reminder fires
        rem2 = tracker.step(10.0, active_app="Chrome", idle_seconds=0.0, now_dt=day_dt)
        self.assertIsNotNone(rem2)
        self.assertEqual(rem2.tier, "2h")

        # Export & clear
        with tempfile.TemporaryDirectory() as tmp:
            out = tracker.export_json(Path(tmp) / "export.json")
            self.assertTrue(out.exists())
        tracker.clear_history()
        self.assertEqual(tracker.get_stats().today_active_sec, 0.0)


if __name__ == "__main__":
    unittest.main()
