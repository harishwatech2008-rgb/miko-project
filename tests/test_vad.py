"""Tests for VAD, wake-word detection, interruption parsing, and cat vocalizations."""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from src.voice.cat_sounds import synthesize_cat_sound
from src.voice.stt import list_audio_inputs
from src.voice.vad import compute_rms_and_zcr, extract_wake_word, is_interrupt_command, is_speech_frame


class TestVADAndCatSounds(unittest.TestCase):
    def test_rms_and_speech_detection(self) -> None:
        silence = np.zeros(1600, dtype=np.float32)
        is_sp, rms = is_speech_frame(silence, noise_floor=0.005)
        self.assertFalse(is_sp)
        self.assertAlmostEqual(rms, 0.0, places=5)

        t = np.linspace(0.0, 0.1, 1600, endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 300.0 * t).astype(np.float32)
        is_sp2, rms2 = is_speech_frame(tone, noise_floor=0.005)
        self.assertTrue(is_sp2)
        self.assertGreater(rms2, 0.1)

    def test_wake_word_and_interrupt_parsing(self) -> None:
        self.assertTrue(is_interrupt_command("Wait, stop!"))
        self.assertTrue(is_interrupt_command("Miko stop"))
        self.assertFalse(is_interrupt_command("Miko open Chrome"))

        w1 = extract_wake_word("Hey Miko, open Chrome")
        self.assertTrue(w1.triggered)
        self.assertFalse(w1.wake_only)
        self.assertEqual(w1.command_text, "open Chrome")

        w2 = extract_wake_word("Miko")
        self.assertTrue(w2.triggered)
        self.assertTrue(w2.wake_only)

        w3 = extract_wake_word("random background chatter")
        self.assertFalse(w3.triggered)

    def test_synthesize_cat_sounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ("meow", "purr", "curious", "happy", "sleepy", "angry"):
                out = Path(tmp) / f"{kind}.wav"
                synthesize_cat_sound(kind, out)
                self.assertTrue(out.exists())
                with wave.open(str(out), "rb") as wf:
                    self.assertGreater(wf.getnframes(), 1000)

    def test_list_audio_inputs_returns_list(self) -> None:
        # Just verify it executes cleanly without crashing
        devs = list_audio_inputs()
        self.assertIsInstance(devs, list)


if __name__ == "__main__":
    unittest.main()
