"""Offline Text-to-Speech (Piper Neural + Windows SAPI5 + Queue + Cat Sounds) for Project Miko."""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import threading
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from src.core.process import run_hidden
from src.voice.cat_sounds import synthesize_cat_sound

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]


@dataclass(slots=True, frozen=True)
class VoiceInfo:
    """Selectable TTS voice metadata."""

    voice_id: str
    label: str
    backend: str  # "piper" | "sapi"
    model_path: Path | None = None
    sapi_name: str | None = None


def clean_speech_text(text: str) -> str:
    """Strip stage-action asterisks and decorative symbols before TTS synthesis."""
    cleaned = re.sub(r"\*[^*]+\*", " ", text)
    cleaned = cleaned.replace("~", " ").replace("`", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _emotion_length_multiplier(emotion: str) -> float:
    """Return subtle speaking-rate multiplier for emotional expression."""
    e = emotion.lower().strip()
    if e in ("excited", "joyful", "happy_wink", "playful"):
        return 0.91
    if e in ("sleepy", "sad", "crying"):
        return 1.12
    if e in ("angry", "surprised"):
        return 0.93
    return 1.0


def discover_voices(project_root: Path) -> list[VoiceInfo]:
    """Discover installed Piper .onnx voices and Windows SAPI5 voices."""
    voices: list[VoiceInfo] = []
    voices_dir = project_root / "models" / "voices"
    if voices_dir.exists():
        for onnx_file in sorted(voices_dir.glob("*.onnx")):
            stem = onnx_file.stem
            friendly = stem.replace("en_US-", "").replace("en_GB-", "").replace("-", " ").title()
            voices.append(
                VoiceInfo(
                    voice_id=f"piper:{stem}",
                    label=f"{friendly} (Piper Neural)",
                    backend="piper",
                    model_path=onnx_file,
                )
            )

    if winreg is not None:
        reg_path = r"SOFTWARE\Microsoft\Speech\Voices\Tokens"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as root_key:
                count = winreg.QueryInfoKey(root_key)[0]
                for i in range(count):
                    sub_name = winreg.EnumKey(root_key, i)
                    with winreg.OpenKey(root_key, sub_name) as sub_key:
                        try:
                            display_name, _ = winreg.QueryValueEx(sub_key, "")
                        except OSError:
                            display_name = sub_name
                    voices.append(
                        VoiceInfo(
                            voice_id=f"sapi:{display_name}",
                            label=f"{display_name} (Windows SAPI)",
                            backend="sapi",
                            sapi_name=str(display_name),
                        )
                    )
        except OSError:
            pass

    return voices


class _TTSSynthWorker(QThread):
    """Synthesizes speech text into a temporary WAV file off the GUI thread."""

    finished_wav = Signal(int, str)
    failed = Signal(int, str)

    def __init__(
        self,
        request_id: int,
        text: str,
        voice: VoiceInfo,
        out_wav: Path,
        piper_cache: dict[str, object],
        synth_lock: threading.Lock,
        length_scale: float = 0.94,
    ) -> None:
        super().__init__()
        self._request_id = request_id
        self._text = text
        self._voice = voice
        self._out_wav = out_wav
        self._piper_cache = piper_cache
        self._synth_lock = synth_lock
        self._length_scale = length_scale

    def run(self) -> None:
        try:
            if self._voice.backend == "piper" and self._voice.model_path is not None:
                with self._synth_lock:
                    synthesize_with_piper(
                        self._text,
                        self._voice.model_path,
                        self._out_wav,
                        length_scale=self._length_scale,
                        voice_cache=self._piper_cache,
                    )
            elif self._voice.backend == "sapi" and self._voice.sapi_name is not None:
                synthesize_with_sapi(self._text, self._voice.sapi_name, self._out_wav)
            else:
                raise RuntimeError(f"Unsupported voice configuration: {self._voice.voice_id}")
            self.finished_wav.emit(self._request_id, str(self._out_wav))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self._request_id, str(exc))


