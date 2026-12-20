# Troubleshooting (Project Miko 2.0)

## 1. Microphone Not Hearing You
- Open **Right-Click -> Settings & Wellbeing... -> Voice & Mic**.
- Select your physical microphone from the **Microphone** dropdown (avoid "Stereo Mix" or disconnected headsets).
- Click **Test Microphone** and speak — verify the level bar moves and RMS > `0.005`.
- Make sure **Mute Microphone (Privacy)** is unchecked and Windows **Settings -> Privacy & security -> Microphone** allows desktop apps.

## 2. Ollama AI Brain Shows "Offline (Fallback Mode)"
- Miko works offline using her built-in `MoodEngine`, or you can install [Ollama](https://ollama.com) for full LLM conversations:
  ```powershell
  ollama pull qwen2.5:3b
  ollama serve
  ```
- Click **Right-Click -> AI Brain -> Check Ollama Connection**.

## 3. Tamil / Tanglish Speech Recognition
- The default `base.en` Whisper model is English-only (fast and lightweight).
- For Tamil / Tanglish support, switch **Whisper Model** to `base` or `small` and **Speech Language** to `Auto` in **Settings & Wellbeing -> Voice & Mic** (requires internet once to download the multilingual model into `models/whisper/`).

## 4. CMD Window Appearing on Launch
- Always launch via `ProjectMiko.exe` (packaged) or `.\.venv\Scripts\pythonw.exe Miko.pyw` (source) instead of `python.exe main.py`.
