"""Unit tests for Phase 4 desktop wandering, screen-edge awareness, sleep, and particles."""

from __future__ import annotations

import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.animation.animator import MikoAnimator
from src.animation.behavior import DesktopBehaviorController, PetActivity
from src.animation.rig import PuppetRig, load_rig_config
from src.core.config import load_config
from src.core.logger import setup_logging
from src.ui.pet_window import MikoPetWindow


class TestDesktopBehavior(unittest.TestCase):
    """Verify wandering, screen-edge turnaround, inactivity sleep, and particles."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_wandering_moves_and_turns_around_at_screen_edges(self) -> None:
        ctrl = DesktopBehaviorController(
            wander_enabled=True, sleep_after_seconds=60.0, rng=random.Random(7)
        )
        min_x, max_x = 100, 500
        # Place near right edge -> should turn inward (move left)
        cur_x = 496
        ctrl.start_wander_now(cur_x, min_x, max_x)
        self.assertEqual(ctrl.activity, PetActivity.WANDERING)

        moved_left = False
        for _ in range(25):
            frame = ctrl.step(0.03, cur_x=cur_x, min_x=min_x, max_x=max_x)
            cur_x = max(min_x, min(max_x, cur_x + int(round(frame.move_dx))))
            if frame.move_dx < 0:
                moved_left = True
            self.assertGreaterEqual(cur_x, min_x)
            self.assertLessEqual(cur_x, max_x)

        self.assertTrue(moved_left, "Miko should turn left when starting near right screen edge")

    def test_inactivity_sleep_spawns_zzz_and_wakes_on_interaction(self) -> None:
        ctrl = DesktopBehaviorController(
            wander_enabled=False, sleep_after_seconds=3.0, rng=random.Random(1)
        )
        frame = None
        for _ in range(70):  # 3.5 seconds
            frame = ctrl.step(0.05, cur_x=300, min_x=0, max_x=800)

        self.assertIsNotNone(frame)
        self.assertEqual(ctrl.activity, PetActivity.SLEEPING)
        self.assertEqual(frame.forced_expression, "sleepy")
        self.assertTrue(any(p.kind == "zzz" for p in frame.particles))

        ctrl.on_user_interaction("pet")
        self.assertEqual(ctrl.activity, PetActivity.IDLE)
        next_frame = ctrl.step(0.05, cur_x=300, min_x=0, max_x=800)
        self.assertTrue(any(p.kind == "heart" for p in next_frame.particles))

        # Particles expire cleanly after lifetime
        for _ in range(60):
            next_frame = ctrl.step(0.05, cur_x=300, min_x=0, max_x=800)
        self.assertFalse(any(p.kind == "heart" for p in next_frame.particles))

    def test_animator_respects_sleep_and_wander_behavior_frames(self) -> None:
        rig_cfg = load_rig_config(self._project_root, "assets/config/rig_sitting.json")
        rig = PuppetRig(rig_cfg, self._project_root)
        animator = MikoAnimator(rig, base_expression="neutral", rng=random.Random(10))
        ctrl = DesktopBehaviorController(wander_enabled=True, sleep_after_seconds=60.0)

        ctrl.force_sleep()
        sleep_bf = ctrl.step(0.05, cur_x=200, min_x=0, max_x=800)
        sleep_anim = animator.step(0.05, sleep_bf)
        self.assertEqual(sleep_anim.expression_key, "sleepy")
        self.assertFalse(sleep_anim.is_blinking)

        ctrl.wake_up()
        animator.trigger_wake()
        wake_anim = animator.step(0.05)
        self.assertEqual(wake_anim.expression_key, "surprised")

    def test_window_behavior_controls_and_config_validation(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"inactivity_sleep_seconds": 3}), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                load_config(root)

        cfg = load_config(self._project_root)
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            window.sleep_now()
            self.assertEqual(window._behavior.activity, PetActivity.SLEEPING)
            window._on_animation_tick()
            self.assertEqual(window._anim_state.expression_key, "sleepy")

            window.wake_up()
            self.assertEqual(window._behavior.activity, PetActivity.IDLE)

            window.set_wander_enabled(False)
            self.assertFalse(window._behavior.wander_enabled)
            window.set_wander_enabled(True)
            window.wander_now()
            self.assertEqual(window._behavior.activity, PetActivity.WANDERING)
        finally:
            window._anim_timer.stop()
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
