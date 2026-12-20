"""Unit and smoke tests for Project Miko starter modules."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from src.core.config import MikoConfig, load_config
from src.core.logger import setup_logging
from src.ui.pet_window import MikoPetWindow, SpriteLoadError


class TestConfigAndWindow(unittest.TestCase):
    """Verify config validation, error handling, and window initialization."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_load_default_config_when_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            cfg = load_config(Path(tmp))
            self.assertEqual(cfg, MikoConfig())

    def test_invalid_display_height_raises(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"display_height": 10}), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                load_config(root)

    def test_missing_sprite_raises_sprite_load_error(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            logger = setup_logging(root, "WARNING")
            cfg = MikoConfig(sprite_path="assets/does_not_exist.png")
            with self.assertRaises(SpriteLoadError):
                MikoPetWindow(config=cfg, project_root=root, logger=logger)
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)

    def test_pet_window_loads_master_reference_and_toggles_top(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        cfg = load_config(project_root)
        cfg.memory_enabled = False
        logger = setup_logging(project_root, "INFO")
        window = MikoPetWindow(config=cfg, project_root=project_root, logger=logger)
        try:
            self.assertGreater(window.width(), 0)
            self.assertEqual(window.height(), cfg.display_height)
            window.set_always_on_top(False)
            self.assertFalse(window._always_on_top)
            window.set_always_on_top(True)
            self.assertTrue(window._always_on_top)
        finally:
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()


if __name__ == "__main__":
    unittest.main()
