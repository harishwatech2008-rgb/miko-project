"""Unit tests for Phase 10 frozen runtime paths, config saving, and packaging assets."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.core.config import MikoConfig, load_config, save_config
from src.core.logger import setup_logging
from src.core.paths import resolve_runtime_paths
from src.ui.pet_window import MikoPetWindow


class TestPackagingAndPaths(unittest.TestCase):
    """Verify frozen/source path resolution, settings persistence, and build spec."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_resolve_runtime_paths_source_and_frozen(self) -> None:
        dev_paths = resolve_runtime_paths(self._project_root)
        self.assertFalse(dev_paths.is_frozen)
        self.assertEqual(dev_paths.bundle_root, self._project_root)
        self.assertEqual(dev_paths.data_root, self._project_root)

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle"
            local_app = tmp_path / "localappdata"
            bundle_dir.mkdir()
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(bundle_dir), create=True),
                patch.dict(os.environ, {"LOCALAPPDATA": str(local_app)}),
            ):
                frozen_paths = resolve_runtime_paths()
                self.assertTrue(frozen_paths.is_frozen)
                self.assertEqual(frozen_paths.bundle_root, bundle_dir)
                self.assertEqual(frozen_paths.data_root, local_app / "ProjectMiko")
                self.assertTrue(frozen_paths.data_root.exists())

    def test_save_config_and_data_root_override(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bundle_dir = tmp_path / "bundle"
            data_dir = tmp_path / "data"
            bundle_dir.mkdir()
            save_config(bundle_dir, MikoConfig(display_height=300, llm_model="qwen2.5:3b"))
            save_config(data_dir, MikoConfig(display_height=380, llm_model="llama3.2:3b"))

            loaded = load_config(bundle_dir, data_root=data_dir)
            self.assertEqual(loaded.display_height, 380)
            self.assertEqual(loaded.llm_model, "llama3.2:3b")

    def test_pet_window_save_settings_writes_to_data_root(self) -> None:
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            cfg = load_config(self._project_root)
            cfg.llm_enabled = False
            cfg.voice_enabled = False
            cfg.memory_enabled = False
            logger = setup_logging(data_dir, "INFO")
            window = MikoPetWindow(
                config=cfg,
                project_root=self._project_root,
                logger=logger,
                data_root=data_dir,
            )
            try:
                window._change_size(220)
                saved_file = window.save_current_settings()
                self.assertTrue(saved_file.exists())
                reloaded = load_config(self._project_root, data_root=data_dir)
                self.assertEqual(reloaded.display_height, 220)
            finally:
                window._anim_timer.stop()
                if window._tray_icon is not None:
                    window._tray_icon.hide()
                window.close()
                for handler in list(logger.handlers):
                    handler.close()
                    logger.removeHandler(handler)

    def test_pyinstaller_spec_and_build_script_exist(self) -> None:
        self.assertTrue((self._project_root / "project_miko.spec").exists())
        self.assertTrue((self._project_root / "scripts" / "build_exe.py").exists())


if __name__ == "__main__":
    unittest.main()
