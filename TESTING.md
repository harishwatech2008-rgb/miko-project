# Testing Guide (Project Miko 2.0)

## Running the Automated Test Suite

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Smoke Test (Windowless / GUI Lifecycle)

```powershell
# Source mode (no CMD window with pythonw)
.\.venv\Scripts\pythonw.exe Miko.pyw --smoke-test

# Packaged executable
.\dist\ProjectMiko\ProjectMiko.exe --smoke-test
```

## Test Modules

- `tests/test_core.py` — Config loading/validation, sprite loading, always-on-top.
- `tests/test_process.py` — `CREATE_NO_WINDOW` subprocess flags, `SingleInstanceGuard`, `pythonw` startup command.
- `tests/test_animation.py` — Puppet rig layers, 12 expressions, blinking, tap/pet reactions.
- `tests/test_behavior.py` — Desktop wandering, screen-edge turnaround, inactivity sleep, particles.
- `tests/test_personality.py` — Mood state clamping, rapid-poke reactions, speech bubble positioning.
- `tests/test_vad.py` — VAD RMS/ZCR speech detection, wake-word & interrupt parsing, cat vocalizations, audio device listing.
- `tests/test_voice.py` — Piper TTS -> Faster-Whisper STT round-trip, voice switching, clean shutdown.
- `tests/test_brain.py` — Ollama REST client, mock server, offline fallback.
- `tests/test_memory.py` — SQLite persistence, fact extraction, prompt injection.
- `tests/test_assistant.py` — Reminders, duration parsing, safe app launch confirmations.
- `tests/test_wellbeing.py` — Active vs unattended idle detection, adaptive 1h/2h break reminders, focus mode, JSON export.
- `tests/test_vision.py` — Win32 active window classification, error extraction, Windows OCR.
- `tests/test_packaging.py` — Runtime path resolution, settings save, PyInstaller spec validation.
