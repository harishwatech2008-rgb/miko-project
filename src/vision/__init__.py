"""Screen awareness, active window inspection, OCR, and error detection."""

from src.vision.screen_observer import ScreenContext, ScreenObserver, extract_errors_from_text
from src.vision.window_inspector import ActiveWindowInfo, classify_activity, get_active_window_info

__all__ = [
    "ActiveWindowInfo",
    "ScreenContext",
    "ScreenObserver",
    "classify_activity",
    "extract_errors_from_text",
    "get_active_window_info",
]
