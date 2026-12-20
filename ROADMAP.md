# Roadmap & Feature Status (Project Miko 2.0)

## Status Legend
- **Fully Implemented:** Built, integrated, and verified with automated tests.
- **Implemented with Limitations:** Working end-to-end with documented hardware/asset/OS scope.
- **Requires External Service:** Optional external runtime (e.g., Ollama).

## Subsystem Matrix

| Subsystem | Status | Notes |
| :--- | :--- | :--- |
| Windowless Launch & CMD Suppression | **Fully Implemented** | `CREATE_NO_WINDOW`, `Miko.pyw`, `SingleInstanceGuard`, `ProjectMiko.exe` |
| Hierarchical Bone Rig & Physics | **Fully Implemented** | `ROOT -> body -> [tail, collar -> [bell, paw_tag], head]`, `SecondaryPhysicsSolver` |
| Cat Behaviours & 15+ Expressions | **Implemented with Limitations** | Uses sitting-rig transforms + 12 head sprites + particles; dedicated side-walk sprite frames not in original sheet |
| Continuous Mic, VAD & Wake-Word | **Fully Implemented** | Adaptive RMS/ZCR VAD, wake-word, interrupts, mute, device selector, mic test, CUDA/CPU STT |
| Multilingual STT (English / Tamil / Tanglish) | **Implemented with Limitations** | `base.en` bundled offline; Tamil/Tanglish requires selecting `base`/`small` + `Auto` (downloads once) |
| Expressive TTS & Cat Vocalizations | **Fully Implemented** | Speech queue, speed/emotion pacing, speaking sync, procedural cat sounds |
| Personal Care & Digital Wellbeing | **Fully Implemented** | `GetLastInputInfo` active/idle tracking, 1h/2h/4h/8h+ reminders, focus mode, JSON export |
| Screen Awareness & Windows OCR | **Fully Implemented** | Win32 active window/fullscreen/category + `Windows.Media.Ocr` + error detection |
| Secure Windows Automation & Media | **Fully Implemented** | Risk-tiered (`LOW`/`MEDIUM`/`HIGH`) apps, windows, volume, media keys, screenshots, file search |
| Local AI Brain & SQLite Memory | **Requires External Service (Optional)** | Full LLM via local Ollama (`qwen2.5:3b`); automatic `MoodEngine` fallback offline |
| Self-Diagnostics & DB Backup | **Fully Implemented** | `PRAGMA integrity_check`, atomic `sqlite3.backup()`, privacy-safe JSON report |
| Future Android Companion | **Planned** | Core logic separated from `src/ui/` for future reuse |
