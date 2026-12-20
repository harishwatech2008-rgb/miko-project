# Project Miko — Development Log & Milestone Tracker

## Milestone Status

- [x] **Phase 1: Asset Inspection & Project Foundation**
  - Audited all 4 uploaded artwork assets and documented dimensions, alpha channels, design consistency, and gaps.
  - Designed modular architecture (`src/core`, `src/animation`, `src/personality`, `src/ui`, `scripts`, `assets`, `docs`).
  - Selected **Hybrid Layered 2D Puppet + Pose Sprite System** as the animation strategy.
  - Installed Python `3.12.10` and created isolated virtual environment `.venv`.
- [x] **Phase 2: Transparent Desktop Pet Application (Starter)**
  - Transparent frameless desktop window (`WA_TranslucentBackground`).
  - Always-on-top toggle, left-click dragging with screen clamping, size presets, system tray icon, and clean exit.
- [x] **Phase 3: Character Assembly & Animation System**
  - Non-destructive asset extractor (`scripts/process_assets.py`) generating 12 clean expression PNGs and 19 body-part PNGs under `assets/processed/`.
  - Declarative sitting rig layout (`assets/config/rig_sitting.json`), layered `QPainter` renderer (`src/animation/rig.py`), and 60 FPS procedural animator (`src/animation/animator.py`).
- [x] **Phase 4: Desktop Movement & Interactions**
  - Autonomous desktop behavior state machine (`src/animation/behavior.py`) with `IDLE`, `WANDERING`, and `SLEEPING` states, screen-edge turnaround, inactivity sleep (`Zzz`), and heart/spark particles (`src/animation/particles.py`).
- [x] **Phase 5: Expressions, Moods & Personality**
  - Emotional state model & personality responder (`src/personality/mood.py`) tracking `affection`, `energy`, `playfulness`, `curiosity`, and `annoyance`.
  - Rapid-poke naughty reactions, treat boosts, mood-driven resting expressions, and intent-based quick-chat responses.
  - Frameless floating anime speech & quick-chat bubble (`src/ui/speech_bubble.py`) with automatic screen-edge flipping and **Talk to Miko...** / **Give Treat** menu controls.
- [x] **Phase 6: Voice Input & Output (faster-whisper + Piper TTS)**
  - Offline speech-to-text (`src/voice/stt.py`, `faster-whisper` `base.en` `int8` CPU) with Qt microphone capture (`QAudioSource` / `QMediaDevices`), PCM normalization/resampling to 16 kHz mono float32, and push-to-talk controls (`Mic` / `Stop` button and **Speak to Miko (Mic)** menu item).
  - Selectable offline neural voices (`src/voice/tts.py`, `piper-tts` with `en_US-amy-medium` and `en_US-kristin-medium` plus Windows SAPI5 discovery), background synthesis queue, and thread-safe worker shutdown.
  - Verified with `tests/test_voice.py` including offline Piper TTS -> Faster-Whisper STT round-trip transcription.
- [x] **Phase 7: Local AI Conversational Brain (Ollama 3B class for 4 GB VRAM)**
  - Pure-stdlib Ollama REST client (`src/brain/ollama_client.py`) and asynchronous `MikoBrain` orchestrator (`src/brain/brain.py`) supporting structured JSON replies (`reply`, `expression`, `action`), mood-aware system prompts, and sliding session history.
  - Integrated **AI Brain** menu controls (enable/disable, connection status, model selector, connection check, clear history) into `src/ui/pet_window.py`, `src/core/config.py`, and `config.json` (`v0.6.0`), with automatic fallback to `MoodEngine` whenever Ollama is offline.
  - Verified with `tests/test_brain.py` using a local mock Ollama HTTP server and offline fallback checks.
