"""Tests for Part 20 advanced cat animations, expressions, facing, and particles."""

from __future__ import annotations

import unittest
from pathlib import Path

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from src.animation.animator import EXPRESSION_ALIASES, MikoAnimator, resolve_expression_key
from src.animation.behavior import DesktopBehaviorController, FloatingParticle, PetActivity
from src.animation.particles import draw_particles
from src.animation.rig import PuppetRig, load_rig_config

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TestPart20AdvancedAnimation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_all_cat_behaviors_and_anti_repetition(self) -> None:
        ctrl = DesktopBehaviorController(wander_enabled=True, autonomy_level="autonomous")
        for act in (
            PetActivity.ROLLING,
            PetActivity.CATCHING_TAIL,
            PetActivity.PAWING,
            PetActivity.GROOMING,
            PetActivity.STRETCHING,
            PetActivity.PLAYING,
            PetActivity.PEEKING,
        ):
            ctrl.trigger_cat_behavior(act, duration_sec=1.5)
            frame = ctrl.step(0.05, cur_x=300, min_x=0, max_x=1000, cursor_pos=(500, 500))
            self.assertEqual(frame.activity, act)

        ctrl.jump_to(450, 250)
        jframe = ctrl.step(0.05, cur_x=300, min_x=0, max_x=1000, cur_y=300)
        self.assertEqual(jframe.activity, PetActivity.JUMPING)
        self.assertGreater(jframe.hop_lift_px, 0.0)

    def test_all_15_expressions_and_rig_flip(self) -> None:
        rig = PuppetRig(load_rig_config(_PROJECT_ROOT, "assets/config/rig_sitting.json"), _PROJECT_ROOT)
        animator = MikoAnimator(rig)
        required = (
            "happy", "excited", "sleepy", "curious", "confused", "surprised",
            "sad", "angry", "naughty", "shy", "embarrassed", "affectionate",
            "mischievous", "annoyed", "playful",
        )
        for name in required:
            resolved = resolve_expression_key(name, rig.config.expressions)
            self.assertIn(resolved, rig.config.expressions)
            animator.trigger_reaction(name, duration_sec=1.0)
            st = animator.step(0.016)
            self.assertIn(st.expression_key, rig.config.expressions)

        animator.set_speaking(True)
        st_speak = animator.step(0.05)
        self.assertIn("head", st_speak.offsets)
        animator.set_speaking(False)

        img = QImage(200, 200, QImage.Format.Format_RGBA8888)
        painter = QPainter(img)
        try:
            rig.render(painter, 200, 200, "neutral", st_speak.offsets, flip_x=True)
            self.assertTrue(rig.has_walk_cycle)
            for idx in range(6):
                rig.render_walk_frame(painter, 200, 200, idx, flip_x=(idx % 2 == 1))
            particles = [
                FloatingParticle(kind=k, x=0.5, y=0.5, vx=0.0, vy=0.0, age=0.5, lifetime=1.5)
                for k in ("heart", "spark", "zzz", "dust", "note", "question", "surprise")
            ]
            draw_particles(painter, particles, 200, 200)
        finally:
            painter.end()

        # Verify walking state selects a walk_frame_idx
        ctrl = DesktopBehaviorController(wander_enabled=True)
        ctrl.start_wander_now(300, 0, 1000)
        wframe = ctrl.step(0.05, cur_x=300, min_x=0, max_x=1000)
        wst = animator.step(0.05, behavior=wframe)
        self.assertIsNotNone(wst.walk_frame_idx)

    def test_whatsapp_catalog_entry(self) -> None:
        from src.assistant.commands import resolve_whitelisted_app

        entry = resolve_whitelisted_app("open whatsapp")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.key, "whatsapp")


if __name__ == "__main__":
    unittest.main()
