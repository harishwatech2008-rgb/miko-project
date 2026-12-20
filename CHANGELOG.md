# Changelog

## [2.0.0] — 2026-12-10
### Added
- **Windowless Launch & Process Stability (`src/core/process.py`, `Miko.pyw`):**
  - `CREATE_NO_WINDOW` + `SW_HIDE` wrapper (`run_hidden`) for background PowerShell/CLI calls so no unwanted CMD windows flash.
  - `SingleInstanceGuard` (Windows named mutex) preventing duplicate instances.
  - Windows startup registration using `pythonw.exe` or `ProjectMiko.exe`.
- **Continuous Voice Listening & VAD (`src/voice/vad.py`, `src/voice/stt.py`):**
  - Adaptive RMS + ZCR Voice Activity Detection (VAD) and silence segmentation.
  - Wake-word detection (`"Miko"`, `"Hey Miko"`, `"மீகோ"`) with 16s conversational follow-up window.
  - Voice interruption phrases (`"wait, stop"`, `"cancel"`).
  - Microphone device selector, live level meter, microphone self-test, mute/privacy toggle, and automatic disconnect recovery.
  - CUDA `float16` acceleration on RTX 3050 with safe CPU `int8` fallback, plus English/Tamil/Tanglish language options.
- **Expressive TTS & Cat Vocalizations (`src/voice/tts.py`, `src/voice/cat_sounds.py`):**
  - Non-overlapping speech queue with `interrupt=True` support, configurable speed, and emotion-modulated pacing.
  - Procedural cat vocalizations (`meow`, `purr`, `chirp`, `curious`, `happy`, `sleepy`, `angry`).
  - Speaking animation synchronization (`set_speaking`).
- **Advanced Cat Animation & Autonomy (`src/animation/behavior.py`, `src/animation/animator.py`):**
  - Added `RUNNING`, `SNEAKING`, `JUMPING`, `STRETCHING`, `GROOMING`, `PLAYING`, `PEEKING`, `SITTING_ON_WINDOW`, and sleeping pose shifts.
  - 5 configurable autonomy levels (`quiet`, `normal`, `playful`, `mischievous`, `autonomous`) with fullscreen/meeting/game suppression.
- **Personal Care & Digital Wellbeing (`src/wellbeing/tracker.py`):**
  - Active vs unattended usage detection via Win32 `GetLastInputInfo`.
  - Adaptive friend-like break reminders (1h, 2h, 4h, 8h+, late-night, welcome-back) with focus mode and mute-today voice controls.
  - Local SQLite daily/weekly usage & top-apps stats with JSON export and clear controls.
- **Screen Awareness & OCR (`src/vision/window_inspector.py`, `src/vision/screen_observer.py`):**
  - Win32 foreground window & fullscreen/activity classification (`coding`, `browsing`, `video`, `gaming`, `meeting`, `document`).
  - Built-in Windows OCR (`Windows.Media.Ocr`) + automatic error/traceback detection.
- **Secure Windows Automation (`src/assistant/automation.py`, `src/assistant/commands.py`):**
  - Risk-tiered (`LOW`, `MEDIUM`, `HIGH`) controls for Chrome, Edge, VS Code, window management, volume, screenshots, scrolling, and user file search.
- **Settings & Wellbeing Dashboard (`src/ui/settings_dialog.py`):**
  - Tabbed GUI for Voice & Mic, Autonomy & UI, Screen & AI, and Wellbeing & Startup.

## [1.0.0] — 2026-12-03
- Initial Phases 1–10 prototype (Puppet rig, Push-to-Talk STT, Piper TTS, Ollama brain, SQLite memory, basic assistant, PyInstaller `.exe`).
