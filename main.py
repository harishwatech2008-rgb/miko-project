"""Entry point for Project Miko desktop companion."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from src.core.config import load_config
from src.core.logger import setup_logging
from src.core.paths import resolve_runtime_paths
from src.core.process import SingleInstanceGuard
from src.ui.pet_window import MikoPetWindow, SpriteLoadError


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse optional CLI arguments."""
    parser = argparse.ArgumentParser(description="Project Miko — 2D Desktop AI Companion")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Launch window, verify rendering, and exit cleanly after 1.5 seconds.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Initialize config, logging, Qt application, and Miko's desktop window."""
    args = parse_args(argv if argv is not None else sys.argv[1:])
    paths = resolve_runtime_paths(Path(__file__).resolve().parent)

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    logger = setup_logging(paths.data_root)

    def _excepthook(exc_type, exc_value, exc_tb):
        logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _excepthook

    guard = SingleInstanceGuard()
    if not args.smoke_test and not guard.acquire():
        logger.warning("Another Project Miko instance is already running; exiting.")
        QMessageBox.information(
            None,
            "Project Miko",
            "Miko is already running on your desktop! Check the system tray.",
        )
        return 0

    try:
        config = load_config(paths.bundle_root, data_root=paths.data_root)
        logger = setup_logging(paths.data_root, config.log_level)
        logger.info("Starting %s v%s (frozen=%s)", config.app_name, config.version, paths.is_frozen)

        window = MikoPetWindow(
            config=config,
            project_root=paths.bundle_root,
            logger=logger,
            data_root=paths.data_root,
        )
        window.show()

        if args.smoke_test:
            logger.info("Smoke-test mode enabled; scheduling clean exit in 1500ms.")
            QTimer.singleShot(1500, window.quit_cleanly)

        return app.exec()

    except (ValueError, SpriteLoadError) as exc:
        logger.error("Startup failed: %s", exc)
        QMessageBox.critical(None, "Project Miko — Startup Error", str(exc))
        return 1
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected fatal error: %s", exc)
        QMessageBox.critical(
            None,
            "Project Miko — Unexpected Error",
            f"An unexpected error occurred:\n{exc}\n\nCheck logs/miko.log for details.",
        )
        return 1
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
