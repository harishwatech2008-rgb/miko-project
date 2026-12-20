# Architecture Overview (Project Miko 2.0)

## Modular Layering (Android-Extensible Core)

```
main.py / Miko.pyw
 └── src/core/          Config, paths, rotating logger, Windows process/startup, diagnostics
 └── src/ui/            MikoPetWindow (transparent overlay), MikoBubbleWindow, MikoSettingsDialog
      ├── src/animation/   Hierarchical PuppetRig, MikoAnimator, SecondaryPhysicsSolver,
      │                    DesktopBehaviorController, FloatingParticles
      ├── src/personality/ MoodEngine & MoodState
      ├── src/voice/       STTManager (VAD + Wake-Word + Faster-Whisper),
      │                    TTSManager (Queue + Piper/SAPI5), CatSounds
      ├── src/brain/       MikoBrain & OllamaClient (async QThread, MoodEngine fallback)
      ├── src/memory/      MemoryStore (SQLite WAL) & fact extractor
      ├── src/vision/      Win32 ActiveWindowInfo, ScreenObserver & Windows OCR
      ├── src/wellbeing/   WellbeingTracker (GetLastInputInfo active/idle, break reminders)
      └── src/assistant/   AssistantEngine, ReminderManager, Win32 Automation (Risk-tiered)
```

## Threading & Safety Model
- **Main UI Thread:** Qt event loop, 60 FPS animation tick, transparent `QPainter` rendering, tray & bubble UI.
- **Background `QThread` Workers:** Whisper STT transcription, Piper/SAPI5 TTS synthesis, Ollama HTTP inference, Windows OCR recognition.
- **Process Safety:** All background CLI/PowerShell calls use `CREATE_NO_WINDOW` + `SW_HIDE` via `src/core/process.py`.