def synthesize_with_piper(
    text: str,
    model_path: Path,
    out_wav: Path,
    length_scale: float = 0.94,
    voice_cache: dict[str, object] | None = None,
) -> Path:
    """Synthesize speech into a WAV file using an offline Piper ONNX voice model."""
    from piper import PiperVoice, SynthesisConfig  # lazy import keeps startup fast

    cache_key = str(model_path.resolve())
    voice_obj = voice_cache.get(cache_key) if voice_cache is not None else None
    if voice_obj is None:
        voice_obj = PiperVoice.load(str(model_path))
        if voice_cache is not None:
            voice_cache[cache_key] = voice_obj

    syn_cfg = SynthesisConfig(length_scale=max(0.65, min(1.5, length_scale)))
    with wave.open(str(out_wav), "wb") as wav_file:
        voice_obj.synthesize_wav(text, wav_file, syn_config=syn_cfg)
    return out_wav


def synthesize_with_sapi(text: str, sapi_name: str, out_wav: Path) -> Path:
    """Synthesize speech into a WAV file via Windows built-in System.Speech (windowless)."""
    escaped_text = text.replace("'", "''")
    escaped_voice = sapi_name.replace("'", "''")
    escaped_path = str(out_wav).replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SelectVoice('{escaped_voice}'); "
        f"$s.SetOutputToWaveFile('{escaped_path}'); "
        f"$s.Speak('{escaped_text}'); "
        "$s.Dispose()"
    )
    proc = run_hidden(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        timeout=25,
    )
    if proc.returncode != 0 or not out_wav.exists():
        raise RuntimeError(proc.stderr.strip() or "Windows SAPI synthesis failed")
    return out_wav


