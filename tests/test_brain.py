"""Unit and local mock-server tests for Phase 7 Ollama conversational brain."""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.brain import (
    BrainReply,
    MikoBrain,
    OllamaClient,
    OllamaError,
    build_system_prompt,
    parse_brain_response,
)
from src.core.config import load_config
from src.core.logger import setup_logging
from src.personality.mood import MoodEngine, MoodState
from src.ui.pet_window import MikoPetWindow


class _MockOllamaHandler(BaseHTTPRequestHandler):
    """Minimal mock of Ollama /api/tags and /api/chat endpoints."""

    captured_requests: list[dict] = []

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/tags":
            payload = {"models": [{"name": "qwen2.5:3b"}, {"name": "llama3.2:3b"}]}
            body = json.dumps(payload).encode("utf-8")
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
            raw = self.rfile.read(length)
            req_json = json.loads(raw.decode("utf-8"))
            self.captured_requests.append(req_json)
            reply_obj = {
                "reply": "Nya~ of course I remember your desktop tricks!",
                "expression": "happy_wink",
                "action": "tap_fx",
            }
            payload = {"message": {"role": "assistant", "content": json.dumps(reply_obj)}}
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class TestLocalBrain(unittest.TestCase):
    """Verify prompt building, response parsing, Ollama HTTP client, and MikoBrain."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_prompt_and_response_parser(self) -> None:
        prompt = build_system_prompt(MoodState(affection=0.9, energy=0.5))
        self.assertIn("Miko", prompt)
        self.assertIn("Affection=90%", prompt)

        parsed_json = parse_brain_response(
            '```json\n{"reply": "Hehe~ hello!", "expression": "joyful", "action": "hop"}\n```'
        )
        self.assertEqual(parsed_json.reply, "Hehe~ hello!")
        self.assertEqual(parsed_json.expression, "joyful")
        self.assertEqual(parsed_json.action_hint, "hop")

        parsed_bad_expr = parse_brain_response(
            '{"reply": "Hmm?", "expression": "nonexistent", "action": "fly"}',
            fallback_expression="curious",
        )
        self.assertEqual(parsed_bad_expr.expression, "curious")
        self.assertIsNone(parsed_bad_expr.action_hint)

        parsed_plain = parse_brain_response("Meow! Just plain text today.")
        self.assertEqual(parsed_plain.reply, "Meow! Just plain text today.")
        self.assertEqual(parsed_plain.expression, "happy_wink")

    def test_ollama_client_and_async_brain_with_mock_server(self) -> None:
        _MockOllamaHandler.captured_requests.clear()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockOllamaHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        logger = setup_logging(self._project_root, "INFO")
        mood = MoodEngine()
        brain = MikoBrain(
            mood_engine=mood,
            logger=logger,
            enabled=True,
            base_url=f"http://127.0.0.1:{port}",
            model="qwen2.5:3b",
            timeout_seconds=5.0,
        )
        replies: list[BrainReply] = []
        brain.reply_ready.connect(replies.append)

        try:
            client = OllamaClient(base_url=f"http://127.0.0.1:{port}")
            self.assertEqual(client.list_models(), ["qwen2.5:3b", "llama3.2:3b"])

            brain.check_connection_async()
            deadline = time.monotonic() + 3.0
            while brain.ollama_online is None and time.monotonic() < deadline:
                self._app.processEvents()
                time.sleep(0.01)
            self.assertTrue(brain.ollama_online)

            brain.ask("Tell me a kitty secret!")
            deadline = time.monotonic() + 3.0
            while len(replies) < 1 and time.monotonic() < deadline:
                self._app.processEvents()
                time.sleep(0.01)

            self.assertEqual(len(replies), 1)
            self.assertTrue(replies[0].used_llm)
            self.assertEqual(replies[0].reaction.expression, "happy_wink")
            self.assertEqual(replies[0].reaction.action_hint, "tap_fx")
            self.assertEqual(len(_MockOllamaHandler.captured_requests), 1)

            # Second turn should include conversation history
            brain.ask("What did I just ask?")
            deadline = time.monotonic() + 3.0
            while len(replies) < 2 and time.monotonic() < deadline:
                self._app.processEvents()
                time.sleep(0.01)

            second_msgs = _MockOllamaHandler.captured_requests[1]["messages"]
            self.assertEqual(len(second_msgs), 4)  # system + user1 + assistant1 + user2

            brain.clear_history()
            self.assertEqual(len(brain._history), 0)
        finally:
            brain.shutdown()
            server.shutdown()
            server.server_close()

    def test_brain_falls_back_cleanly_when_offline_and_window_controls(self) -> None:
        # Reserve an unused ephemeral port so connection fails immediately
        probe = ThreadingHTTPServer(("127.0.0.1", 0), _MockOllamaHandler)
        dead_port = probe.server_address[1]
        probe.server_close()

        with self.assertRaises(OllamaError):
            OllamaClient(base_url=f"http://127.0.0.1:{dead_port}", timeout_seconds=2.0).list_models()

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"llm_timeout_seconds": 1}), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                load_config(root)

        cfg = load_config(self._project_root)
        cfg.llm_base_url = f"http://127.0.0.1:{dead_port}"
        cfg.voice_enabled = False
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            window.set_llm_model("llama3.2:3b")
            self.assertEqual(window._brain.model, "llama3.2:3b")
            window.set_llm_enabled(False)
            self.assertFalse(window._brain.enabled)
            window.handle_user_message("Hello Miko!")
            self.assertEqual(window._anim_state.expression_key, "happy_wink")
            window.clear_chat_history()
        finally:
            window._anim_timer.stop()
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
