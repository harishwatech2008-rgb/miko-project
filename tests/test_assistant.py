"""Unit and integration tests for Phase 9 desktop assistant and persistent reminders."""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.assistant import (
    AppEntry,
    AssistantEngine,
    ReminderItem,
    ReminderManager,
    format_duration,
    parse_duration_seconds,
)
from src.core.config import load_config
from src.core.logger import setup_logging
from src.ui.pet_window import MikoPetWindow


class TestAssistantAndReminders(unittest.TestCase):
    """Verify reminder persistence, due triggers, safe app launching, and window wiring."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_duration_parsing_and_formatting(self) -> None:
        self.assertEqual(parse_duration_seconds("in 30 seconds"), 30.0)
        self.assertEqual(parse_duration_seconds("10 minutes"), 600.0)
        self.assertEqual(parse_duration_seconds("1.5 hours"), 5400.0)
        self.assertIsNone(parse_duration_seconds("no duration here"))
        self.assertEqual(format_duration(90), "1m 30s")

    def test_reminder_persistence_and_due_trigger(self) -> None:
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rem_test.db"
            mgr1 = ReminderManager(db_path=db_path, poll_interval_ms=60_000)
            try:
                item = mgr1.add_reminder("Drink water", delay_seconds=5.0)
                self.assertEqual(len(mgr1.list_pending()), 1)
                self.assertEqual(item.message, "Drink water")
            finally:
                mgr1.shutdown()

            # Re-open SQLite DB and verify reminder persists and fires when due
            mgr2 = ReminderManager(db_path=db_path, poll_interval_ms=60_000)
            fired: list[ReminderItem] = []
            mgr2.reminder_due.connect(fired.append)
            try:
                pending = mgr2.list_pending()
                self.assertEqual(len(pending), 1)
                due_list = mgr2.check_due_reminders(now=pending[0].due_at + 1.0)
                self.assertEqual(len(due_list), 1)
                self.assertEqual(len(fired), 1)
                self.assertEqual(fired[0].message, "Drink water")
                self.assertEqual(len(mgr2.list_pending()), 0)
            finally:
                mgr2.shutdown()

    def test_assistant_commands_and_safe_confirmations(self) -> None:
        launched: list[AppEntry] = []
        opened_urls: list[str] = []
        mgr = ReminderManager(db_path=None, poll_interval_ms=60_000)
        try:
            engine = AssistantEngine(
                reminders=mgr,
                enabled=True,
                confirm_actions=True,
                app_launcher=launched.append,
                url_opener=opened_urls.append,
            )

            time_res = engine.try_handle("what time is it?")
            self.assertTrue(time_res.handled)
            self.assertIn("right now", time_res.reaction.line)

            date_res = engine.try_handle("what's the date today?")
            self.assertTrue(date_res.handled)
            self.assertIn("Today is", date_res.reaction.line)

            rem_res = engine.try_handle("remind me in 5 minutes to stretch")
            self.assertTrue(rem_res.handled)
            self.assertIn("5m", rem_res.reaction.line)

            list_res = engine.try_handle("list reminders")
            self.assertTrue(list_res.handled)
            self.assertIn("stretch", list_res.reaction.line)

            cancel_res = engine.try_handle("cancel reminders")
            self.assertTrue(cancel_res.handled)
            self.assertIn("Cleared 1", cancel_res.reaction.line)

            # Whitelisted app launch requires confirmation when confirm_actions=True
            app_res = engine.try_handle("open notepad")
            self.assertTrue(app_res.handled)
            self.assertIsNotNone(app_res.pending_confirmation)
            self.assertEqual(len(launched), 0)
            confirmed = app_res.pending_confirmation.execute()
            self.assertEqual(len(launched), 1)
            self.assertEqual(launched[0].key, "notepad")
            self.assertIn("Notepad", confirmed.line)

            # Unlisted app is safely refused without launching anything
            bad_app = engine.try_handle("open random_unknown_tool")
            self.assertTrue(bad_app.handled)
            self.assertIsNone(bad_app.pending_confirmation)
            self.assertIn("safely open", bad_app.reaction.line)

            # Web search quotes query cleanly
            search_res = engine.try_handle("search for cute white kittens")
            self.assertTrue(search_res.handled)
            self.assertIsNotNone(search_res.pending_confirmation)
            search_res.pending_confirmation.execute()
            self.assertEqual(
                opened_urls[0],
                "https://www.google.com/search?q=cute+white+kittens",
            )

            # Regular chat falls through to MikoBrain
            chat_res = engine.try_handle("how are you feeling today?")
            self.assertFalse(chat_res.handled)
        finally:
            mgr.shutdown()

    def test_pet_window_assistant_commands_and_due_notification(self) -> None:
        cfg = load_config(self._project_root)
        cfg.llm_enabled = False
        cfg.voice_enabled = False
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            window.handle_user_message("what time is it")
            self.assertIn("right now", window._bubble._message_label.text())

            window.handle_user_message("remind me in 2 minutes to take a break")
            self.assertEqual(len(window._reminders.list_pending()), 1)

            window._on_reminder_due(
                ReminderItem(
                    id=1,
                    message="Take a break",
                    due_at=time.time(),
                    created_at=time.time(),
                    completed=True,
                )
            )
            self.assertIn("Reminder! Take a break", window._bubble._message_label.text())

            window.set_assistant_confirm_actions(False)
            self.assertFalse(window._assistant.confirm_actions)
            window.set_assistant_enabled(False)
            self.assertFalse(window._assistant.enabled)
        finally:
            window._anim_timer.stop()
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
