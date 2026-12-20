# Privacy & Security Policy (Project Miko 2.0)

1. **Local-First Processing:**
   - Speech-to-Text (`faster-whisper`), Text-to-Speech (`piper-tts`), Screen OCR (`Windows.Media.Ocr`), Memory (`SQLite`), and Wellbeing stats all run **100% locally** on your machine.
   - Local AI chat uses `Ollama` on `127.0.0.1:11434` by default.
2. **Microphone Controls:**
   - You can mute the microphone at any time via **Right-Click -> Voice -> Mute Microphone (Privacy)** or **Settings & Wellbeing -> Voice & Mic**.
   - Temporary voice capture WAVs are deleted immediately after transcription. Raw audio is never archived.
3. **Screen Awareness Controls:**
   - Screen awareness and periodic OCR can be paused or disabled in **Settings & Wellbeing -> Screen & AI**.
   - Screenshots for OCR are deleted immediately after text extraction unless you explicitly ask Miko to `"take a screenshot"`.
4. **Memory & Wellbeing Data:**
   - Stored locally in `data/miko_memory.db` (or `%LOCALAPPDATA%\ProjectMiko\data\miko_memory.db` when packaged).
   - Inspect, export, or delete all memories and usage stats at any time from the **Memory** menu or **Settings & Wellbeing** dialog.
   - Never store passwords or sensitive credentials in memory or config files.
5. **Automation Safety:**
   - Medium/High-risk actions (opening apps, web searches, closing windows) support confirmation prompts (`assistant_confirm_actions`).
   - Arbitrary shell commands from LLM output are never executed.
