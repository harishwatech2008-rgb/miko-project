"""Offline Speech-to-Text (QtMultimedia Mic + VAD + Wake-Word + Faster-Whisper) for Project Miko."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QObject, QThread, QTimer, Signal
from PySide6.QtMultimedia import QAudio, QAudioDevice, QAudioFormat, QAudioSource, QMediaDevices

from src.voice.vad import compute_rms_and_zcr, extract_wake_word, is_interrupt_command, is_speech_frame


@dataclass(slots=True, frozen=True)
class AudioInputDeviceInfo:
    """Selectable microphone input device."""

    device_id: str
    description: str
    is_default: bool


def _has_audio_error(source: QAudioSource | None) -> bool:
    """Return True only when QAudioSource reports an actual error (PySide6 enum-safe)."""
    if source is None:
        return False
    err = source.error()
    return getattr(err, "value", 0) != 0 and getattr(err, "name", "NoError") != "NoError"


def list_audio_inputs() -> list[AudioInputDeviceInfo]:
    """Return available audio input devices reported by QtMultimedia."""
    devices = QMediaDevices.audioInputs()
    result: list[AudioInputDeviceInfo] = []
    for dev in devices:
        dev_id = bytes(dev.id()).hex()
        result.append(
            AudioInputDeviceInfo(
                device_id=dev_id,
                description=dev.description() or "Unknown Microphone",
                is_default=dev.isDefault(),
            )
        )
    return result


def resolve_audio_input(device_id: str = "") -> QAudioDevice:
    """Resolve a specific audio input device by hex id, or return default."""
    if device_id:
        for dev in QMediaDevices.audioInputs():
            if bytes(dev.id()).hex() == device_id:
                return dev
    return QMediaDevices.defaultAudioInput()


def _load_wav_as_float32_16k(wav_path: Path) -> np.ndarray:
    """Load a PCM WAV file as a mono 16 kHz float32 numpy array for Whisper."""
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        raw_frames = wf.readframes(wf.getnframes())

    if not raw_frames:
        return np.zeros(0, dtype=np.float32)

    if sampwidth == 1:
        samples = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        samples = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 3:
        raw_u8 = np.frombuffer(raw_frames, dtype=np.uint8).reshape(-1, 3)
        padded = np.zeros((raw_u8.shape[0], 4), dtype=np.uint8)
        padded[:, :3] = raw_u8
        padded[:, 3] = np.where(raw_u8[:, 2] >= 0x80, 0xFF, 0x00)
        samples = padded.view(np.int32).ravel().astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        samples = np.frombuffer(raw_frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if channels > 1:
        usable = (len(samples) // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)

    if sample_rate != 16000 and len(samples) > 1:
        target_len = max(1, int(round(len(samples) * 16000.0 / sample_rate)))
        old_idx = np.linspace(0.0, len(samples) - 1, num=len(samples), dtype=np.float64)
        new_idx = np.linspace(0.0, len(samples) - 1, num=target_len, dtype=np.float64)
        samples = np.interp(new_idx, old_idx, samples).astype(np.float32)

    return np.ascontiguousarray(samples, dtype=np.float32)


def _pcm_int16_to_float32_16k(
    pcm_int16: bytes, sample_rate: int, channels: int
) -> np.ndarray:
    """Convert raw Int16 PCM bytes to mono 16 kHz float32 numpy array."""
    if not pcm_int16:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(pcm_int16, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        usable = (len(samples) // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)
    if sample_rate != 16000 and len(samples) > 1:
        target_len = max(1, int(round(len(samples) * 16000.0 / sample_rate)))
        old_idx = np.linspace(0.0, len(samples) - 1, num=len(samples), dtype=np.float64)
        new_idx = np.linspace(0.0, len(samples) - 1, num=target_len, dtype=np.float64)
        samples = np.interp(new_idx, old_idx, samples).astype(np.float32)
    return np.ascontiguousarray(samples, dtype=np.float32)


def _select_whisper_device(preferred_device: str, preferred_compute: str) -> tuple[str, str]:
    """Select CUDA if requested/available, otherwise safe CPU int8."""
    pref = preferred_device.lower().strip()
    if pref == "cpu":
        return "cpu", preferred_compute or "int8"
    if pref in ("auto", "cuda"):
        try:
            import ctranslate2

            cuda_types = ctranslate2.get_supported_compute_types("cuda")
            if cuda_types:
                if "float16" in cuda_types:
                    return "cuda", "float16"
                if "int8_float16" in cuda_types:
                    return "cuda", "int8_float16"
        except Exception:  # noqa: BLE001
            pass
    return "cpu", preferred_compute or "int8"


def transcribe_wav_file(
    wav_path: Path,
    whisper_dir: Path,
    model_size: str = "base.en",
    compute_type: str = "int8",
    model_cache: dict[str, object] | None = None,
    language: str | None = None,
    device: str = "cpu",
) -> str:
    """Transcribe a WAV audio file offline using Faster-Whisper."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from faster_whisper import WhisperModel  # lazy import keeps startup fast

    dev, ctype = _select_whisper_device(device, compute_type)
    cache_key = f"{model_size}:{dev}:{ctype}:{whisper_dir.resolve()}"
    model = model_cache.get(cache_key) if model_cache is not None else None
    if model is None:
        local_only = whisper_dir.exists() and any(whisper_dir.iterdir())
        try:
            model = WhisperModel(
                model_size,
                device=dev,
                compute_type=ctype,
                download_root=str(whisper_dir),
                local_files_only=local_only,
            )
        except Exception:  # noqa: BLE001
            dev, ctype = "cpu", "int8"
            cache_key = f"{model_size}:{dev}:{ctype}:{whisper_dir.resolve()}"
            model = model_cache.get(cache_key) if model_cache is not None else None
            if model is None:
                model = WhisperModel(
                    model_size,
                    device="cpu",
                    compute_type="int8",
                    download_root=str(whisper_dir),
                    local_files_only=local_only,
                )
        if model_cache is not None:
            model_cache[cache_key] = model

    audio = _load_wav_as_float32_16k(wav_path)
    if audio.size == 0:
        return ""

    is_en_only = model_size.endswith(".en")
    lang_arg = None if (is_en_only or not language or language == "auto") else language
    prompt = "Miko, hey Miko, Tamil, Tanglish, VS Code, Chrome." if not is_en_only else "Miko, hey Miko."

    segments, _info = model.transcribe(
        audio,
        beam_size=1,
        vad_filter=False,
        language=lang_arg,
        initial_prompt=prompt,
    )
    return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()


