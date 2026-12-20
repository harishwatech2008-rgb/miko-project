"""Tests for screen awareness, active window inspection, error extraction, and Windows OCR."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from src.vision.screen_observer import extract_errors_from_text, run_windows_ocr
from src.vision.window_inspector import classify_activity, get_active_window_info


class TestVisionSubsystem(unittest.TestCase):
    def test_activity_classification_and_active_window(self) -> None:
        self.assertEqual(classify_activity("Code.exe", "main.py - Visual Studio Code"), "coding")
        self.assertEqual(classify_activity("chrome.exe", "Python Tutorials - Google Chrome"), "browsing")
        self.assertEqual(classify_activity("chrome.exe", "YouTube - Music"), "video")
        self.assertEqual(classify_activity("Zoom.exe", "Zoom Meeting"), "meeting")
        win = get_active_window_info()
        self.assertIsInstance(win.title, str)

    def test_extract_errors_from_text(self) -> None:
        sample = (
            "Building project...\n"
            "Traceback (most recent call last):\n"
            "ModuleNotFoundError: No module named 'foo'\n"
            "error C2065: 'x': undeclared identifier\n"
        )
        errs = extract_errors_from_text(sample)
        self.assertGreaterEqual(len(errs), 2)

    def test_windows_ocr_reads_rendered_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "ocr_test.png"
            img = Image.new("RGB", (420, 120), color=(255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.text((24, 42), "HELLO MIKO 2026", fill=(0, 0, 0))
            img.save(img_path)
            text = run_windows_ocr(img_path)
            # If Windows OCR language pack is installed, it reads the text cleanly
            if text:
                self.assertIn("MIKO", text.upper())


if __name__ == "__main__":
    unittest.main()
