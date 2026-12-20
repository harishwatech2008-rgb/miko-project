# System Requirements & Dependencies (Project Miko 2.0)

## Target Hardware & OS
- **OS:** Windows 10 / Windows 11 (64-bit)
- **CPU:** AMD Ryzen 7 (or equivalent multi-core x64 CPU)
- **GPU:** NVIDIA GeForce RTX 3050 Laptop GPU (4 GB VRAM) — optional CUDA acceleration for Faster-Whisper (`float16`), automatic CPU `int8` fallback
- **RAM:** 16 GB recommended (8 GB minimum)

## Python & Core Libraries (`requirements.txt`)
- `PySide6>=6.7.0` — Transparent overlay UI, QtMultimedia audio I/O, system tray, settings dashboard
- `numpy>=1.26.0` — Audio PCM resampling, VAD energy/ZCR math, procedural cat sound synthesis
- `pillow>=10.0.0` — Screen capture (`ImageGrab`), asset processing, `.ico` generation
- `faster-whisper>=1.1.0` — Offline speech-to-text (CUDA `float16` or CPU `int8`)
- `piper-tts>=1.3.0` — Offline neural ONNX text-to-speech (`Amy Medium`, `Kristin Medium`)
- `pyinstaller>=6.0.0` — Standalone Windows `.exe` packaging

## Optional External Services
- **Ollama** (`http://127.0.0.1:11434`, `qwen2.5:3b` recommended for 4 GB VRAM) — Local conversational LLM. Falls back automatically to `MoodEngine` when offline.
- **Windows Built-in OCR** (`Windows.Media.Ocr`) — Included in Windows 10/11; no extra install required.