- [x] **Phase 8: Memory & Intelligent Behaviour (SQLite)**
  - Local SQLite persistence (`src/memory/store.py`, `data/miko_memory.db`) storing `mood_snapshot`, `conversations`, `facts`, and `interaction_stats`.
  - Automatic deterministic fact extraction (`src/memory/extractor.py`) capturing user name, preferences/favorites, dislikes, and explicit `remember that ...` notes; wired into both `MikoBrain` prompt injection and `MoodEngine` offline recall.
  - Added **Memory** menu (**View Memories...**, **Forget Everything...**), personalized greetings, and verified cross-restart persistence in `tests/test_memory.py`.
- [x] **Phase 9: Desktop Assistant Capabilities**
  - Persistent SQLite reminder & timer engine (`src/assistant/reminders.py`) with human duration parsing, 1-second polling, tray + speech-bubble + voice notifications.
  - Safe desktop assistant command router (`src/assistant/commands.py`) for time/date, battery status, URL-encoded web search, and whitelisted Windows app launching (`SAFE_APP_CATALOG`) with confirmation gating (`assistant_confirm_actions`).
  - Integrated **Assistant** submenu (**Set Reminder...**, **Pending Reminders**, **Open Notepad / Calculator**, toggles) into `src/ui/pet_window.py` and verified with `tests/test_assistant.py`.
- [x] **Phase 10: Optimization, Testing & Packaging (PyInstaller)**
  - Added frozen/source runtime path separation (`src/core/paths.py`), user settings persistence (`save_config` + **Save Settings** menu), and sleep/hidden-window repaint throttling in `MikoPetWindow`.
  - Created `project_miko.spec` and `scripts/build_exe.py` (auto-generates `build/miko.ico` and builds `dist/ProjectMiko/ProjectMiko.exe` with bundled artwork, Piper voices, and Whisper cache).
  - Added `tests/test_packaging.py` and verified all unit tests plus `--smoke-test` on both source (`main.py`) and packaged (`ProjectMiko.exe`).

---

## Session Log

### 2026-12-03 — Initial Setup & Phase 1/2 Foundation
- Created workspace at `project-miko/` and copied all 4 original artwork files untouched into `assets/`.
- Installed Python 3.12.10 via `winget`.
- Created `config.json`, `requirements.txt`, `src/core/config.py`, `src/core/logger.py`, `src/ui/pet_window.py`, `main.py`, and `scripts/audit_assets.py`.

### 2026-12-03 — Phase 3 Character Assembly & Layered Animation
- Upgraded `scripts/process_assets.py` with curved DP minimum-energy seam splitting, exterior dark-red bokeh cleanup (`10_blushing`), and stray-island filtering (`12_begging_hearts`).
- Calibrated `assets/config/rig_sitting.json` visually against `miko_master_reference.png`.
- Implemented `src/animation/rig.py`, `src/animation/animator.py`, and `tests/test_animation.py`.

### 2026-12-03 — Phase 4 Desktop Movement & Interactions
- Added `src/animation/behavior.py`, `src/animation/particles.py`, and `tests/test_behavior.py`.
- Integrated autonomous wandering, screen-edge turnaround, inactivity sleep, and floating heart/spark/Zzz particles (`v0.3.0`).

### 2026-12-03 — Phase 5 Expressions, Moods & Personality
- Added `src/personality/mood.py` (`MoodState`, `MoodReaction`, `MoodEngine`) and `src/ui/speech_bubble.py` (`MikoBubbleWindow`).
- Wired rapid-poke naughty detection, **Talk to Miko...** quick chat, **Give Treat**, mood badge, and **Show Speech Bubbles** toggle into `src/ui/pet_window.py` and `config.json` (`v0.4.0`).
- Added `tests/test_personality.py` (15 total tests passing) and verified `main.py --smoke-test`.

