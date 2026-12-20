# Project Miko 🐾

An AI-first, anime-style 2D desktop companion built with **Python** and **PySide6**.

## Current Status (v1.0.0 — Phases 1–10 Complete)

Miko is a complete, interactive, expressive 2D anime desktop companion with a layered animated puppet, autonomous desktop wandering, inactivity sleep, emotional mood tracking, floating anime speech bubbles, offline voice input/output, a local Ollama conversational brain, persistent SQLite memory, safe desktop assistant tools, and standalone Windows packaging.

### Active Features & Controls
- **Desktop Assistant & Persistent Reminders:**
  - Ask Miko `"remind me in 10 minutes to stretch"`, `"list reminders"`, `"what time is it"`, `"what's the date"`, `"battery status"`, `"open calculator"`, or `"search for ..."` (via text or mic!).
  - Right-click Miko -> **Assistant** to set or view reminders, toggle **Confirm App Launches**, or launch whitelisted Windows tools safely.
- **Persistent SQLite Memory:**
  - Remembers your name, preferences, explicit `"remember that ..."` notes, recent conversations, interaction counts, and her mood across restarts (`data/miko_memory.db`).
  - Right-click Miko -> **Memory** to inspect **Remembered Facts**, open **View Memories...**, or reset with **Forget Everything...**.
- **Local AI Conversational Brain (Ollama + Offline Fallback):**
  - Connects asynchronously to local Ollama (`http://127.0.0.1:11434`, defaulting to `qwen2.5:3b` for 4 GB VRAM GPUs) so Miko replies in character with matching facial expressions, mood shifts, and actions.
  - Right-click Miko -> **AI Brain** to toggle local AI, check Ollama connection status, switch installed models, or clear session chat history. Falls back automatically to the built-in `MoodEngine` if Ollama is offline or not installed yet.
- **Offline Voice Output (Piper Neural TTS + Windows SAPI5):**
  - Miko speaks her reactions and replies aloud using local Piper ONNX neural voices (`Amy Medium`, `Kristin Medium`) or installed Windows SAPI5 voices.
  - Right-click Miko -> **Voice** to toggle **Voice Output (TTS)** or switch voices under **Select Voice**.
- **Offline Voice Input (Faster-Whisper STT):**
  - Right-click Miko -> **Speak to Miko (Mic)** or click **Mic** inside the quick-chat bubble to record your voice and transcribe it locally on CPU (`base.en`, `int8`).
- **Mood & Personality Engine:** Tracks Miko's `affection`, `energy`, `playfulness`, `curiosity`, and `annoyance` so her reactions, idle expressions, and lines adapt dynamically.
- **Floating Speech & Quick-Chat Bubble:**
  - Right-click Miko (or the tray icon) -> **Talk to Miko...** to chat with her directly.
  - Reaction bubbles appear automatically above Miko (flipping below if near the top screen edge) and can be toggled with **Show Speech Bubbles**.
- **Playful & Naughty Reactions:**
  - **Quick click / tap:** Playful bounce, sparks, and cheerful lines.
  - **Rapid poking (4+ quick taps):** Miko gets feisty (`Angry / Naughty`) and warns your cursor!
  - **Double-click or head petting:** Floating pink hearts, `Blushing` / `Joyful` expressions, and fast tail wag.
  - **Give Treat:** Right-click -> **Give Treat** for an `Excited` snack boost.
- **Autonomous Movement & Sleep:** Periodic hopping across the desktop with screen-edge turnaround, plus inactivity sleep (`Zzz`) after 60 seconds.
- **Window Controls:** Drag anywhere, toggle **Always on Top**, resize (`220 / 300 / 380 px`), lock any of the 12 expressions, or switch between **Animated Puppet** and **Static Master Reference**.

## Quick Start (Windows)

```powershell
# 1. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Run Miko
python main.py
```

If setting up from scratch:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/process_assets.py
python main.py
```

### Building the Standalone Windows App (`PyInstaller`)

```powershell
.\.venv\Scripts\Activate.ps1
python scripts/build_exe.py
# Output executable: dist\ProjectMiko\ProjectMiko.exe
```

## Project Structure

- `assets/original/full_body/` — Untouched master full-body reference and pose concept sheet
- `assets/body_parts/` — Untouched composite body-parts sheet
- `assets/expressions/` — Untouched 3×4 expression sheet
- `assets/processed/` — Extracted transparent RGBA PNG layers & `manifest.json`
- `assets/config/` — Declarative puppet rig layout (`rig_sitting.json`)
- `src/core/` — Configuration loader/saver (`config.py`), frozen/source path resolver (`paths.py`), and rotating file logger (`logger.py`)
- `src/animation/` — Layered `PuppetRig` (`rig.py`), procedural `MikoAnimator` (`animator.py`), `DesktopBehaviorController` (`behavior.py`), and particle renderer (`particles.py`)
- `src/personality/` — Mood state model & personality responder (`mood.py`)
- `src/memory/` — Thread-safe SQLite memory store (`store.py`) and user fact extractor (`extractor.py`)
- `src/assistant/` — Safe whitelisted app launcher & utility commands (`commands.py`) and SQLite reminders (`reminders.py`)
- `src/brain/` — Pure-stdlib Ollama REST client (`ollama_client.py`) and async `MikoBrain` (`brain.py`)
- `src/voice/` — Offline Piper/SAPI5 TTS (`tts.py`) and QtMic + Faster-Whisper STT (`stt.py`)
- `src/ui/` — Transparent PySide6 pet window (`pet_window.py`) and floating speech/chat bubble (`speech_bubble.py`)
- `models/` — Local Piper ONNX voice models (`voices/`) and cached Faster-Whisper model (`whisper/`)
- `scripts/` — Asset inspection (`audit_assets.py`), non-destructive extraction (`process_assets.py`), and PyInstaller build (`build_exe.py`)
- `tests/` — Unit tests (`test_core.py`, `test_animation.py`, `test_behavior.py`, `test_personality.py`, `test_voice.py`, `test_brain.py`, `test_memory.py`, `test_assistant.py`, `test_packaging.py`)
- `docs/` — Asset inventory and development milestone log
