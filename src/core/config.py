"""Configuration loader and validator for Project Miko."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(slots=True)
class MikoConfig:
    """Validated runtime settings loaded from config.json."""

    app_name: str = "Project Miko"
    version: str = "1.0.0"
    render_mode: str = "puppet"
    rig_config_path: str = "assets/config/rig_sitting.json"
    default_expression: str = "neutral"
    animation_fps: int = 60
    wander_enabled: bool = True
    inactivity_sleep_seconds: int = 60
    show_speech_bubbles: bool = True
    voice_enabled: bool = True
    voice_id: str = "piper:en_US-amy-medium"
    speech_speed: float = 1.05
    cat_sounds_enabled: bool = True
    continuous_listening: bool = False
    mic_device_id: str = ""
    mic_muted: bool = False
    wake_word: str = "miko"
    wake_word_enabled: bool = True
    whisper_model: str = "base.en"
    whisper_compute_type: str = "int8"
    whisper_device: str = "auto"
    whisper_language: str = "auto"
    autonomy_level: str = "normal"
    screen_awareness_enabled: bool = True
    screen_interval_seconds: int = 8
    auto_ocr_enabled: bool = False
    wellbeing_enabled: bool = True
    click_through: bool = False
    start_with_windows: bool = False
    llm_enabled: bool = True
    llm_provider: str = "ollama"
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:3b"
    llm_timeout_seconds: int = 25
    memory_enabled: bool = True
    memory_db_path: str = "data/miko_memory.db"
    assistant_enabled: bool = True
    assistant_confirm_actions: bool = True
    sprite_path: str = "assets/original/full_body/miko_master_reference.png"
    display_height: int = 300
    always_on_top: bool = True
    initial_position: str = "bottom_right"
    screen_margin: int = 24
    log_level: str = "INFO"


def load_config(
    project_root: Path,
    config_filename: str = "config.json",
    data_root: Path | None = None,
) -> MikoConfig:
    """Load configuration from JSON, preferring user overrides in `data_root`.

    Raises:
        ValueError: If config.json contains invalid JSON or out-of-range values.
    """
    user_file = (data_root / config_filename) if data_root is not None else None
    if user_file is not None and user_file.exists():
        config_file = user_file
    else:
        config_file = project_root / config_filename
    if not config_file.exists():
        return MikoConfig()

    try:
        raw = json.loads(config_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {config_file}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {config_file}, got {type(raw).__name__}")

    defaults = MikoConfig()
    display_height = int(raw.get("display_height", defaults.display_height))
    if not 80 <= display_height <= 1200:
        raise ValueError(f"display_height must be between 80 and 1200, got {display_height}")

    screen_margin = int(raw.get("screen_margin", defaults.screen_margin))
    if not 0 <= screen_margin <= 500:
        raise ValueError(f"screen_margin must be between 0 and 500, got {screen_margin}")

    render_mode = str(raw.get("render_mode", defaults.render_mode)).lower()
    if render_mode not in ("puppet", "static"):
        raise ValueError(f"render_mode must be 'puppet' or 'static', got {render_mode!r}")

    animation_fps = int(raw.get("animation_fps", defaults.animation_fps))
    if not 10 <= animation_fps <= 120:
        raise ValueError(f"animation_fps must be between 10 and 120, got {animation_fps}")

    sleep_secs = int(raw.get("inactivity_sleep_seconds", defaults.inactivity_sleep_seconds))
    if sleep_secs != 0 and not 10 <= sleep_secs <= 3600:
        raise ValueError(
            f"inactivity_sleep_seconds must be 0 (disabled) or 10..3600, got {sleep_secs}"
        )

    llm_timeout_seconds = int(raw.get("llm_timeout_seconds", defaults.llm_timeout_seconds))
    if not 3 <= llm_timeout_seconds <= 120:
        raise ValueError(
            f"llm_timeout_seconds must be between 3 and 120, got {llm_timeout_seconds}"
        )

    return MikoConfig(
        app_name=str(raw.get("app_name", defaults.app_name)),
        version=str(raw.get("version", defaults.version)),
        render_mode=render_mode,
        rig_config_path=str(raw.get("rig_config_path", defaults.rig_config_path)),
        default_expression=str(raw.get("default_expression", defaults.default_expression)),
        animation_fps=animation_fps,
        wander_enabled=bool(raw.get("wander_enabled", defaults.wander_enabled)),
        inactivity_sleep_seconds=sleep_secs,
        show_speech_bubbles=bool(
            raw.get("show_speech_bubbles", defaults.show_speech_bubbles)
        ),
        voice_enabled=bool(raw.get("voice_enabled", defaults.voice_enabled)),
        voice_id=str(raw.get("voice_id", defaults.voice_id)),
        speech_speed=max(0.7, min(1.5, float(raw.get("speech_speed", defaults.speech_speed)))),
        cat_sounds_enabled=bool(raw.get("cat_sounds_enabled", defaults.cat_sounds_enabled)),
        continuous_listening=bool(raw.get("continuous_listening", defaults.continuous_listening)),
        mic_device_id=str(raw.get("mic_device_id", defaults.mic_device_id)),
        mic_muted=bool(raw.get("mic_muted", defaults.mic_muted)),
        wake_word=str(raw.get("wake_word", defaults.wake_word)),
        wake_word_enabled=bool(raw.get("wake_word_enabled", defaults.wake_word_enabled)),
        whisper_model=str(raw.get("whisper_model", defaults.whisper_model)),
        whisper_compute_type=str(
            raw.get("whisper_compute_type", defaults.whisper_compute_type)
        ),
        whisper_device=str(raw.get("whisper_device", defaults.whisper_device)).lower(),
        whisper_language=str(raw.get("whisper_language", defaults.whisper_language)).lower(),
        autonomy_level=str(raw.get("autonomy_level", defaults.autonomy_level)).lower(),
        screen_awareness_enabled=bool(
            raw.get("screen_awareness_enabled", defaults.screen_awareness_enabled)
        ),
        screen_interval_seconds=max(
            2, min(120, int(raw.get("screen_interval_seconds", defaults.screen_interval_seconds)))
        ),
        auto_ocr_enabled=bool(raw.get("auto_ocr_enabled", defaults.auto_ocr_enabled)),
        wellbeing_enabled=bool(raw.get("wellbeing_enabled", defaults.wellbeing_enabled)),
        click_through=bool(raw.get("click_through", defaults.click_through)),
        start_with_windows=bool(raw.get("start_with_windows", defaults.start_with_windows)),
        llm_enabled=bool(raw.get("llm_enabled", defaults.llm_enabled)),
        llm_provider=str(raw.get("llm_provider", defaults.llm_provider)).lower(),
        llm_base_url=str(raw.get("llm_base_url", defaults.llm_base_url)),
        llm_model=str(raw.get("llm_model", defaults.llm_model)),
        llm_timeout_seconds=llm_timeout_seconds,
        memory_enabled=bool(raw.get("memory_enabled", defaults.memory_enabled)),
        memory_db_path=str(raw.get("memory_db_path", defaults.memory_db_path)),
        assistant_enabled=bool(raw.get("assistant_enabled", defaults.assistant_enabled)),
        assistant_confirm_actions=bool(
            raw.get("assistant_confirm_actions", defaults.assistant_confirm_actions)
        ),
        sprite_path=str(raw.get("sprite_path", defaults.sprite_path)),
        display_height=display_height,
        always_on_top=bool(raw.get("always_on_top", defaults.always_on_top)),
        initial_position=str(raw.get("initial_position", defaults.initial_position)),
        screen_margin=screen_margin,
        log_level=str(raw.get("log_level", defaults.log_level)).upper(),
    )


def save_config(
    data_root: Path,
    config: MikoConfig,
    config_filename: str = "config.json",
) -> Path:
    """Persist the active MikoConfig to JSON cleanly."""
    data_root.mkdir(parents=True, exist_ok=True)
    target = data_root / config_filename
    target.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")
    return target
