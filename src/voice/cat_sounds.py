"""Procedural cat vocalization synthesizer (meow, purr, chirp, yawn, hiss) for Miko."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

_SAMPLE_RATE = 22050


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = _SAMPLE_RATE) -> Path:
    clipped = np.clip(samples, -0.95, 0.95)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return path


def _harmonic_contour(
    freq_curve: np.ndarray,
    amp_env: np.ndarray,
    sr: int = _SAMPLE_RATE,
) -> np.ndarray:
    phase = 2.0 * np.pi * np.cumsum(freq_curve) / sr
    sig = (
        0.60 * np.sin(phase)
        + 0.26 * np.sin(2.0 * phase)
        + 0.10 * np.sin(3.0 * phase)
        + 0.04 * np.sin(4.0 * phase)
    )
    return (sig * amp_env).astype(np.float32)


def synthesize_cat_sound(kind: str, out_wav: Path) -> Path:
    """Synthesize a cute procedural cat vocalization WAV for the given mood/kind."""
    k = kind.lower().strip()
    sr = _SAMPLE_RATE

    if k == "purr":
        dur = 1.15
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        env = np.sin(np.pi * t / dur) ** 0.7
        pulse = 0.55 + 0.45 * np.sin(2.0 * np.pi * 25.0 * t)
        carrier = 0.55 * np.sin(2.0 * np.pi * 115.0 * t) + 0.30 * np.sin(2.0 * np.pi * 230.0 * t)
        samples = 0.24 * env * pulse * carrier
        return _write_wav(out_wav, samples, sr)

    if k in ("curious", "chirp"):
        dur = 0.24
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        freq = 560.0 + 380.0 * (t / dur) ** 1.3
        env = np.sin(np.pi * t / dur) ** 0.8
        samples = 0.28 * _harmonic_contour(freq, env, sr)
        return _write_wav(out_wav, samples, sr)

    if k in ("happy", "playful"):
        dur = 0.32
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        freq = 640.0 + 260.0 * np.sin(np.pi * t / dur) + 45.0 * np.sin(2.0 * np.pi * 22.0 * t)
        env = np.sin(np.pi * t / dur) ** 0.65
        samples = 0.28 * _harmonic_contour(freq, env, sr)
        return _write_wav(out_wav, samples, sr)

    if k in ("sleepy", "yawn"):
        dur = 0.58
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
        freq = 540.0 - 210.0 * (t / dur)
        env = np.sin(np.pi * t / dur) ** 1.1
        samples = 0.22 * _harmonic_contour(freq, env, sr)
        return _write_wav(out_wav, samples, sr)

    if k in ("angry", "hiss"):
        dur = 0.28
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        rng = np.random.default_rng(42)
        noise = rng.normal(0.0, 1.0, size=n)
        # Simple high-pass difference for soft cat hiss/puff
        hp = np.diff(noise, prepend=noise[0]) * 0.5
        growl = 0.35 * np.sin(2.0 * np.pi * 240.0 * t)
        env = np.sin(np.pi * t / dur) ** 0.9
        samples = 0.22 * env * (hp + growl)
        return _write_wav(out_wav, samples, sr)

    # Default "meow" / "attention"
    dur = 0.44
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False)
    freq = 520.0 + 240.0 * np.sin(np.pi * (t / dur) ** 0.8) - 80.0 * (t / dur)
    env = np.sin(np.pi * t / dur) ** 0.75
    samples = 0.28 * _harmonic_contour(freq, env, sr)
    return _write_wav(out_wav, samples, sr)
