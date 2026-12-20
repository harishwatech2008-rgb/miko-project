"""Unit and offline round-trip tests for Phase 6 Piper TTS and Faster-Whisper STT."""

from __future__ import annotations

import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtMultimedia import QAudioFormat
from PySide6.QtWidgets import QApplication

from src.core.config import load_config
from src.core.logger import setup_logging
from src.ui.pet_window import MikoPetWindow
from src.voice.stt import STTManager, _load_wav_as_float32_16k, transcribe_wav_file
from src.voice.tts import (
    TTSManager,
    clean_speech_text,
    discover_voices,
    synthesize_with_piper,
)


class TestVoiceSubsystem(unittest.TestCase):
    """Verify voice discovery, text cleaning, Piper -> Whisper round-trip, and UI wiring."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._project_root = Path(__file__).resolve().parent.parent

    def test_clean_speech_text_strips_stage_actions(self) -> None:
        cleaned = clean_speech_text("*sparkly eyes* Purrrr~ hello `world`!")
        self.assertEqual(cleaned, "Purrrr hello world!")

    def test_discover_voices_finds_piper_models(self) -> None:
        voices = discover_voices(self._project_root)
        ids = {v.voice_id for v in voices}
        self.assertIn("piper:en_US-amy-medium", ids)
        self.assertIn("piper:en_US-kristin-medium", ids)

    def test_piper_tts_to_faster_whisper_stt_roundtrip(self) -> None:
        amy_model = self._project_root / "models" / "voices" / "en_US-amy-medium.onnx"
        whisper_dir = self._project_root / "models" / "whisper"
        self.assertTrue(amy_model.exists(), "Amy Piper model missing")
        self.assertTrue(whisper_dir.exists(), "Whisper cache missing")

        with TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "roundtrip.wav"
            synthesize_with_piper(
                "Hello Miko, how are you feeling today?",
                model_path=amy_model,
                out_wav=wav_path,
            )
            self.assertTrue(wav_path.exists())
            with wave.open(str(wav_path), "rb") as wf:
                self.assertGreater(wf.getnframes(), 4000)

            transcript = transcribe_wav_file(
                wav_path,
                whisper_dir=whisper_dir,
                model_size="base.en",
                compute_type="int8",
            )
            lower = transcript.lower()
            self.assertIn("hello", lower)
            self.assertIn("today", lower)

    def test_tts_manager_voice_switching_and_window_controls(self) -> None:
        cfg = load_config(self._project_root)
        cfg.memory_enabled = False
        logger = setup_logging(self._project_root, "INFO")

        tts = TTSManager(self._project_root, logger, preferred_voice_id="piper:en_US-amy-medium")
        self.assertIsNotNone(tts.active_voice)
        self.assertEqual(tts.active_voice.voice_id, "piper:en_US-amy-medium")
        self.assertTrue(tts.set_voice("piper:en_US-kristin-medium"))
        self.assertEqual(tts.active_voice.voice_id, "piper:en_US-kristin-medium")
        tts.set_enabled(False)
        self.assertFalse(tts.enabled)
        tts.shutdown()

        window = MikoPetWindow(config=cfg, project_root=self._project_root, logger=logger)
        try:
            window.set_voice_enabled(False)
            self.assertFalse(window._tts.enabled)
            window.open_chat()
            self.assertTrue(window._bubble._mic_btn.isVisible())
        finally:
            if window._tray_icon is not None:
                window._tray_icon.hide()
            window.close()

    def test_wav_resampling_and_pcm_normalization(self) -> None:
        import numpy as np

        with TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "stereo_48k.wav"
            # 0.1s of 48kHz stereo Int16 audio -> 4800 frames -> 1600 frames at 16kHz
            t = np.linspace(0.0, 0.1, 4800, endpoint=False)
            tone = (np.sin(2 * np.pi * 440.0 * t) * 16000.0).astype(np.int16)
            stereo = np.column_stack([tone, tone]).ravel()
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(48000)
                wf.writeframes(stereo.tobytes())

            mono_16k = _load_wav_as_float32_16k(wav_path)
            self.assertEqual(mono_16k.dtype, np.float32)
            self.assertEqual(len(mono_16k), 1600)

        float_pcm = np.array([0.0, 0.5, -0.5, 1.2], dtype=np.float32).tobytes()
        converted = STTManager._pcm_to_int16_bytes(float_pcm, QAudioFormat.SampleFormat.Float)
        self.assertEqual(len(converted), 8)

    def test_tts_rapid_speak_and_clean_shutdown(self) -> None:
        logger = setup_logging(self._project_root, "INFO")
        tts = TTSManager(
            self._project_root,
            logger,
            preferred_voice_id="piper:en_US-amy-medium",
            enabled=True,
        )
        tts.speak("First line!")
        tts.speak("Second line right away!")
        tts.shutdown()
        self.assertEqual(len(tts._active_workers), 0)


if __name__ == "__main__":
    unittest.main()
