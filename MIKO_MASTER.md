# MIKO_MASTER.md — Project Miko 2.0 Master Engineering Document

**Version:** 2.0.0
**Last Updated:** 2026-12-10
**Hardware Target:** Windows 11/10, AMD Ryzen 7, NVIDIA RTX 3050 Laptop GPU (4 GB VRAM), 16 GB RAM
**Backup Archive:** `backups/miko_v1.0.0_backup.zip`

---

## 1. Project Overview

Project Miko 2.0 is an autonomous, emotionally expressive, voice-first AI desktop companion built with **Python 3.12** and **PySide6**, optimized for local execution on an RTX 3050 (4 GB VRAM) + Ryzen 7 laptop.

### Implemented Subsystems (v2.0.0)
- **Windowless Process & Startup (`src/core/process.py`, `Miko.pyw`):**
  - `hidden_subprocess_kwargs()` / `run_hidden()` using `CREATE_NO_WINDOW` and `SW_HIDE` so background PowerShell/CLI tasks never flash CMD windows.
  - `SingleInstanceGuard` (Windows named mutex) preventing duplicate instances.
  - `set_startup_enabled()` registering `pythonw.exe` or `ProjectMiko.exe` in `HKCU\...\Run`.
- **Continuous Voice Listening & VAD (`src/voice/vad.py`, `src/voice/stt.py`):**
  - Adaptive RMS + ZCR Voice Activity Detection (`is_speech_frame`) with pre-roll ring buffer and silence segmentation.
  - Wake-word detection (`"Miko"`, `"Hey Miko"`, `"மீகோ"`) + 16s conversational follow-up window + immediate voice interrupts (`"wait, stop"`, `"cancel"`).
  - Microphone device selector (`list_audio_inputs`), live level meter, microphone self-test (`test_microphone`), privacy mute (`set_muted`), and automatic disconnect recovery.
  - Faster-Whisper with CUDA `float16` acceleration (verified on RTX 3050) and safe CPU `int8` fallback, plus English/Tamil/Tanglish language options.
- **Expressive TTS & Cat Vocalizations (`src/voice/tts.py`, `src/voice/cat_sounds.py`):**
  - Non-overlapping speech queue with `interrupt=True` support, configurable speed, and emotion-modulated pacing.
  - Procedural cat vocalization synthesizer (`meow`, `purr`, `chirp`, `curious`, `happy`, `sleepy`, `angry`).
  - Speaking animation synchronization (`MikoAnimator.set_speaking`).
- **Advanced Animation & Cat Behavior (`src/animation/behavior.py`, `src/animation/animator.py`):**
  - Behavioral states: `IDLE`, `WANDERING`, `RUNNING`, `SNEAKING`, `JUMPING`, `STRETCHING`, `GROOMING`, `PLAYING`, `PEEKING`, `SITTING_ON_WINDOW`, `SLEEPING` (with sleeping pose shifts).
  - 5 configurable autonomy levels (`quiet`, `normal`, `playful`, `mischievous`, `autonomous`) with fullscreen/meeting/game/focus suppression.
  - Expression alias mapping (`happy`, `confused`, `embarrassed`, `jealous`, `playful`, `affectionate`, `frustrated`, `mischievous`).
- **Personal Care & Digital Wellbeing (`src/wellbeing/tracker.py`):**
  - Active vs unattended usage detection via Win32 `GetLastInputInfo`.
  - Adaptive friend-like break reminders (1h, 2h, 4h, 8h+, late-night, welcome-back) with focus mode and mute-today voice controls.
  - Local SQLite daily/weekly usage & top-apps stats with JSON export and clear controls.
- **Screen Awareness & OCR (`src/vision/window_inspector.py`, `src/vision/screen_observer.py`):**
  - Win32 foreground window inspection, fullscreen detection, and activity classification (`coding`, `browsing`, `video`, `gaming`, `meeting`, `document`).
  - Built-in Windows OCR (`Windows.Media.Ocr`) + automatic error/traceback detection.
- **Secure Windows Automation (`src/assistant/automation.py`, `src/assistant/commands.py`):**
  - Risk-tiered (`LOW`, `MEDIUM`, `HIGH`) actions for Chrome, Edge, VS Code, Notepad, Calculator, Paint, Explorer, Terminal, Task Manager, Settings, window management, volume, screenshots, scrolling, and safe user file search.
- **Contextual AI Brain & Memory (`src/brain/`, `src/memory/`):**
  - Injects live screen context, wellbeing context, mood state, and SQLite facts into `MikoBrain` prompts with automatic `MoodEngine` fallback when Ollama is offline.
- **Unified Settings & Wellbeing Dashboard (`src/ui/settings_dialog.py`):**
  - Tabbed UI for Voice & Mic, Autonomy & UI, Screen & AI, and Wellbeing & Startup.

---

## 2. Development Phases — All Complete

- [x] **Phase 0:** Complete project audit, test verification, and backup (`backups/miko_v1.0.0_backup.zip`).
- [x] **Phase 1:** Fix CMD window suppression (`CREATE_NO_WINDOW`), single-instance guard, and `Miko.pyw` launcher.
- [x] **Phase 2:** Repair microphone & build continuous VAD listening, device selection, mic test, mute, and reconnect recovery.
- [x] **Phase 3:** Upgrade STT (CUDA/CPU, multilingual, wake-word, interrupts) & TTS (speech queue, speed/emotion, cat vocalizations).
- [x] **Phase 4:** Build advanced animation & realistic cat behavior state machine.
- [x] **Phase 5:** Implement autonomy levels, personality, & Personal Care / Digital Wellbeing engine.
- [x] **Phase 6:** Develop screen awareness, active window/fullscreen detection, Windows OCR, and error detection.
- [x] **Phase 7:** Implement risk-gated Windows computer automation.
- [x] **Phase 8:** Expand contextual AI brain & persistent memory integration.
- [x] **Phase 9:** Unified Miko 2.0 integration, Settings & Wellbeing Dashboard, and documentation suite.
- [x] **Phase 10:** Full unit test suite (47/47 passing), smoke tests, and PyInstaller Windows `.exe` packaging.

---

## 3. Setup Notes for Optional Features

- **Ollama (Optional Local LLM):** Install Ollama and run `ollama pull qwen2.5:3b` for full conversational AI. When Ollama is not running, Miko automatically uses her built-in `MoodEngine`.
- **Tamil / Tanglish STT:** Switch **Whisper Model** to `base` or `small` and **Speech Language** to `Auto` in **Settings & Wellbeing -> Voice & Mic** (downloads the multilingual Whisper model once into `models/whisper/`).
