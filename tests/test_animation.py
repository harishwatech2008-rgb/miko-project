"""Unit tests for Phase 3 puppet rig, procedural animator, and window integration."""

from __future__ import annotations

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.animation.animator import MikoAnimator
from src.animation.rig import PuppetRig, RigLoadError, load_rig_config
from src.core.config import load_config
from src.core.logger import setup_logging
from src.ui.pet_window import MikoPetWindow


class TestPuppetRigAndAnimator(unittest.TestCase):
    """Verify rig loading, expression rendering, blinking, and window controls."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_rig_loads_all_parts_and_expressions(self) -> None:
        rig_cfg = load_rig_config(self._project_root, "assets/config/rig_sitting.json")
        rig = PuppetRig(rig_cfg, self._project_root)

        self.assertGreaterEqual(len(rig.expression_keys()), 12)
        for expr_key in rig.expression_keys():
            img = rig.render_to_image(300, 305, expr_key)
            self.assertFalse(img.isNull())
            # Center pixel near Miko's chest/face should not be transparent
            self.assertGreater(img.pixelColor(150, 180).alpha(), 0)

    def test_missing_rig_raises_rig_load_error(self) -> None:
        with TemporaryDirectory() as tmp:
            with self.assertRaises(RigLoadError):
                load_rig_config(Path(tmp), "assets/config/missing.json")

    def test_animator_blinks_and_reacts_to_tap_and_pet(self) -> None:
        rig_cfg = load_rig_config(self._project_root, "assets/config/rig_sitting.json")
        rig = PuppetRig(rig_cfg, self._project_root)
        animator = MikoAnimator(rig, base_expression="neutral", rng=random.Random(42))

        saw_blink = False
        for _ in range(120):  # ~6 seconds at 50ms steps
            state = animator.step(0.05)
            if state.is_blinking:
                saw_blink = True
                self.assertEqual(state.expression_key, "sleepy")
                break
        self.assertTrue(saw_blink, "Animator should naturally blink within 6 seconds")

        animator.trigger_tap()
        tap_state = animator.step(0.05)
        self.assertIn(tap_state.expression_key, {"happy_wink", "joyful", "surprised"})

        animator.trigger_pet()
        pet_state = animator.step(0.05)
        self.assertIn(pet_state.expression_key, {"blushing", "joyful", "excited"})

        animator.set_locked_expression("angry")
        self.assertEqual(animator.step(0.05).expression_key, "angry")

    def test_window_puppet_mode_and_expression_switching(self) -> None:
        cfg = load_config(self._project_root)
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            self.assertEqual(window._render_mode, "puppet")
            window.set_expression("curious")
            self.assertEqual(window._anim_state.expression_key, "curious")
            window.set_expression(None)
            window.set_render_mode("static")
            self.assertEqual(window._render_mode, "static")
            window.set_render_mode("puppet")
            self.assertEqual(window._render_mode, "puppet")
        finally:
            window._anim_timer.stop()
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