class _STTWorker(QThread):
    """Runs Faster-Whisper transcription off the main Qt UI thread."""

    transcribed = Signal(str, bool)  # (text, from_continuous)
    failed = Signal(str)

    def __init__(
        self,
        wav_path: Path,
        whisper_dir: Path,
        model_size: str,
        compute_type: str,
        model_cache: dict[str, object],
        language: str | None = None,
        device: str = "auto",
        from_continuous: bool = False,
        delete_after: bool = True,
    ) -> None:
        super().__init__()
        self._wav_path = wav_path
        self._whisper_dir = whisper_dir
        self._model_size = model_size
        self._compute_type = compute_type
        self._model_cache = model_cache
        self._language = language
        self._device = device
        self._from_continuous = from_continuous
        self._delete_after = delete_after

    def run(self) -> None:
        try:
            text = transcribe_wav_file(
                self._wav_path,
                whisper_dir=self._whisper_dir,
                model_size=self._model_size,
                compute_type=self._compute_type,
                model_cache=self._model_cache,
                language=self._language,
                device=self._device,
            )
            self.transcribed.emit(text, self._from_continuous)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            if self._delete_after:
                try:
                    self._wav_path.unlink(missing_ok=True)
                except OSError:
                    pass


class _ContinuousStreamDevice(QIODevice):
    """Streaming QIODevice that feeds microphone chunks to STTManager for VAD."""

    chunk_ready = Signal(bytes)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def readData(self, maxlen: int) -> bytes:  # noqa: N802
        return b""

    def writeData(self, data: bytes, len_: int) -> int:  # noqa: N802
        if data:
            self.chunk_ready.emit(bytes(data))
        return len(data)


