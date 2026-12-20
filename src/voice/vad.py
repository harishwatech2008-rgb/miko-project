"""Voice Activity Detection (VAD), wake-word matching, and interruption parsing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import numpy as np

# Immediate cancellation / barge-in phrases
_INTERRUPT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:miko[,\s]+)?(?:wait|stop|hold on|cancel|never\s*mind|shut up|quiet|be quiet)[!.\s]*$", re.I),
    re.compile(r"^(?:miko[,\s]+)?wait[,\s]+stop[!.\s]*$", re.I),
)

# Wake-word prefixes (English + Tanglish/phonetic variants + Tamil)
_WAKE_WORDS: tuple[str, ...] = (
    "hey miko",
    "hi miko",
    "hello miko",
    "ok miko",
    "okay miko",
    "yo miko",
    "miko",
    "meeko",
    "mico",
    "மீகோ",
)


def compute_rms_and_zcr(samples: np.ndarray) -> tuple[float, float]:
    """Compute normalized RMS energy (0..1) and zero-crossing rate (0..1) for float32 audio."""
    if samples.size == 0:
        return 0.0, 0.0
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))
    if samples.size < 2:
        return rms, 0.0
    signs = np.signbit(samples)
    zcr = float(np.mean(signs[1:] != signs[:-1]))
    return rms, zcr


def is_speech_frame(
    samples: np.ndarray,
    noise_floor: float,
    min_threshold: float = 0.012,
    multiplier: float = 2.6,
) -> tuple[bool, float]:
    """Return (is_speech, rms) using adaptive noise floor + ZCR speech band check."""
    rms, zcr = compute_rms_and_zcr(samples)
    gate = max(min_threshold, noise_floor * multiplier)
    if rms < gate:
        return False, rms
    # Reject pure DC hum or ultra-high-frequency hiss if barely above gate
    if rms < gate * 1.4 and (zcr < 0.01 or zcr > 0.65):
        return False, rms
    return True, rms


def is_interrupt_command(text: str) -> bool:
    """Return True if the utterance is an immediate stop/wait/cancel interruption."""
    cleaned = text.strip()
    if not cleaned:
        return False
    return any(pat.match(cleaned) for pat in _INTERRUPT_PATTERNS)


@dataclass(slots=True, frozen=True)
class WakeWordResult:
    """Result of checking an utterance for the wake word."""

    triggered: bool
    command_text: str
    wake_only: bool


def extract_wake_word(text: str, wake_word: str = "miko") -> WakeWordResult:
    """Check if `text` addresses Miko and strip the wake-word prefix."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return WakeWordResult(triggered=False, command_text="", wake_only=False)

    norm = unicodedata.normalize("NFKC", cleaned).lower()
    candidates = [wake_word.lower().strip()] if wake_word.strip() else []
    for w in _WAKE_WORDS:
        if w not in candidates:
            candidates.append(w)

    # Sort longest first so "hey miko" matches before "miko"
    candidates.sort(key=len, reverse=True)

    for cand in candidates:
        pattern = re.compile(
            rf"^(?:[,.\s]*)?{re.escape(cand)}(?:[,:\s\-!?.]+(.*))?$",
            flags=re.IGNORECASE,
        )
        m = pattern.match(norm)
        if m:
            rest_len = len(m.group(1) or "")
            if rest_len == 0:
                return WakeWordResult(triggered=True, command_text="", wake_only=True)
            # Slice original-cased text from the end of the matched prefix
            prefix_end = len(cleaned) - len(m.group(1))
            cmd = cleaned[prefix_end:].strip(" ,:-!?")
            return WakeWordResult(triggered=True, command_text=cmd, wake_only=(not cmd))

        # Also check mid-sentence address like "open chrome, miko"
        mid_pat = re.compile(rf"\b{re.escape(cand)}\b", flags=re.IGNORECASE)
        if mid_pat.search(norm):
            stripped = mid_pat.sub("", cleaned).strip(" ,:-!?")
            stripped = re.sub(r"\s+", " ", stripped).strip()
            return WakeWordResult(
                triggered=True,
                command_text=stripped,
                wake_only=(not stripped),
            )

    return WakeWordResult(triggered=False, command_text=cleaned, wake_only=False)
