"""Unit and persistence tests for Phase 8 SQLite memory and intelligent recall."""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.brain.brain import BrainReply, MikoBrain
from src.core.config import load_config
from src.core.logger import setup_logging
from src.memory import MemoryStore, extract_user_facts
from src.personality.mood import MoodEngine, MoodState
from src.ui.pet_window import MikoPetWindow


class _MemoryMockOllamaHandler(BaseHTTPRequestHandler):
    """Captures system prompt sent by MikoBrain to verify memory injection."""

    last_system_prompt: str = ""

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/tags":
            body = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/api/chat":
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            msgs = req.get("messages", [])
            if msgs and msgs[0].get("role") == "system":
                _MemoryMockOllamaHandler.last_system_prompt = msgs[0]["content"]
            body = json.dumps(
                {
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "reply": "Yay Harishwa, I remember you love matcha!",
                                "expression": "happy_wink",
                                "action": "tap_fx",
                            }
                        ),
                    }
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class TestSQLiteMemory(unittest.TestCase):
    """Verify SQLite persistence, fact extraction, recall, and cross-restart behavior."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_fact_extraction_and_store_crud(self) -> None:
        facts = extract_user_facts(
            "My name is Harishwa and I love blue anime cats! Remember that my exam is Friday."
        )
        keys = {f.key for f in facts}
        self.assertIn("user_name", keys)
        self.assertTrue(any(k.startswith("like_") for k in keys))
        self.assertTrue(any(k.startswith("note_") for k in keys))

        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "miko_test.db"
            store = MemoryStore(db_path)
            try:
                for item in facts:
                    store.remember_fact(
                        item.key,
                        item.fact_text,
                        category=item.category,
                        importance=item.importance,
                    )
                self.assertGreaterEqual(store.fact_count(), 3)
                name_entry = store.get_fact("user_name")
                self.assertIsNotNone(name_entry)
                self.assertIn("Harishwa", name_entry.fact_text)

                relevant = store.search_relevant_facts("when is my exam?", limit=3)
                self.assertTrue(any("Friday" in r.fact_text for r in relevant))

                mood_in = MoodState(affection=0.88, energy=0.61, playfulness=0.77, curiosity=0.72, annoyance=0.1)
                store.save_mood_state(mood_in)
                store.record_interaction("pet")
                store.record_interaction("treat")
                store.append_conversation("user", "Hello Miko!", mood_label="Cheerful")
                store.append_conversation("assistant", "Nya~ hi!", mood_label="Cheerful", expression="happy_wink")
            finally:
                store.close()

            # Re-open DB to verify persistence across restarts
            reopened = MemoryStore(db_path)
            try:
                restored_mood = reopened.load_mood_state()
                self.assertIsNotNone(restored_mood)
                self.assertAlmostEqual(restored_mood.affection, 0.88, places=2)
                stats = reopened.get_stats()
                self.assertEqual(stats.pet_count, 1)
                self.assertEqual(stats.treat_count, 1)
                convs = reopened.recent_conversations(limit=10)
                self.assertEqual(len(convs), 2)
                self.assertEqual(convs[0].content, "Hello Miko!")

                reopened.clear_all_memories()
                self.assertEqual(reopened.fact_count(), 0)
                self.assertEqual(len(reopened.recent_conversations()), 0)
            finally:
                reopened.close()

    def test_brain_injects_memories_into_prompt_and_offline_recall(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MemoryMockOllamaHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "brain_mem.db"
            store = MemoryStore(db_path)
            logger = setup_logging(self._project_root, "INFO")
            mood = MoodEngine()

            try:
                # Offline local fallback learns and recalls name/facts
                offline_brain = MikoBrain(
                    mood_engine=mood,
                    logger=logger,
                    enabled=False,
                    memory_store=store,
                )
                offline_replies: list[BrainReply] = []
                offline_brain.reply_ready.connect(offline_replies.append)
                offline_brain.ask("My name is Harishwa and I love matcha")
                offline_brain.ask("What is my name?")
                self.assertIn("Harishwa", offline_replies[1].reaction.line)
                offline_brain.shutdown()

                # Online LLM session should preload saved conversation & inject stored facts
                online_brain = MikoBrain(
                    mood_engine=mood,
                    logger=logger,
                    enabled=True,
                    base_url=f"http://127.0.0.1:{port}",
                    model="qwen2.5:3b",
                    timeout_seconds=5.0,
                    memory_store=store,
                )
                online_replies: list[BrainReply] = []
                online_brain.reply_ready.connect(online_replies.append)

                self.assertGreaterEqual(len(online_brain._history), 2)
                online_brain.ask("What tea do I like?")
                deadline = time.monotonic() + 3.0
                while len(online_replies) < 1 and time.monotonic() < deadline:
                    self._app.processEvents()
                    time.sleep(0.01)

                self.assertTrue(online_replies[0].used_llm)
                self.assertIn("Harishwa", _MemoryMockOllamaHandler.last_system_prompt)
                self.assertIn("matcha", _MemoryMockOllamaHandler.last_system_prompt.lower())
                online_brain.shutdown()
            finally:
                store.close()
                server.shutdown()
                server.server_close()

    def test_pet_window_persists_mood_and_personalized_greeting(self) -> None:
        with TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "window_mem.db"
            logger = setup_logging(self._project_root, "INFO")

            cfg1 = load_config(self._project_root)
            cfg1.llm_enabled = False
            cfg1.voice_enabled = False
            cfg1.memory_enabled = True
            cfg1.memory_db_path = str(db_path)

            win1 = MikoPetWindow(config=cfg1, project_root=self._project_root, logger=logger)
            try:
                win1.handle_user_message("My name is Harishwa")
                win1.give_treat()
                saved_affection = win1._mood.state.affection
            finally:
                win1._anim_timer.stop()
                if win1._tray_icon is not None:
                    win1._tray_icon.hide()
                win1.close()

            # Second window instance loads saved name & affection
            win2 = MikoPetWindow(config=cfg1, project_root=self._project_root, logger=logger)
            try:
                self.assertAlmostEqual(win2._mood.state.affection, saved_affection, places=2)
                win2.open_chat()
                self.assertIn("Harishwa", win2._bubble._message_label.text())
            finally:
                win2._anim_timer.stop()
                if win2._tray_icon is not None:
                    win2._tray_icon.hide()
                win2.close()


if __name__ == "__main__":
    unittest.main()