class STTManager(QObject):
    """Microphone capture (Push-to-Talk & Continuous VAD/Wake-Word) + Faster-Whisper."""

    listening_started = Signal()
    listening_stopped = Signal()
    transcription_ready = Signal(str)
    wake_word_detected = Signal()
    interrupt_requested = Signal()
    mic_level_changed = Signal(float)  # 0.0..1.0 live RMS meter
    vad_state_changed = Signal(bool)  # True when speech active
    stt_state_changed = Signal(str)  # "idle"|"transcribing"|"ready"|"error"
    mic_status_changed = Signal(str)  # "off"|"listening"|"continuous"|"muted"|"disconnected"|"testing"
    mic_test_finished = Signal(bool, float, str)  # (ok, peak_rms, message)
    stt_error = Signal(str)

    MAX_RECORD_MS = 20_000
    CONVERSATION_WINDOW_SEC = 16.0
    SILENCE_END_SEC = 0.85
    MAX_UTTERANCE_SEC = 14.0

    def __init__(
        self,
        project_root: Path,
        logger: logging.Logger,
        model_size: str = "base.en",
        compute_type: str = "int8",
        device: str = "auto",
        language: str = "auto",
        mic_device_id: str = "",
        wake_word: str = "miko",
        wake_word_enabled: bool = True,
        continuous_enabled: bool = False,
        muted: bool = False,
    ) -> None:
        super().__init__()
        self._project_root = project_root
        self._logger = logger
        self._whisper_dir = project_root / "models" / "whisper"
        self._model_size = model_size
        self._compute_type = compute_type
        self._device = device
        self._language = language
        self._mic_device_id = mic_device_id
        self._wake_word = wake_word
        self._wake_word_enabled = wake_word_enabled
        self._continuous_enabled = continuous_enabled
        self._muted = muted
        self._model_cache: dict[str, object] = {}

        self._temp_dir = Path(tempfile.mkdtemp(prefix="miko_stt_"))
        self._capture_counter = 0
        self._active_workers: set[_STTWorker] = set()
        self._shutting_down = False

        # Push-to-talk state
        self._audio_source: QAudioSource | None = None
        self._buffer: QBuffer | None = None
        self._active_format = QAudioFormat()
        self._listening = False
        self._max_timer = QTimer(self)
        self._max_timer.setSingleShot(True)
        self._max_timer.timeout.connect(self.stop_listening)
        self._ptt_monitor_timer = QTimer(self)
        self._ptt_monitor_timer.setInterval(80)
        self._ptt_monitor_timer.timeout.connect(self._on_ptt_monitor_tick)
        self._ptt_last_offset = 0
        self._ptt_start_time = 0.0
        self._ptt_saw_frames = False
        self._ptt_saw_speech = False
        self._ptt_last_speech_time = 0.0
        self._last_transcription = ""
        self._last_error = ""
        self._barge_in_frames = 0

        # Continuous VAD state
        self._cont_source: QAudioSource | None = None
        self._cont_stream: _ContinuousStreamDevice | None = None
        self._cont_format = QAudioFormat()
        self._cont_active = False
        self._noise_floor = 0.008
        self._in_speech = False
        self._speech_bytes = bytearray()
        self._speech_start_time = 0.0
        self._last_speech_time = 0.0
        self._preroll: deque[bytes] = deque(maxlen=6)
        self._conversation_until = 0.0
        self._tts_speaking = False

        # Disconnect recovery timer
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setSingleShot(True)
        self._reconnect_timer.timeout.connect(self._attempt_reconnect)

        # Mic test state
        self._test_source: QAudioSource | None = None
        self._test_buffer: QBuffer | None = None
        self._test_format = QAudioFormat()
        self._test_was_cont = False
        self._test_timer = QTimer(self)
        self._test_timer.setSingleShot(True)
        self._test_timer.timeout.connect(self._finish_mic_test)

    @property
    def is_listening(self) -> bool:
        return self._listening

    @property
    def is_continuous(self) -> bool:
        return self._cont_active and not self._muted

    @property
    def is_muted(self) -> bool:
        return self._muted

    @property
    def mic_device_id(self) -> str:
        return self._mic_device_id

    @property
    def wake_word_enabled(self) -> bool:
        return self._wake_word_enabled

    @property
    def active_sample_rate(self) -> int:
        fmt = self._cont_format if self._cont_active else self._active_format
        return fmt.sampleRate() if fmt.sampleRate() > 0 else 16000

    @property
    def active_channels(self) -> int:
        fmt = self._cont_format if self._cont_active else self._active_format
        return fmt.channelCount() if fmt.channelCount() > 0 else 1

    @property
    def last_transcription(self) -> str:
        return self._last_transcription

    @property
    def last_error(self) -> str:
        return self._last_error

    def set_tts_speaking(self, speaking: bool) -> None:
        """Notify STT whether Miko is currently speaking (raises VAD threshold to avoid echo)."""
        self._tts_speaking = speaking

    def extend_conversation_window(self, seconds: float | None = None) -> None:
        """Keep follow-up listening active without requiring the wake word."""
        dur = seconds if seconds is not None else self.CONVERSATION_WINDOW_SEC
        self._conversation_until = time.monotonic() + dur

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute all microphone capture immediately (privacy control)."""
        self._muted = muted
        if muted:
            if self._listening:
                self._abort_ptt()
            self._stop_continuous_stream()
            self.mic_status_changed.emit("muted")
            self._logger.info("Microphone muted.")
        else:
            self._logger.info("Microphone unmuted.")
            if self._continuous_enabled:
                self.start_continuous()
            else:
                self.mic_status_changed.emit("off")

    def set_device_id(self, device_id: str) -> None:
        """Select a specific microphone device and restart continuous listening if active."""
        self._mic_device_id = device_id
        if self._continuous_enabled and not self._muted:
            self._stop_continuous_stream()
            self.start_continuous()

    def set_wake_word(self, enabled: bool, word: str = "miko") -> None:
        self._wake_word_enabled = enabled
        if word.strip():
            self._wake_word = word.strip().lower()

    def set_language_and_model(self, language: str, model_size: str) -> None:
        self._language = language
        self._model_size = model_size

    def set_continuous_enabled(self, enabled: bool) -> bool:
        """Enable or disable always-on VAD continuous listening."""
        self._continuous_enabled = enabled
        if enabled and not self._muted:
            return self.start_continuous()
        self._stop_continuous_stream()
        self.mic_status_changed.emit("muted" if self._muted else "off")
        return True

    def _select_format(self, device: QAudioDevice) -> QAudioFormat:
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            pref = device.preferredFormat()
            int16_pref = QAudioFormat(pref)
            int16_pref.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            fmt = int16_pref if device.isFormatSupported(int16_pref) else pref
        return fmt

    def start_continuous(self) -> bool:
        """Start always-on VAD listening stream."""
        if self._muted or self._shutting_down:
            self.mic_status_changed.emit("muted")
            return False
        if self._cont_active:
            return True

        device = resolve_audio_input(self._mic_device_id)
        if device.isNull():
            self.mic_status_changed.emit("disconnected")
            self._reconnect_timer.start(3000)
            return False

        fmt = self._select_format(device)
        stream = _ContinuousStreamDevice(self)
        stream.open(QIODevice.OpenModeFlag.WriteOnly)
        stream.chunk_ready.connect(self._on_continuous_chunk)

        source = QAudioSource(device, fmt, self)
        source.stateChanged.connect(self._on_cont_state_changed)
        source.start(stream)

        if _has_audio_error(source):
            err = source.error().name
            self._logger.warning("Continuous mic start error (%s); scheduling retry.", err)
            source.deleteLater()
            stream.close()
            stream.deleteLater()
            self.mic_status_changed.emit("disconnected")
            self._reconnect_timer.start(3000)
            return False

        self._cont_format = fmt
        self._cont_stream = stream
        self._cont_source = source
        self._cont_active = True
        self._in_speech = False
        self._speech_bytes.clear()
        self._preroll.clear()
        self.mic_status_changed.emit("continuous")
        self._logger.info(
            "Continuous listening started on '%s' (%d Hz, %d ch)",
            device.description(),
            fmt.sampleRate(),
            fmt.channelCount(),
        )
        return True

    def _stop_continuous_stream(self) -> None:
        self._reconnect_timer.stop()
        self._cont_active = False
        self._in_speech = False
        self._speech_bytes.clear()
        if self._cont_source is not None:
            self._cont_source.stop()
            self._cont_source.deleteLater()
            self._cont_source = None
        if self._cont_stream is not None:
            self._cont_stream.close()
            self._cont_stream.deleteLater()
            self._cont_stream = None

    def _on_cont_state_changed(self, state: QAudio.State) -> None:
        if not self._cont_active or self._shutting_down:
            return
        if _has_audio_error(self._cont_source):
            self._logger.warning("Microphone disconnected (%s); will retry.", self._cont_source.error().name)
            self._stop_continuous_stream()
            self.mic_status_changed.emit("disconnected")
            if self._continuous_enabled and not self._muted:
                self._reconnect_timer.start(3000)

    def _attempt_reconnect(self) -> None:
        if self._continuous_enabled and not self._muted and not self._cont_active and not self._shutting_down:
            self.start_continuous()

    def _on_continuous_chunk(self, raw_bytes: bytes) -> None:
        if not self._cont_active or self._muted or self._listening:
            return
        pcm16 = self._pcm_to_int16_bytes(raw_bytes, self._cont_format.sampleFormat())
        if not pcm16:
            return

        sr = max(8000, self._cont_format.sampleRate())
        ch = max(1, self._cont_format.channelCount())
        samples = _pcm_int16_to_float32_16k(pcm16, sr, ch)
        if samples.size == 0:
            return

        mult = 4.2 if self._tts_speaking else 2.6
        min_thresh = 0.030 if self._tts_speaking else 0.012
        speech, rms = is_speech_frame(samples, self._noise_floor, min_threshold=min_thresh, multiplier=mult)
        self.mic_level_changed.emit(min(1.0, rms * 6.0))
        self.vad_state_changed.emit(speech)

        if self._tts_speaking:
            if speech and rms > max(0.055, self._noise_floor * 5.0):
                self._barge_in_frames += 1
                if self._barge_in_frames >= 2:
                    self._barge_in_frames = 0
                    self._logger.info("Voice barge-in detected (rms=%.3f); interrupting TTS.", rms)
                    self.interrupt_requested.emit()
            else:
                self._barge_in_frames = 0
        else:
            self._barge_in_frames = 0

        now = time.monotonic()
        if not self._in_speech:
            self._noise_floor = 0.92 * self._noise_floor + 0.08 * min(rms, 0.05)
            self._preroll.append(pcm16)
            if speech:
                self._in_speech = True
                self._speech_start_time = now
                self._last_speech_time = now
                self._speech_bytes = bytearray(b"".join(self._preroll))
                self._preroll.clear()
        else:
            self._speech_bytes.extend(pcm16)
            if speech:
                self._last_speech_time = now

            utterance_dur = now - self._speech_start_time
            silence_dur = now - self._last_speech_time
            if silence_dur >= self.SILENCE_END_SEC or utterance_dur >= self.MAX_UTTERANCE_SEC:
                captured = bytes(self._speech_bytes)
                self._in_speech = False
                self._speech_bytes.clear()
                self._dispatch_transcription(
                    captured,
                    sample_rate=sr,
                    channels=ch,
                    from_continuous=True,
                )

    def test_microphone(self, duration_ms: int = 1200) -> bool:
        """Record a short sample to verify the microphone works and measure RMS."""
        if self._muted:
            self.mic_test_finished.emit(False, 0.0, "Microphone is muted.")
            return False
        device = resolve_audio_input(self._mic_device_id)
        if device.isNull():
            self.mic_test_finished.emit(False, 0.0, "No microphone device detected.")
            return False

        was_cont = self._cont_active
        if was_cont:
            self._stop_continuous_stream()

        fmt = self._select_format(device)
        buf = QBuffer(self)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        src = QAudioSource(device, fmt, self)
        src.start(buf)
        if _has_audio_error(src):
            msg = f"Mic error: {src.error().name}"
            src.deleteLater()
            buf.close()
            buf.deleteLater()
            self.mic_test_finished.emit(False, 0.0, msg)
            if was_cont:
                self.start_continuous()
            return False

        self._test_format = fmt
        self._test_buffer = buf
        self._test_source = src
        self._test_was_cont = was_cont
        self.mic_status_changed.emit("testing")
        self._test_timer.start(max(400, duration_ms))
        return True

    def _finish_mic_test(self) -> None:
        raw = b""
        if self._test_source is not None:
            self._test_source.stop()
            self._test_source.deleteLater()
            self._test_source = None
        if self._test_buffer is not None:
            raw = bytes(self._test_buffer.data())
            self._test_buffer.close()
            self._test_buffer.deleteLater()
            self._test_buffer = None

        pcm16 = self._pcm_to_int16_bytes(raw, self._test_format.sampleFormat())
        samples = _pcm_int16_to_float32_16k(
            pcm16,
            max(8000, self._test_format.sampleRate()),
            max(1, self._test_format.channelCount()),
        )
        rms, _ = compute_rms_and_zcr(samples)
        if samples.size == 0:
            self.mic_test_finished.emit(False, 0.0, "No audio samples received from microphone.")
        elif rms < 0.002:
            self.mic_test_finished.emit(True, rms, "Mic connected, but input level is very quiet (check mute/gain).")
        else:
            self.mic_test_finished.emit(True, rms, f"Microphone working! Signal RMS={rms:.3f}")

        if self._test_was_cont and self._continuous_enabled and not self._muted:
            self.start_continuous()
        else:
            self.mic_status_changed.emit("muted" if self._muted else "off")

    def start_listening(self) -> bool:
        """Start push-to-talk microphone capture; returns True if capture started."""
        if self._muted:
            self.stt_error.emit("Microphone is muted. Unmute to speak.")
            return False
        if self._listening:
            return True

        if self._cont_active:
            self._stop_continuous_stream()

        device = resolve_audio_input(self._mic_device_id)
        if device.isNull():
            self.stt_error.emit("No microphone input device detected.")
            return False

        fmt = self._select_format(device)
        self._active_format = fmt
        buf = QBuffer(self)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        source = QAudioSource(device, fmt, self)
        source.start(buf)
        if _has_audio_error(source):
            err_name = source.error().name
            source.deleteLater()
            buf.close()
            buf.deleteLater()
            self.stt_error.emit(f"Microphone failed to start ({err_name}).")
            return False

        self._buffer = buf
        self._audio_source = source
        self._listening = True
        self._ptt_last_offset = 0
        self._ptt_start_time = time.monotonic()
        self._ptt_saw_frames = False
        self._ptt_saw_speech = False
        self._ptt_last_speech_time = 0.0
        self._max_timer.start(self.MAX_RECORD_MS)
        self._ptt_monitor_timer.start()
        self.listening_started.emit()
        self.mic_status_changed.emit("listening")
        self._logger.info(
            "Microphone recording started (%d Hz, %d ch, fmt=%s)",
            fmt.sampleRate(),
            fmt.channelCount(),
            fmt.sampleFormat().name,
        )
        return True

    def _on_ptt_monitor_tick(self) -> None:
        if not self._listening or self._buffer is None:
            self._ptt_monitor_timer.stop()
            return
        now = time.monotonic()
        if _has_audio_error(self._audio_source):
            err = f"Microphone error during recording ({self._audio_source.error().name})."
            self._last_error = err
            self._abort_ptt()
            self.stt_error.emit(err)
            return

        data = bytes(self._buffer.data())
        if len(data) > self._ptt_last_offset:
            self._ptt_saw_frames = True
            chunk = data[self._ptt_last_offset :]
            self._ptt_last_offset = len(data)
            pcm16 = self._pcm_to_int16_bytes(chunk, self._active_format.sampleFormat())
            samples = _pcm_int16_to_float32_16k(
                pcm16,
                max(8000, self._active_format.sampleRate()),
                max(1, self._active_format.channelCount()),
            )
            speech, rms = is_speech_frame(samples, self._noise_floor, min_threshold=0.010, multiplier=2.3)
            self.mic_level_changed.emit(min(1.0, rms * 6.0))
            self.vad_state_changed.emit(speech)
            if speech:
                self._ptt_saw_speech = True
                self._ptt_last_speech_time = now
            elif self._ptt_saw_speech and (now - self._ptt_last_speech_time) >= 1.15:
                self._logger.info("Auto-stopping PTT after post-speech silence.")
                self.stop_listening()
        elif not self._ptt_saw_frames and (now - self._ptt_start_time) >= 0.9:
            err = "No audio frames arriving from microphone (check Windows mic privacy/mute)."
            self._last_error = err
            self._abort_ptt()
            self.stt_error.emit(err)

    def _abort_ptt(self) -> None:
        self._max_timer.stop()
        self._ptt_monitor_timer.stop()
        self._listening = False
        self.vad_state_changed.emit(False)
        self.mic_level_changed.emit(0.0)
        if self._audio_source is not None:
            self._audio_source.stop()
            self._audio_source.deleteLater()
            self._audio_source = None
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        self.listening_stopped.emit()

    @staticmethod
    def _pcm_to_int16_bytes(pcm_bytes: bytes, sample_format: QAudioFormat.SampleFormat) -> bytes:
        """Normalize captured QAudioSource PCM bytes into little-endian Int16."""
        if not pcm_bytes:
            return b""
        if sample_format == QAudioFormat.SampleFormat.Int16:
            return pcm_bytes[: (len(pcm_bytes) // 2) * 2]
        if sample_format == QAudioFormat.SampleFormat.Float:
            usable = (len(pcm_bytes) // 4) * 4
            arr = np.frombuffer(pcm_bytes[:usable], dtype=np.float32)
            return np.clip(arr * 32767.0, -32768.0, 32767.0).astype(np.int16).tobytes()
        if sample_format == QAudioFormat.SampleFormat.Int32:
            usable = (len(pcm_bytes) // 4) * 4
            arr = np.frombuffer(pcm_bytes[:usable], dtype=np.int32)
            return (arr >> 16).astype(np.int16).tobytes()
        if sample_format == QAudioFormat.SampleFormat.UInt8:
            arr = np.frombuffer(pcm_bytes, dtype=np.uint8).astype(np.int16) - 128
            return (arr * 256).astype(np.int16).tobytes()
        return pcm_bytes[: (len(pcm_bytes) // 2) * 2]

    def stop_listening(self) -> None:
        """Stop push-to-talk microphone capture and transcribe the recorded audio."""
        if not self._listening:
            return
        self._max_timer.stop()
        self._ptt_monitor_timer.stop()
        self._listening = False
        self.vad_state_changed.emit(False)
        self.mic_level_changed.emit(0.0)

        raw_bytes = b""
        if self._audio_source is not None:
            self._audio_source.stop()
            self._audio_source.deleteLater()
            self._audio_source = None
        if self._buffer is not None:
            raw_bytes = bytes(self._buffer.data())
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None

        self.listening_stopped.emit()
        pcm_int16 = self._pcm_to_int16_bytes(raw_bytes, self._active_format.sampleFormat())
        self._dispatch_transcription(
            pcm_int16,
            sample_rate=max(8000, self._active_format.sampleRate()),
            channels=max(1, self._active_format.channelCount()),
            from_continuous=False,
        )

        if self._continuous_enabled and not self._muted:
            self.start_continuous()
        else:
            self.mic_status_changed.emit("muted" if self._muted else "off")

    def _dispatch_transcription(
        self,
        pcm_int16: bytes,
        *,
        sample_rate: int,
        channels: int,
        from_continuous: bool,
    ) -> None:
        min_bytes = max(3200, (sample_rate * channels * 2) // 5)
        if len(pcm_int16) < min_bytes:
            self._logger.info("Ignored short voice recording (%d bytes).", len(pcm_int16))
            if not from_continuous:
                self.transcription_ready.emit("")
            return

        self._capture_counter += 1
        wav_path = self._temp_dir / f"mic_capture_{self._capture_counter}.wav"
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_int16)

        worker = _STTWorker(
            wav_path=wav_path,
            whisper_dir=self._whisper_dir,
            model_size=self._model_size,
            compute_type=self._compute_type,
            model_cache=self._model_cache,
            language=self._language,
            device=self._device,
            from_continuous=from_continuous,
            delete_after=True,
        )
        worker.transcribed.connect(self._on_transcribed)
        worker.failed.connect(self._on_stt_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.add(worker)
        self.stt_state_changed.emit("transcribing")
        worker.start()

    def _cleanup_worker(self, worker: _STTWorker) -> None:
        self._active_workers.discard(worker)
        worker.deleteLater()

    def shutdown(self) -> None:
        """Stop any recording and wait cleanly for running transcription."""
        self._shutting_down = True
        self._test_timer.stop()
        if self._test_source is not None:
            self._test_source.stop()
            self._test_source.deleteLater()
            self._test_source = None
        if self._test_buffer is not None:
            self._test_buffer.close()
            self._test_buffer.deleteLater()
            self._test_buffer = None
        self._stop_continuous_stream()
        if self._listening:
            self._abort_ptt()
        for worker in list(self._active_workers):
            if worker.isRunning():
                worker.wait(5000)
            self._active_workers.discard(worker)
        self._model_cache.clear()
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def _on_transcribed(self, text: str, from_continuous: bool) -> None:
        cleaned = text.strip()
        self._logger.info("STT transcription (cont=%s): %r", from_continuous, cleaned)
        if cleaned:
            self._last_transcription = cleaned
            self.stt_state_changed.emit("ready")
        else:
            self.stt_state_changed.emit("idle")
        if not cleaned:
            if not from_continuous:
                self.transcription_ready.emit("")
            return

        if is_interrupt_command(cleaned):
            self._logger.info("Voice interrupt detected: %r", cleaned)
            self.interrupt_requested.emit()
            return

        if from_continuous and self._wake_word_enabled:
            in_window = time.monotonic() < self._conversation_until
            wake = extract_wake_word(cleaned, self._wake_word)
            if not wake.triggered and not in_window:
                return
            if wake.triggered:
                self.extend_conversation_window()
                self.wake_word_detected.emit()
                if wake.wake_only:
                    return
                cleaned = wake.command_text
            elif in_window:
                self.extend_conversation_window()

        self.transcription_ready.emit(cleaned)

    def _on_stt_failed(self, error_msg: str) -> None:
        self._last_error = error_msg
        self.stt_state_changed.emit("error")
        self._logger.warning("STT transcription failed: %s", error_msg)
        self.stt_error.emit(error_msg)
