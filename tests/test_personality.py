"""Unit tests for Phase 5 mood engine, personality responses, and speech bubble."""

from __future__ import annotations

import random
import unittest
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from src.animation.behavior import PetActivity
from src.core.config import load_config
from src.core.logger import setup_logging
from src.personality.mood import MoodEngine, MoodState
from src.ui.pet_window import MikoPetWindow


class TestPersonalityAndBubble(unittest.TestCase):
    """Verify mood transitions, chat intent replies, and speech bubble behavior."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_mood_state_clamping_and_events(self) -> None:
        engine = MoodEngine(state=MoodState(affection=0.95, annoyance=0.2), rng=random.Random(3))
        pet_reaction = engine.record_event("pet")
        self.assertLessEqual(engine.state.affection, 1.0)
        self.assertEqual(engine.state.annoyance, 0.0)
        self.assertIn(pet_reaction.expression, {"blushing", "joyful"})

        poke_1 = engine.record_event("rapid_poke")
        poke_2 = engine.record_event("rapid_poke")
        self.assertEqual(poke_1.expression, "angry")
        self.assertEqual(poke_2.expression, "angry")
        self.assertEqual(engine.state.summary_label(), "Feisty")

        # Sleeping tick cools annoyance and boosts energy
        engine.state.energy = 0.3
        engine.tick(10.0, is_sleeping=True)
        self.assertGreater(engine.state.energy, 0.3)
        self.assertLess(engine.state.annoyance, 0.68)

    def test_conversational_intents(self) -> None:
        engine = MoodEngine(rng=random.Random(5))

        hi_res = engine.respond_to_message("Hello Miko!")
        self.assertEqual(hi_res.expression, "happy_wink")

        cute_res = engine.respond_to_message("You are so cute!")
        self.assertEqual(cute_res.expression, "blushing")

        mood_res = engine.respond_to_message("How are you feeling?")
        self.assertIn("Affection", mood_res.line)

        hop_res = engine.respond_to_message("Let's play and hop!")
        self.assertEqual(hop_res.action_hint, "hop")

        sleep_res = engine.respond_to_message("Time to sleep now")
        self.assertEqual(sleep_res.action_hint, "sleep")

    def test_pet_window_chat_treat_and_bubble_flip(self) -> None:
        cfg = load_config(self._project_root)
        cfg.llm_enabled = False  # Test deterministic Phase 5 local MoodEngine intents
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            window.open_chat()
            self.assertTrue(window._bubble.isVisible())
            self.assertTrue(window._bubble._chat_open)

            window.handle_user_message("give me a tuna treat")
            self.assertEqual(window._anim_state.expression_key, "excited")

            window.handle_user_message("goodnight sleep")
            self.assertEqual(window._behavior.activity, PetActivity.SLEEPING)

            window.give_treat()
            self.assertEqual(window._anim_state.expression_key, "excited")

            # Verify bubble flips tail below/above when anchored near top edge
            window._bubble.show_speech("Top edge test", "Cheerful", QRect(200, 0, 260, 260))
            self.assertTrue(window._bubble._tail_on_top)

            window.set_speech_bubbles_enabled(False)
            self.assertFalse(window._bubble.isVisible())
        finally:
            window._anim_timer.stop()
            window._bubble.dismiss()
            window._bubble.close()
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