### 2026-12-03 — Phase 6 Voice Input & Output
- Installed `faster-whisper>=1.1.0` and `piper-tts>=1.3.0`; cached `Systran/faster-whisper-base.en` in `models/whisper/` and Piper voices (`en_US-amy-medium`, `en_US-kristin-medium`) in `models/voices/`.
- Implemented `src/voice/tts.py` (`TTSManager`, `discover_voices`, `synthesize_with_piper`, `synthesize_with_sapi`) and `src/voice/stt.py` (`STTManager`, `transcribe_wav_file`).
- Wired **Voice Output (TTS)**, **Select Voice**, **Speak to Miko (Mic)**, and the chat bubble `Mic` button into `src/ui/pet_window.py`, `src/ui/speech_bubble.py`, `src/core/config.py`, and `config.json` (`v0.5.0`).
- Fixed `faster-whisper` / `av 19.0.2` WAV decoding crash by loading and resampling WAV PCM directly to 16 kHz mono `float32` NumPy arrays, added multi-format mic PCM normalization, and fixed `TTSManager` / `STTManager` worker tracking for clean `QThread` shutdown.
- Expanded `tests/test_voice.py` and verified all 21 unit tests + `main.py --smoke-test` pass.

### 2026-12-03 — Phase 7 Local AI Conversational Brain
- Built `src/brain/ollama_client.py` (`OllamaClient`, `build_system_prompt`, `parse_brain_response`) and `src/brain/brain.py` (`MikoBrain`, `BrainReply`).
- Added LLM configuration settings (`llm_enabled`, `llm_provider`, `llm_base_url`, `llm_model` defaulting to `qwen2.5:3b` for 4 GB RTX 3050 VRAM, `llm_timeout_seconds`) to `config.json` (`v0.6.0`) and `src/core/config.py`.
- Wired `MikoBrain` into `src/ui/pet_window.py` with live thinking indicators, mood-coupled expressions/actions, **AI Brain** submenu controls, and clean `QThread` shutdown.
- Added `tests/test_brain.py` (mock Ollama HTTP server + offline fallback tests) and verified all unit tests + `main.py --smoke-test` pass.

### 2026-12-03 — Phase 8 Memory & Intelligent Behaviour (SQLite)
- Created `src/memory/store.py` (`MemoryStore`) and `src/memory/extractor.py` (`extract_user_facts`) using Python's built-in `sqlite3` in WAL mode (`data/miko_memory.db`, added `data/` to `.gitignore`).
- Integrated `MemoryStore` into `MikoBrain` (conversation preload, automatic fact storage, relevant memory prompt injection), `MoodEngine` (offline recall for `"what is my name"`, `"what do you remember"`, and `"remember that ..."`), and `MikoPetWindow` (persisted mood restore/save, personalized chat greeting, **Memory** menu).
- Added `memory_enabled` and `memory_db_path` to `config.json` (`v0.7.0`) and `src/core/config.py`.
- Added `tests/test_memory.py` and verified all unit tests + `main.py --smoke-test` pass.

### 2026-12-03 — Phase 9 Desktop Assistant Capabilities
- Created `src/assistant/reminders.py` (`ReminderManager`, `parse_duration_seconds`, `format_duration`) and `src/assistant/commands.py` (`AssistantEngine`, `SAFE_APP_CATALOG`, `get_battery_status_text`).
- Added `assistant_enabled` and `assistant_confirm_actions` to `config.json` (`v0.8.0`) and `src/core/config.py`.
- Wired `AssistantEngine` and `ReminderManager` into `src/ui/pet_window.py` (chat/voice command interception before LLM chat, confirmation prompt before launching apps/browser searches, tray + bubble + voice reminder alerts, **Assistant** menu).
- Added `tests/test_assistant.py` and verified all unit tests + `main.py --smoke-test` pass.

### 2026-12-03 — Phase 10 Optimization, Testing & Packaging
- Added `src/core/paths.py` (`RuntimePaths`, `resolve_runtime_paths`) so frozen PyInstaller builds read bundled assets from `_MEIPASS` while storing logs, SQLite DBs, and saved settings in `%LOCALAPPDATA%\ProjectMiko`.
- Added `save_config()` in `src/core/config.py`, **Save Settings** in `src/ui/pet_window.py`, and animation repaint throttling when hidden or sleeping (`v1.0.0`).
- Created `project_miko.spec` and `scripts/build_exe.py`, installed `pyinstaller`, built `dist/ProjectMiko/ProjectMiko.exe`, and verified `--smoke-test` + `tests/test_packaging.py` + the full unit test suite.