class TTSManager(QObject):
    """Coordinates selectable offline voices, speech queue, cat sounds, and Qt playback."""

    speaking_started = Signal()
    speaking_finished = Signal()
    tts_error = Signal(str)

    def __init__(
        self,
        project_root: Path,
        logger: logging.Logger,
        preferred_voice_id: str = "piper:en_US-amy-medium",
        enabled: bool = True,
        speech_speed: float = 1.05,
        cat_sounds_enabled: bool = True,
    ) -> None:
        super().__init__()
        self._project_root = project_root
        self._logger = logger
        self._enabled = enabled
        self._speech_speed = max(0.7, min(1.5, float(speech_speed)))
        self._cat_sounds_enabled = cat_sounds_enabled
        self._voices = discover_voices(project_root)
        self._active_voice = self._resolve_voice(preferred_voice_id)
        self._piper_cache: dict[str, object] = {}
        self._synth_lock = threading.Lock()
        self._request_counter = 0
        self._active_request_id = 0
        self._is_busy = False
        self._queue: deque[tuple[str, str]] = deque()  # (text, emotion)
        self._active_workers: set[_TTSSynthWorker] = set()
        self._shutting_down = False
        self._temp_dir = Path(tempfile.mkdtemp(prefix="miko_tts_"))
        self._current_wav: Path | None = None

        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(0.9)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)

    def _resolve_voice(self, preferred_id: str) -> VoiceInfo | None:
        for voice in self._voices:
            if voice.voice_id == preferred_id:
                return voice
        return self._voices[0] if self._voices else None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def speech_speed(self) -> float:
        return self._speech_speed

    @property
    def cat_sounds_enabled(self) -> bool:
        return self._cat_sounds_enabled

    @property
    def is_speaking(self) -> bool:
        return self._is_busy or self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    @property
    def active_voice(self) -> VoiceInfo | None:
        return self._active_voice

    def available_voices(self) -> list[VoiceInfo]:
        """Return all discovered Piper and SAPI voices."""
        return list(self._voices)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.stop()

    def set_speech_speed(self, speed: float) -> None:
        self._speech_speed = max(0.7, min(1.5, float(speed)))

    def set_cat_sounds_enabled(self, enabled: bool) -> None:
        self._cat_sounds_enabled = enabled

    def set_volume(self, volume: float) -> None:
        self._audio_output.setVolume(max(0.0, min(1.0, float(volume))))

    def set_voice(self, voice_id: str) -> bool:
        """Select a voice by voice_id; returns True if found."""
        for voice in self._voices:
            if voice.voice_id == voice_id:
                self._active_voice = voice
                self._logger.info("Active TTS voice set to %s", voice.label)
                return True
        return False

    def speak(self, text: str, *, emotion: str = "neutral", interrupt: bool = False) -> None:
        """Queue or immediately speak text using the active offline TTS voice."""
        if self._shutting_down or not self._enabled or self._active_voice is None:
            return
        cleaned = clean_speech_text(text)
        if not cleaned:
            return

        if interrupt:
            self.stop()
            self._start_utterance(cleaned, emotion)
            return

        if self._is_busy:
            # Cap queue length to avoid stale backlog
            if len(self._queue) < 5:
                self._queue.append((cleaned, emotion))
            return

        self._start_utterance(cleaned, emotion)

    def _start_utterance(self, cleaned: str, emotion: str) -> None:
        if self._active_voice is None or self._shutting_down:
            return
        self._is_busy = True
        self._request_counter += 1
        req_id = self._request_counter
        self._active_request_id = req_id
        out_wav = self._temp_dir / f"speech_{req_id}.wav"
        base_scale = 1.0 / max(0.7, self._speech_speed)
        length_scale = base_scale * _emotion_length_multiplier(emotion)

        worker = _TTSSynthWorker(
            request_id=req_id,
            text=cleaned,
            voice=self._active_voice,
            out_wav=out_wav,
            piper_cache=self._piper_cache,
            synth_lock=self._synth_lock,
            length_scale=length_scale,
        )
        worker.finished_wav.connect(self._on_synth_ready)
        worker.failed.connect(self._on_synth_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.add(worker)
        worker.start()

    def play_cat_sound(self, kind: str = "meow") -> None:
        """Play a short procedural cat vocalization if voice & cat sounds are enabled."""
        if (
            self._shutting_down
            or not self._enabled
            or not self._cat_sounds_enabled
            or self._is_busy
        ):
            return
        self._request_counter += 1
        req_id = self._request_counter
        self._active_request_id = req_id
        out_wav = self._temp_dir / f"cat_{kind}_{req_id}.wav"
        try:
            synthesize_cat_sound(kind, out_wav)
            self._is_busy = True
            self._current_wav = out_wav
            self._player.setSource(QUrl.fromLocalFile(str(out_wav)))
            self.speaking_started.emit()
            self._player.play()
        except Exception as exc:  # noqa: BLE001
            self._is_busy = False
            self._logger.debug("Cat sound failed: %s", exc)

    def _cleanup_worker(self, worker: _TTSSynthWorker) -> None:
        self._active_workers.discard(worker)
        worker.deleteLater()

    def stop(self) -> None:
        """Stop active playback and clear queued utterances."""
        self._queue.clear()
        self._request_counter += 1
        self._active_request_id = self._request_counter
        self._is_busy = False
        if self._player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self._player.stop()
        self._player.setSource(QUrl())

    def shutdown(self) -> None:
        """Release audio resources and wait cleanly for all running workers."""
        self._shutting_down = True
        self.stop()
        for worker in list(self._active_workers):
            if worker.isRunning():
                worker.wait(5000)
            self._active_workers.discard(worker)
        self._piper_cache.clear()
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def _on_synth_ready(self, request_id: int, wav_path: str) -> None:
        if self._shutting_down or request_id != self._active_request_id or not self._enabled:
            return
        self._current_wav = Path(wav_path)
        self._player.setSource(QUrl.fromLocalFile(wav_path))
        self.speaking_started.emit()
        self._player.play()

    def _on_synth_failed(self, request_id: int, error_msg: str) -> None:
        if request_id != self._active_request_id:
            return
        self._is_busy = False
        self._logger.warning("TTS synthesis failed: %s", error_msg)
        self.tts_error.emit(error_msg)
        self._drain_queue()

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.StoppedState:
            was_busy = self._is_busy
            self._is_busy = False
            if was_busy:
                self.speaking_finished.emit()
            self._drain_queue()

    def _drain_queue(self) -> None:
        if self._shutting_down or not self._enabled or self._is_busy:
            return
        if self._queue:
            next_text, next_emotion = self._queue.popleft()
            self._start_utterance(next_text, next_emotion)
