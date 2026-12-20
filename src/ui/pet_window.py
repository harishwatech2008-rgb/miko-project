"""Transparent, always-on-top animated desktop window for Miko."""

from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCursor,
    QIcon,
    QMouseEvent,
    QMoveEvent,
    QPaintEvent,
    QPainter,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon, QWidget

from src.animation.animator import AnimationState, MikoAnimator
from src.animation.behavior import BehaviorFrame, DesktopBehaviorController, PetActivity
from src.animation.particles import draw_particles
from src.animation.rig import PuppetRig, RigLoadError, load_rig_config
from src.assistant.commands import AssistantEngine
from src.assistant.reminders import ReminderItem, ReminderManager
from src.brain.brain import BrainReply, MikoBrain
from src.core.config import MikoConfig, save_config
from src.core.process import set_startup_enabled
from src.memory.store import MemoryStore
from src.personality.mood import MoodEngine, MoodReaction
from src.ui.settings_dialog import MikoSettingsDialog
from src.ui.speech_bubble import MikoBubbleWindow
from src.vision.screen_observer import ScreenObserver
from src.voice.stt import STTManager
from src.voice.tts import TTSManager
from src.wellbeing.tracker import WellbeingTracker


class SpriteLoadError(RuntimeError):
    """Raised when the configured character sprite cannot be loaded."""


class MikoPetWindow(QWidget):
    """Frameless transparent desktop window displaying animated Miko."""

    SCALE_PRESETS: tuple[tuple[str, int], ...] = (
        ("Tiny (160 px)", 160),
        ("Small (200 px)", 200),
        ("Normal (240 px)", 240),
        ("Large (300 px)", 300),
        ("XL (380 px)", 380),
    )

    def __init__(
        self,
        config: MikoConfig,
        project_root: Path,
        logger: logging.Logger,
        data_root: Path | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._project_root = project_root
        self._data_root = data_root or project_root
        self._logger = logger
        self._always_on_top = config.always_on_top
        self._show_bubbles = config.show_speech_bubbles
        self._current_height = config.display_height
        self._drag_offset: QPoint | None = None
        self._press_global_pos: QPoint | None = None
        self._dragged = False
        self._closing = False
        self._sleep_paint_tick = 0
        self._tray_icon: QSystemTrayIcon | None = None

        # Petting & rapid-poke detection
        self._last_hover_pos: QPoint | None = None
        self._pet_stroke_distance = 0.0
        self._pet_cooldown_sec = 0.0
        self._recent_tap_times: deque[float] = deque(maxlen=6)

        self._source_pixmap = self._load_sprite(project_root / config.sprite_path)

        # Phase 3-5 subsystems: Rig, Animator, Behavior, Personality, Speech Bubble
        self._rig: PuppetRig | None = None
        self._animator: MikoAnimator | None = None
        self._anim_state: AnimationState | None = None
        self._behavior = DesktopBehaviorController(
            wander_enabled=config.wander_enabled,
            sleep_after_seconds=config.inactivity_sleep_seconds,
            autonomy_level=config.autonomy_level,
        )
        self._click_through = config.click_through
        self._behavior_frame: BehaviorFrame | None = None
        self._memory: MemoryStore | None = None
        reminder_db: Path | None = None
        if config.memory_enabled:
            db_path = Path(config.memory_db_path)
            if not db_path.is_absolute():
                db_path = self._data_root / db_path
            reminder_db = db_path
            self._memory = MemoryStore(db_path)
            restored_mood = self._memory.load_mood_state()
        else:
            restored_mood = None

        self._mood = MoodEngine(state=restored_mood)
        self._wellbeing = WellbeingTracker(
            db_path=reminder_db,
            enabled=config.wellbeing_enabled,
        )
        self._screen_observer = ScreenObserver(
            logger=logger,
            enabled=config.screen_awareness_enabled,
            interval_seconds=config.screen_interval_seconds,
            auto_ocr=config.auto_ocr_enabled,
        )
        self._screen_observer.error_detected.connect(self._on_screen_error)

        self._reminders = ReminderManager(db_path=reminder_db)
        self._reminders.reminder_due.connect(self._on_reminder_due)
        self._assistant = AssistantEngine(
            reminders=self._reminders,
            enabled=config.assistant_enabled,
            confirm_actions=config.assistant_confirm_actions,
            screen_explainer=self._explain_screen,
            focus_handler=self._handle_focus_command,
        )
        self._bubble = MikoBubbleWindow(always_on_top=self._always_on_top)
        self._bubble.message_submitted.connect(self.handle_user_message)
        self._bubble.mic_clicked.connect(self.toggle_listening)

        # Voice Output (Piper / SAPI5 + Queue + Cat Sounds) & Voice Input (VAD + Wake-Word + Faster-Whisper)
        self._tts = TTSManager(
            project_root=project_root,
            logger=logger,
            preferred_voice_id=config.voice_id,
            enabled=config.voice_enabled,
            speech_speed=config.speech_speed,
            cat_sounds_enabled=config.cat_sounds_enabled,
        )
        self._stt = STTManager(
            project_root=project_root,
            logger=logger,
            model_size=config.whisper_model,
            compute_type=config.whisper_compute_type,
            device=config.whisper_device,
            language=config.whisper_language,
            mic_device_id=config.mic_device_id,
            wake_word=config.wake_word,
            wake_word_enabled=config.wake_word_enabled,
            continuous_enabled=config.continuous_listening,
            muted=config.mic_muted,
        )
        self._stt.listening_started.connect(self._on_listening_started)
        self._stt.listening_stopped.connect(self._on_listening_stopped)
        self._stt.transcription_ready.connect(self._on_transcription_ready)
        self._stt.wake_word_detected.connect(self._on_wake_word_detected)
        self._stt.interrupt_requested.connect(self._on_voice_interrupt)
        self._stt.mic_level_changed.connect(self._bubble.set_mic_level)
        self._stt.stt_error.connect(self._on_voice_error)
        self._tts.tts_error.connect(self._on_voice_error)
        self._tts.speaking_started.connect(self._on_speaking_started)
        self._tts.speaking_finished.connect(self._on_speaking_finished)
        if config.continuous_listening and not config.mic_muted:
            self._stt.start_continuous()

        # Phase 7 Local AI Conversational Brain (Ollama + MoodEngine fallback)
        self._brain = MikoBrain(
            mood_engine=self._mood,
            logger=logger,
            enabled=config.llm_enabled,
            base_url=config.llm_base_url,
            model=config.llm_model,
            timeout_seconds=config.llm_timeout_seconds,
            memory_store=self._memory,
        )
        self._brain.thinking_started.connect(self._on_brain_thinking)
        self._brain.reply_ready.connect(self._on_brain_reply)
        self._brain.status_changed.connect(self._refresh_tray_menu)
        if config.llm_enabled:
            self._brain.check_connection_async()

        self._render_mode = config.render_mode

        try:
            rig_cfg = load_rig_config(project_root, config.rig_config_path)
            self._rig = PuppetRig(rig_cfg, project_root)
            self._animator = MikoAnimator(
                self._rig, base_expression=config.default_expression
            )
            self._anim_state = self._animator.step(0.0)
        except RigLoadError as exc:
            self._logger.warning(
                "Puppet rig unavailable (%s); falling back to static sprite mode.", exc
            )
            self._render_mode = "static"

        self._configure_window_flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(config.app_name)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setMouseTracking(True)

        self._apply_window_scale(self._current_height)
        self._position_initial_window()
        self._setup_tray_icon()

        # Frame-rate-independent animation timer
        self._frame_clock = QElapsedTimer()
        self._frame_clock.start()
        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(max(8, round(1000 / config.animation_fps)))
        self._anim_timer.timeout.connect(self._on_animation_tick)
        if self._render_mode == "puppet":
            self._anim_timer.start()

        self._logger.info(
            "MikoPetWindow initialized (mode=%s, height=%dpx, fps=%d, wander=%s, always_on_top=%s)",
            self._render_mode,
            self._current_height,
            config.animation_fps,
            config.wander_enabled,
            self._always_on_top,
        )

    def _load_sprite(self, sprite_path: Path) -> QPixmap:
        """Load the character sprite from disk or raise SpriteLoadError."""
        if not sprite_path.exists():
            raise SpriteLoadError(f"Sprite file not found: {sprite_path}")

        pixmap = QPixmap(str(sprite_path))
        if pixmap.isNull():
            raise SpriteLoadError(f"Failed to decode image file: {sprite_path}")

        return pixmap

    def _configure_window_flags(self) -> None:
        """Apply frameless, tool-window, click-through, and optional always-on-top flags."""
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self._click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def _apply_window_scale(self, target_height: int) -> None:
        """Resize the transparent canvas cleanly while preserving aspect ratio."""
        self._current_height = target_height
        if self._render_mode == "puppet" and self._rig is not None:
            ratio = self._rig.aspect_ratio
        else:
            ratio = self._source_pixmap.width() / max(1, self._source_pixmap.height())

        target_width = max(1, int(round(target_height * ratio)))
        self.setFixedSize(target_width, target_height)
        self.update()

    def _position_initial_window(self) -> None:
        """Place Miko inside the primary screen's available work area."""
        screen = QApplication.primaryScreen()
        if screen is None:
            self.move(100, 100)
            return

        area = screen.availableGeometry()
        margin = self._config.screen_margin

        if self._config.initial_position == "center":
            x = area.center().x() - self.width() // 2
            y = area.center().y() - self.height() // 2
        else:
            x = area.right() - self.width() - margin
            y = area.bottom() - self.height() - margin

        self.move(max(area.left(), x), max(area.top(), y))

    def _pet_anchor_rect(self) -> QRect:
        """Return Miko's global window rect for anchoring floating bubbles."""
        return QRect(self.pos(), self.size())

    def _horizontal_wander_bounds(self) -> tuple[int, int]:
        """Return safe [min_x, max_x] screen bounds for autonomous desktop hopping."""
        center = self.pos() + QPoint(self.width() // 2, self.height() // 2)
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
        if screen is None:
            return (0, 800)

        area = screen.availableGeometry()
        margin = min(self._config.screen_margin, max(0, (area.width() - self.width()) // 4))
        min_x = area.left() + margin
        max_x = max(min_x, area.right() - self.width() - margin)
        return (min_x, max_x)

    def _setup_tray_icon(self) -> None:
        """Create a system tray icon for quick controls and clean exit."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._logger.warning("System tray is not available on this environment.")
            return

        tray_pixmap = self._source_pixmap.scaled(
            64,
            64,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        tray = QSystemTrayIcon(QIcon(tray_pixmap), self)
        tray.setToolTip(f"{self._config.app_name} — Right-click Miko or tray icon for options")
        tray.setContextMenu(self._build_context_menu())
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray_icon = tray

    def _refresh_tray_menu(self) -> None:
        if self._closing:
            return
        if self._tray_icon is not None:
            self._tray_icon.setContextMenu(self._build_context_menu())

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Bring Miko forward when the user clicks the tray icon."""
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.showNormal()
            self.raise_()

    def _build_context_menu(self) -> QMenu:
        """Build the shared context menu for right-clicks and the system tray."""
        menu = QMenu(self)

        talk_action = QAction("Talk to Miko...", menu)
        talk_action.triggered.connect(self.open_chat)
        menu.addAction(talk_action)

        speak_action = QAction(
            "Stop Listening" if self._stt.is_listening else "Speak to Miko (Mic)",
            menu,
        )
        speak_action.triggered.connect(self.toggle_listening)
        menu.addAction(speak_action)

        treat_action = QAction("Give Treat", menu)
        treat_action.triggered.connect(self.give_treat)
        menu.addAction(treat_action)

        mood_info = QAction(
            f"Mood: {self._mood.state.summary_label()}", menu
        )
        mood_info.setEnabled(False)
        menu.addAction(mood_info)
        menu.addSeparator()

        voice_menu = menu.addMenu("Voice")
        tts_toggle = QAction("Voice Output (TTS)", voice_menu, checkable=True)
        tts_toggle.setChecked(self._tts.enabled)
        tts_toggle.triggered.connect(self.set_voice_enabled)
        voice_menu.addAction(tts_toggle)

        cont_toggle = QAction("Continuous Listening (Wake Word)", voice_menu, checkable=True)
        cont_toggle.setChecked(self._stt.is_continuous)
        cont_toggle.triggered.connect(self.set_continuous_listening)
        voice_menu.addAction(cont_toggle)

        mute_toggle = QAction("Mute Microphone (Privacy)", voice_menu, checkable=True)
        mute_toggle.setChecked(self._stt.is_muted)
        mute_toggle.triggered.connect(self._stt.set_muted)
        voice_menu.addAction(mute_toggle)

        settings_action = QAction("Settings & Wellbeing...", menu)
        settings_action.triggered.connect(self.open_settings_dialog)
        menu.addAction(settings_action)

        voices = self._tts.available_voices()
        if voices:
            select_voice_menu = voice_menu.addMenu("Select Voice")
            active_voice = self._tts.active_voice
            for v in voices:
                v_action = QAction(v.label, select_voice_menu, checkable=True)
                v_action.setChecked(
                    active_voice is not None and active_voice.voice_id == v.voice_id
                )
                v_action.triggered.connect(
                    lambda _checked=False, vid=v.voice_id: self.set_voice(vid)
                )
                select_voice_menu.addAction(v_action)

        brain_menu = menu.addMenu("AI Brain")
        llm_toggle = QAction("Local AI (Ollama)", brain_menu, checkable=True)
        llm_toggle.setChecked(self._brain.enabled)
        llm_toggle.triggered.connect(self.set_llm_enabled)
        brain_menu.addAction(llm_toggle)

        brain_status = QAction(f"Status: {self._brain.status_summary()}", brain_menu)
        brain_status.setEnabled(False)
        brain_menu.addAction(brain_status)

        models = self._brain.available_models
        model_menu = brain_menu.addMenu("Select Model")
        if models:
            for model_name in models:
                m_action = QAction(model_name, model_menu, checkable=True)
                m_action.setChecked(self._brain.model == model_name)
                m_action.triggered.connect(
                    lambda _checked=False, mn=model_name: self.set_llm_model(mn)
                )
                model_menu.addAction(m_action)
        else:
            default_action = QAction(f"{self._brain.model} (default)", model_menu, checkable=True)
            default_action.setChecked(True)
            default_action.setEnabled(False)
            model_menu.addAction(default_action)

        refresh_llm = QAction("Check Ollama Connection", brain_menu)
        refresh_llm.triggered.connect(self.check_llm_connection)
        brain_menu.addAction(refresh_llm)

        clear_hist = QAction("Clear Chat History", brain_menu)
        clear_hist.triggered.connect(self.clear_chat_history)
        brain_menu.addAction(clear_hist)

        if self._memory is not None:
            memory_menu = menu.addMenu("Memory")
            fact_cnt = self._memory.fact_count()
            stats = self._memory.get_stats()
            mem_info = QAction(
                f"Remembered Facts: {fact_cnt} | Pets: {stats.pet_count}",
                memory_menu,
            )
            mem_info.setEnabled(False)
            memory_menu.addAction(mem_info)

            view_mem = QAction("View Memories...", memory_menu)
            view_mem.triggered.connect(self.show_memories_dialog)
            memory_menu.addAction(view_mem)

            clear_mem = QAction("Forget Everything...", memory_menu)
            clear_mem.triggered.connect(self.confirm_clear_memories)
            memory_menu.addAction(clear_mem)

        assistant_menu = menu.addMenu("Assistant")
        asst_toggle = QAction("Assistant Commands", assistant_menu, checkable=True)
        asst_toggle.setChecked(self._assistant.enabled)
        asst_toggle.triggered.connect(self.set_assistant_enabled)
        assistant_menu.addAction(asst_toggle)

        confirm_toggle = QAction("Confirm App Launches", assistant_menu, checkable=True)
        confirm_toggle.setChecked(self._assistant.confirm_actions)
        confirm_toggle.triggered.connect(self.set_assistant_confirm_actions)
        assistant_menu.addAction(confirm_toggle)

        pending_cnt = len(self._reminders.list_pending())
        add_rem = QAction("Set Reminder...", assistant_menu)
        add_rem.triggered.connect(self.prompt_new_reminder)
        assistant_menu.addAction(add_rem)

        view_rem = QAction(f"Pending Reminders ({pending_cnt})...", assistant_menu)
        view_rem.triggered.connect(self.show_reminders_dialog)
        assistant_menu.addAction(view_rem)

        assistant_menu.addSeparator()
        open_notepad = QAction("Open Notepad", assistant_menu)
        open_notepad.triggered.connect(lambda _checked=False: self.handle_user_message("open notepad"))
        assistant_menu.addAction(open_notepad)

        open_calc = QAction("Open Calculator", assistant_menu)
        open_calc.triggered.connect(lambda _checked=False: self.handle_user_message("open calculator"))
        assistant_menu.addAction(open_calc)

        if self._rig is not None and self._animator is not None:
            expr_menu = menu.addMenu("Expression")
            auto_action = QAction("Auto (Interactive)", expr_menu, checkable=True)
            auto_action.setChecked(self._animator.locked_expression is None)
            auto_action.triggered.connect(lambda _checked=False: self.set_expression(None))
            expr_menu.addAction(auto_action)
            expr_menu.addSeparator()

            for key in self._rig.expression_keys():
                expr_def = self._rig.get_expression_def(key)
                action = QAction(expr_def.label, expr_menu, checkable=True)
                action.setChecked(self._animator.locked_expression == key)
                action.triggered.connect(
                    lambda _checked=False, k=key: self.set_expression(k)
                )
                expr_menu.addAction(action)

            behavior_menu = menu.addMenu("Behavior")
            wander_action = QAction("Auto Wander", behavior_menu, checkable=True)
            wander_action.setChecked(self._behavior.wander_enabled)
            wander_action.triggered.connect(self.set_wander_enabled)
            behavior_menu.addAction(wander_action)

            hop_action = QAction("Hop Around Now", behavior_menu)
            hop_action.triggered.connect(self.wander_now)
            behavior_menu.addAction(hop_action)

            if self._behavior.activity == PetActivity.SLEEPING:
                sleep_action = QAction("Wake Up", behavior_menu)
                sleep_action.triggered.connect(self.wake_up)
            else:
                sleep_action = QAction("Sleep Now", behavior_menu)
                sleep_action.triggered.connect(self.sleep_now)
            behavior_menu.addAction(sleep_action)

            mode_menu = menu.addMenu("Render Mode")
            puppet_action = QAction("Animated Puppet", mode_menu, checkable=True)
            puppet_action.setChecked(self._render_mode == "puppet")
            puppet_action.triggered.connect(
                lambda _checked=False: self.set_render_mode("puppet")
            )
            mode_menu.addAction(puppet_action)

            static_action = QAction("Static Master Reference", mode_menu, checkable=True)
            static_action.setChecked(self._render_mode == "static")
            static_action.triggered.connect(
                lambda _checked=False: self.set_render_mode("static")
            )
            mode_menu.addAction(static_action)
            menu.addSeparator()

        bubbles_action = QAction("Show Speech Bubbles", menu, checkable=True)
        bubbles_action.setChecked(self._show_bubbles)
        bubbles_action.triggered.connect(self.set_speech_bubbles_enabled)
        menu.addAction(bubbles_action)

        top_action = QAction("Always on Top", menu, checkable=True)
        top_action.setChecked(self._always_on_top)
        top_action.triggered.connect(self.set_always_on_top)
        menu.addAction(top_action)

        size_menu = menu.addMenu("Size")
        for label, height in self.SCALE_PRESETS:
            size_action = QAction(label, size_menu, checkable=True)
            size_action.setChecked(self._current_height == height)
            size_action.triggered.connect(
                lambda _checked=False, h=height: self._change_size(h)
            )
            size_menu.addAction(size_action)

        reset_action = QAction("Reset Position", menu)
        reset_action.triggered.connect(self._position_initial_window)
        menu.addAction(reset_action)

        save_action = QAction("Save Settings", menu)
        save_action.triggered.connect(self.save_current_settings)
        menu.addAction(save_action)

        menu.addSeparator()

        quit_action = QAction("Quit Miko", menu)
        quit_action.triggered.connect(self.quit_cleanly)
        menu.addAction(quit_action)

        return menu

    def _apply_mood_reaction(
        self, reaction: MoodReaction, show_bubble: bool = True
    ) -> None:
        """Apply a MoodReaction to Miko's animator, particles, behavior, and bubble."""
        if self._animator is not None:
            excitement = 0.95 if reaction.action_hint == "pet_fx" else 0.72
            self._animator.trigger_reaction(
                reaction.expression,
                duration_sec=reaction.duration_sec,
                excitement=excitement,
                bounce=True,
            )
            self._anim_state = self._animator.step(0.0, self._behavior_frame)
            self.update()

        if reaction.action_hint == "pet_fx":
            self._behavior.emit_particles("heart", count=3)
        elif reaction.action_hint == "tap_fx":
            self._behavior.emit_particles("spark", count=2)
        elif reaction.action_hint == "hop":
            self.wander_now()
        elif reaction.action_hint == "sleep":
            self.sleep_now()

        if show_bubble and (self._show_bubbles or self._bubble._chat_open):
            self._bubble.show_speech(
                reaction.line,
                reaction.mood_label,
                self._pet_anchor_rect(),
            )
        if self._tts.enabled:
            self._tts.speak(reaction.line)
        self._refresh_tray_menu()

    def open_chat(self) -> None:
        """Open Miko's interactive quick-chat bubble above her head."""
        if self._behavior.activity == PetActivity.SLEEPING:
            self.wake_up()
        greeting = "Nya~ wanna chat or ask how I'm feeling?"
        if self._memory is not None:
            name_fact = self._memory.get_fact("user_name")
            if name_fact is not None:
                greeting = f"Nya~ welcome back! {name_fact.fact_text} Wanna chat?"
        self._bubble.open_chat(
            self._pet_anchor_rect(),
            self._mood.state.summary_label(),
            initial_text=greeting,
        )

    def give_treat(self) -> None:
        """Give Miko a virtual tuna snack for an excited mood boost."""
        self._behavior.on_user_interaction("menu")
        reaction = self._mood.record_event("treat")
        if self._memory is not None:
            self._memory.record_interaction("treat")
            self._memory.save_mood_state(self._mood.state)
        self._apply_mood_reaction(reaction)
        self._logger.info("Gave treat to Miko (mood=%s)", reaction.mood_label)

    def handle_user_message(self, text: str) -> None:
        """Route user message through AssistantEngine first, then MikoBrain."""
        self._behavior.on_user_interaction("menu")
        lower_cmd = text.lower().strip()
        if lower_cmd in ("come here", "miko come here", "walk here"):
            cursor_pt = QCursor.pos()
            self._behavior.jump_to(cursor_pt.x() - self.width() // 2, self.y())
            self._apply_mood_reaction(
                MoodReaction(expression="joyful", line="On my way!", mood_label="Playful", duration_sec=2.0),
                show_bubble=self._show_bubbles,
            )
            return
        if lower_cmd in ("go sleep", "go to sleep", "sleep now"):
            self.sleep_now()
            return
        if lower_cmd in ("wake up", "miko wake up"):
            self.wake_up()
            return

        asst = self._assistant.try_handle(text)
        if asst.handled:
            if asst.pending_confirmation is not None:
                answer = QMessageBox.question(
                    self,
                    "Project Miko — Confirm Action",
                    asst.pending_confirmation.prompt_text,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    reaction = asst.pending_confirmation.execute()
                    self._apply_mood_reaction(reaction, show_bubble=True)
                    self._logger.info("Assistant confirmed action executed for: %r", text)
                else:
                    self._apply_mood_reaction(
                        MoodReaction(
                            expression="neutral",
                            line="Okay, I won't open that!",
                            mood_label=self._mood.state.summary_label(),
                            duration_sec=2.2,
                        ),
                        show_bubble=True,
                    )
                return
            if asst.reaction is not None:
                self._apply_mood_reaction(asst.reaction, show_bubble=True)
                self._logger.info("Assistant handled command: %r", text)
                return

        screen_summary: str | None = None
        if self._screen_observer.enabled and not self._screen_observer.paused:
            screen_summary = self._screen_observer.last_context.summary()
        wb_stats = self._wellbeing.get_stats()
        wb_summary = f"Active today: {int(wb_stats.today_active_sec // 60)}m, Continuous: {int(wb_stats.continuous_sec // 60)}m"
        self._brain.ask(text, screen_summary=screen_summary, wellbeing_summary=wb_summary)

    def _on_reminder_due(self, item: ReminderItem) -> None:
        """Notify the user via Miko's speech bubble, voice, and tray when a reminder fires."""
        if self._behavior.activity == PetActivity.SLEEPING:
            self._behavior.wake_up()
        reaction = MoodReaction(
            expression="excited",
            line=f"Reminder! {item.message}",
            mood_label="Reminder",
            duration_sec=4.8,
            action_hint="pet_fx",
        )
        self._apply_mood_reaction(reaction, show_bubble=True)
        if self._tray_icon is not None:
            self._tray_icon.showMessage("Miko Reminder", item.message, QSystemTrayIcon.MessageIcon.Information, 4500)
        self._logger.info("Reminder triggered: %s", item.message)

    def set_assistant_enabled(self, enabled: bool) -> None:
        """Enable or disable local desktop assistant command handling."""
        self._assistant.enabled = enabled
        self._refresh_tray_menu()
        self._logger.info("Assistant commands set to %s", enabled)

    def set_assistant_confirm_actions(self, enabled: bool) -> None:
        """Toggle confirmation dialog before launching apps or browser searches."""
        self._assistant.confirm_actions = enabled
        self._refresh_tray_menu()
        self._logger.info("Assistant confirm_actions set to %s", enabled)

    def prompt_new_reminder(self) -> None:
        """Prompt the user for a quick natural-language reminder."""
        text, ok = QInputDialog.getText(
            self,
            "New Miko Reminder",
            "What should Miko remind you about? (e.g. 'in 10 minutes to drink water')",
        )
        if ok and text.strip():
            cmd = text.strip()
            if not cmd.lower().startswith(("remind", "set timer", "timer")):
                cmd = f"remind me {cmd}"
            self.handle_user_message(cmd)

    def show_reminders_dialog(self) -> None:
        """Show pending scheduled reminders."""
        pending = self._reminders.list_pending()
        if not pending:
            QMessageBox.information(self, "Miko Reminders", "No pending reminders right now!")
            return
        lines = []
        now = time.time()
        for item in pending:
            mins_left = max(1, int(round((item.due_at - now) / 60.0)))
            lines.append(f"• {item.message} (~{mins_left} min left)")
        QMessageBox.information(self, "Miko Reminders", "\n".join(lines))

    def _on_brain_thinking(self) -> None:
        """Show a thinking indicator while waiting on local Ollama inference."""
        if self._show_bubbles or self._bubble._chat_open:
            self._bubble.show_speech(
                "Hmm... thinking with my kitty brain...",
                self._mood.state.summary_label(),
                self._pet_anchor_rect(),
                auto_hide_ms=0,
            )
        if self._animator is not None and self._behavior.activity != PetActivity.SLEEPING:
            self._animator.trigger_reaction("curious", duration_sec=6.0, excitement=0.35, bounce=False)
            self._anim_state = self._animator.step(0.0, self._behavior_frame)
            self.update()

    def _on_brain_reply(self, reply: BrainReply) -> None:
        """Apply a completed BrainReply to Miko's animation, bubble, and voice."""
        self._apply_mood_reaction(reply.reaction, show_bubble=True)
        mode_tag = f"ollama:{reply.model_name}" if reply.used_llm else "local-fallback"
        self._logger.info(
            "User chat processed (%s, mood=%s, expr=%s)",
            mode_tag,
            reply.reaction.mood_label,
            reply.reaction.expression,
        )

    def set_llm_enabled(self, enabled: bool) -> None:
        """Enable or disable local Ollama LLM responses."""
        self._brain.set_enabled(enabled)
        if enabled:
            self._brain.check_connection_async()
        self._refresh_tray_menu()
        self._logger.info("Local AI Brain set to %s", enabled)

    def set_llm_model(self, model_name: str) -> None:
        """Select a local Ollama model."""
        self._brain.set_model(model_name)
        self._refresh_tray_menu()
        self._logger.info("Local AI model set to %s", model_name)

    def check_llm_connection(self) -> None:
        """Re-probe local Ollama availability."""
        self._brain.check_connection_async()

    def clear_chat_history(self) -> None:
        """Clear in-session AI conversation context."""
        self._brain.clear_history()
        self._refresh_tray_menu()
        self._logger.info("Cleared Miko's in-session chat history.")

    def show_memories_dialog(self) -> None:
        """Display Miko's remembered user facts and interaction stats."""
        if self._memory is None:
            return
        facts = self._memory.list_facts(limit=25)
        stats = self._memory.get_stats()
        if facts:
            fact_lines = "\n".join(f"• {f.fact_text}" for f in facts)
        else:
            fact_lines = "(No personal facts remembered yet — tell Miko your name or favorites in chat!)"
        summary = (
            f"Pets: {stats.pet_count} | Treats: {stats.treat_count} | "
            f"Chats: {stats.chat_count} | Taps: {stats.tap_count}\n\n"
            f"Remembered Facts:\n{fact_lines}"
        )
        QMessageBox.information(self, "Miko's Memory Notebook", summary)

    def confirm_clear_memories(self) -> None:
        """Prompt user before clearing all SQLite facts and conversation history."""
        if self._memory is None:
            return
        reply = QMessageBox.question(
            self,
            "Forget Everything?",
            "Clear all of Miko's remembered facts and saved chat history?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._memory.clear_all_memories()
            self._brain.clear_history()
            self._refresh_tray_menu()
            self._logger.info("Cleared all persistent Miko memories.")

    def set_speech_bubbles_enabled(self, enabled: bool) -> None:
        """Enable or disable automatic reaction speech bubbles."""
        self._show_bubbles = enabled
        if not enabled:
            self._bubble.dismiss()
        self._refresh_tray_menu()

    def set_voice_enabled(self, enabled: bool) -> None:
        """Enable or disable offline TTS voice output."""
        self._tts.set_enabled(enabled)
        self._refresh_tray_menu()
        self._logger.info("Voice output set to %s", enabled)

    def set_voice(self, voice_id: str) -> None:
        """Switch Miko's active TTS voice and preview it briefly."""
        if self._tts.set_voice(voice_id):
            self._refresh_tray_menu()
            self._tts.speak("Nya! How does my voice sound now?")

    def toggle_listening(self) -> None:
        """Start or stop push-to-talk voice input."""
        if self._stt.is_listening:
            self._stt.stop_listening()
        else:
            if self._behavior.activity == PetActivity.SLEEPING:
                self.wake_up()
            self._tts.stop()
            self._stt.start_listening()

    def _on_listening_started(self) -> None:
        self._bubble.set_listening(True)
        self._bubble.open_chat(
            self._pet_anchor_rect(),
            self._mood.state.summary_label(),
            initial_text="Listening... speak now, then click Stop!",
        )
        if self._animator is not None:
            self._animator.trigger_reaction("curious", duration_sec=8.0, excitement=0.3, bounce=False)
            self._anim_state = self._animator.step(0.0, self._behavior_frame)
            self.update()
        self._refresh_tray_menu()

    def _on_listening_stopped(self) -> None:
        self._bubble.set_listening(False)
        self._bubble.show_speech(
            "Hmm, let me think about what you said...",
            self._mood.state.summary_label(),
            self._pet_anchor_rect(),
            auto_hide_ms=0,
        )
        self._refresh_tray_menu()

    def _on_transcription_ready(self, text: str) -> None:
        if text:
            self.handle_user_message(text)
        else:
            self._bubble.show_speech(
                "Mrrp? I didn't catch that—try speaking a bit closer!",
                self._mood.state.summary_label(),
                self._pet_anchor_rect(),
            )

    def _on_voice_error(self, error_msg: str) -> None:
        self._bubble.set_listening(False)
        self._bubble.show_speech(
            f"Voice hiccup: {error_msg}",
            self._mood.state.summary_label(),
            self._pet_anchor_rect(),
        )
        self._refresh_tray_menu()

    def _on_speaking_started(self) -> None:
        self._stt.set_tts_speaking(True)
        if self._animator is not None:
            self._animator.set_speaking(True)
            if self._behavior.activity != PetActivity.SLEEPING:
                self._animator.trigger_reaction("happy_wink", duration_sec=1.6, excitement=0.65, bounce=False)
                self._anim_state = self._animator.step(0.0, self._behavior_frame)
                self.update()

    def _on_speaking_finished(self) -> None:
        self._stt.set_tts_speaking(False)
        if self._animator is not None:
            self._animator.set_speaking(False)

    def _on_wake_word_detected(self) -> None:
        if self._behavior.activity == PetActivity.SLEEPING:
            self.wake_up()
        self._tts.play_cat_sound("curious")
        if self._animator is not None:
            self._animator.trigger_reaction("curious", duration_sec=2.0, excitement=0.6)

    def _on_voice_interrupt(self) -> None:
        self._tts.stop()
        self._bubble.dismiss()
        if self._animator is not None:
            self._animator.trigger_reaction("surprised", duration_sec=1.4, excitement=0.4)
        self._logger.info("Interrupted current operation via voice command.")

    def _on_screen_error(self, err_line: str) -> None:
        if self._wellbeing.is_focus_active() or self._behavior.suppress_interruptions:
            return
        if self._show_bubbles:
            self._bubble.show_speech(
                f"Ooh, I spotted an error on your screen! Want me to read it?\n({err_line[:90]})",
                "Observant",
                self._pet_anchor_rect(),
                auto_hide_ms=5500,
            )

    def _explain_screen(self, focus_error: bool) -> str:
        ctx = self._screen_observer.observe_blocking(keep_screenshot=False)
        if focus_error:
            if ctx.detected_errors:
                return f"I see this error in {ctx.window.process_name or 'your window'}: {ctx.detected_errors[0]}"
            if ctx.ocr_text:
                return f"I didn't spot a clear stack trace, but here's what I see in {ctx.window.title}: {ctx.ocr_text[:180]}"
            return f"You're in {ctx.window.title}, and I don't see an error message right now."
        return ctx.summary()

    def _handle_focus_command(self, minutes: float | None, mute_today: bool) -> str:
        if mute_today:
            self._wellbeing.mute_today()
            return "Okay! No more break reminders for today. I'll stay quiet!"
        mins = max(1.0, float(minutes or 60.0))
        self._wellbeing.set_focus_mode(mins)
        return f"Got it! Focus mode on for {int(round(mins))} minutes — I won't disturb you!"

    def set_continuous_listening(self, enabled: bool) -> None:
        self._config.continuous_listening = enabled
        self._stt.set_continuous_enabled(enabled)
        self._refresh_tray_menu()

    def open_settings_dialog(self) -> None:
        dlg = MikoSettingsDialog(self)
        dlg.exec()

    def apply_settings_from_dialog(self, **kwargs) -> None:
        self._config.mic_device_id = kwargs["mic_device_id"]
        self._config.continuous_listening = kwargs["continuous_listening"]
        self._config.mic_muted = kwargs["mic_muted"]
        self._config.wake_word_enabled = kwargs["wake_word_enabled"]
        self._config.wake_word = kwargs["wake_word"]
        self._config.whisper_language = kwargs["whisper_language"]
        self._config.whisper_model = kwargs["whisper_model"]
        self._config.voice_enabled = kwargs["voice_enabled"]
        self._config.cat_sounds_enabled = kwargs["cat_sounds_enabled"]
        self._config.speech_speed = kwargs["speech_speed"]
        self._config.autonomy_level = kwargs["autonomy_level"]
        self._config.wander_enabled = kwargs["wander_enabled"]
        self._config.always_on_top = kwargs["always_on_top"]
        self._config.click_through = kwargs["click_through"]
        self._config.show_speech_bubbles = kwargs["show_speech_bubbles"]
        self._config.inactivity_sleep_seconds = kwargs["sleep_seconds"]
        self._config.screen_awareness_enabled = kwargs["screen_enabled"]
        self._config.auto_ocr_enabled = kwargs["auto_ocr"]
        self._config.screen_interval_seconds = kwargs["screen_interval"]
        self._config.llm_enabled = kwargs["llm_enabled"]
        self._config.llm_model = kwargs["llm_model"]
        self._config.assistant_confirm_actions = kwargs["confirm_actions"]
        self._config.wellbeing_enabled = kwargs["wellbeing_enabled"]
        self._config.start_with_windows = kwargs["start_with_windows"]

        self._stt.set_device_id(self._config.mic_device_id)
        self._stt.set_wake_word(self._config.wake_word_enabled, self._config.wake_word)
        self._stt.set_language_and_model(self._config.whisper_language, self._config.whisper_model)
        self._stt.set_muted(self._config.mic_muted)
        self._stt.set_continuous_enabled(self._config.continuous_listening)

        self._tts.set_enabled(self._config.voice_enabled)
        self._tts.set_cat_sounds_enabled(self._config.cat_sounds_enabled)
        self._tts.set_speech_speed(self._config.speech_speed)

        self._behavior.set_autonomy_level(self._config.autonomy_level)
        self._behavior.set_wander_enabled(self._config.wander_enabled)
        self._behavior.sleep_after_seconds = float(self._config.inactivity_sleep_seconds)

        self._click_through = self._config.click_through
        self.set_always_on_top(self._config.always_on_top)
        self.set_speech_bubbles_enabled(self._config.show_speech_bubbles)

        self._screen_observer.set_enabled(self._config.screen_awareness_enabled)
        self._screen_observer.set_interval_seconds(self._config.screen_interval_seconds)
        self._screen_observer._auto_ocr = self._config.auto_ocr_enabled

        self._brain.set_enabled(self._config.llm_enabled)
        self._brain.set_model(self._config.llm_model)
        self._assistant.confirm_actions = self._config.assistant_confirm_actions
        self._wellbeing.enabled = self._config.wellbeing_enabled
        set_startup_enabled(self._config.start_with_windows, self._project_root)

        self.save_current_settings()
        self._refresh_tray_menu()

    def set_expression(self, expression_key: str | None) -> None:
        """Lock an expression or pass None to return to Auto/Interactive mode."""
        if self._animator is None:
            return
        self._behavior.on_user_interaction("menu")
        self._animator.set_locked_expression(expression_key)
        self._anim_state = self._animator.step(0.0, self._behavior_frame)
        self.update()
        self._refresh_tray_menu()
        self._logger.info("Expression set to %s", expression_key or "auto")

    def set_wander_enabled(self, enabled: bool) -> None:
        """Enable or disable autonomous wandering across the desktop."""
        self._behavior.set_wander_enabled(enabled)
        self._refresh_tray_menu()
        self._logger.info("Auto wander set to %s", enabled)

    def wander_now(self) -> None:
        """Start a playful hopping burst across the current screen."""
        if self._render_mode != "puppet":
            return
        min_x, max_x = self._horizontal_wander_bounds()
        self._behavior.start_wander_now(self.x(), min_x, max_x)
        self._refresh_tray_menu()

    def sleep_now(self) -> None:
        """Put Miko to sleep right away."""
        self._behavior.force_sleep()
        if self._animator is not None:
            self._animator.clear_reaction()
        self._refresh_tray_menu()
        self._logger.info("Miko entered sleep state.")

    def wake_up(self) -> None:
        """Wake Miko up with a startled cute reaction."""
        if self._behavior.activity == PetActivity.SLEEPING:
            self._behavior.wake_up()
            reaction = self._mood.record_event("wake")
            self._apply_mood_reaction(reaction)
            self._logger.info("Miko woke up.")

    def set_render_mode(self, mode: str) -> None:
        """Switch between 'puppet' animated mode and 'static' master reference."""
        mode = mode.lower()
        if mode == "puppet" and self._rig is None:
            self._logger.warning("Cannot switch to puppet mode: rig not loaded.")
            return
        if mode not in ("puppet", "static"):
            return

        self._render_mode = mode
        if mode == "puppet":
            self._frame_clock.restart()
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

        self._change_size(self._current_height)
        self._refresh_tray_menu()
        self._logger.info("Render mode switched to %s", mode)

    def set_always_on_top(self, enabled: bool) -> None:
        """Toggle the always-on-top window flag while keeping Miko visible."""
        self._always_on_top = enabled
        pos = self.pos()
        self._configure_window_flags()
        self.move(pos)
        self.show()
        self.raise_()
        self._bubble.set_always_on_top(enabled)
        self._refresh_tray_menu()
        self._logger.info("Always-on-top set to %s", enabled)

    def _change_size(self, target_height: int) -> None:
        """Resize Miko cleanly while keeping her anchored near her bottom-center."""
        old_bottom_center = QPoint(
            self.x() + self.width() // 2,
            self.y() + self.height(),
        )
        self._apply_window_scale(target_height)
        new_pos = QPoint(
            old_bottom_center.x() - self.width() // 2,
            old_bottom_center.y() - self.height(),
        )
        self.move(self._clamp_to_screen(new_pos))
        self._bubble.update_anchor(self._pet_anchor_rect())
        self._refresh_tray_menu()
        self._logger.info("Display height changed to %dpx", target_height)

    def _clamp_to_screen(self, pos: QPoint) -> QPoint:
        """Keep Miko within the virtual desktop geometry so she cannot be lost off-screen."""
        screen = QApplication.screenAt(pos + QPoint(self.width() // 2, self.height() // 2))
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return pos

        bounds = screen.availableGeometry()
        min_x = bounds.left() - self.width() // 3
        max_x = bounds.right() - (self.width() * 2) // 3
        min_y = bounds.top()
        max_y = bounds.bottom() - self.height() // 2

        clamped_x = max(min_x, min(pos.x(), max_x))
        clamped_y = max(min_y, min(pos.y(), max_y))
        return QPoint(clamped_x, clamped_y)

    def save_current_settings(self) -> Path:
        """Persist current runtime toggles and scale to config.json in data_root."""
        self._config.render_mode = self._render_mode
        self._config.display_height = self._current_height
        self._config.always_on_top = self._always_on_top
        self._config.wander_enabled = self._behavior.wander_enabled
        self._config.show_speech_bubbles = self._show_bubbles
        self._config.voice_enabled = self._tts.enabled
        if self._tts.active_voice is not None:
            self._config.voice_id = self._tts.active_voice.voice_id
        self._config.llm_enabled = self._brain.enabled
        self._config.llm_model = self._brain.model
        self._config.assistant_enabled = self._assistant.enabled
        self._config.assistant_confirm_actions = self._assistant.confirm_actions
        out_path = save_config(self._data_root, self._config)
        self._logger.info("Saved settings to %s", out_path)
        return out_path

    def _on_animation_tick(self) -> None:
        """Advance desktop behavior, mood drift, procedural animation, and repaint."""
        if self._animator is None or self._render_mode != "puppet":
            return
        elapsed_ms = self._frame_clock.restart()
        dt = elapsed_ms / 1000.0
        if self._pet_cooldown_sec > 0.0:
            self._pet_cooldown_sec = max(0.0, self._pet_cooldown_sec - dt)
        self._pet_stroke_distance = max(0.0, self._pet_stroke_distance - dt * 65.0)

        min_x, max_x = self._horizontal_wander_bounds()
        win_info = self._screen_observer.last_context.window
        suppress = (
            win_info.is_fullscreen
            or win_info.category in ("meeting", "gaming")
            or self._wellbeing.is_focus_active()
        )
        self._behavior.suppress_interruptions = suppress

        wb_reminder = self._wellbeing.step(
            dt,
            active_app=win_info.process_name or win_info.title,
            suppress_interruptions=suppress,
        )
        if wb_reminder is not None:
            if self._behavior.activity == PetActivity.SLEEPING:
                self._behavior.wake_up()
            reaction = MoodReaction(
                expression=wb_reminder.expression,
                line=wb_reminder.message,
                mood_label="Caring",
                duration_sec=5.0,
                action_hint="pet_fx",
            )
            self._apply_mood_reaction(reaction, show_bubble=True)
            if wb_reminder.cat_sound:
                self._tts.play_cat_sound(wb_reminder.cat_sound)

        cursor_pt = QCursor.pos()
        behavior = self._behavior.step(
            dt,
            cur_x=self.x(),
            min_x=min_x,
            max_x=max_x,
            is_dragging=(self._drag_offset is not None),
            cur_y=self.y(),
            cursor_pos=(cursor_pt.x(), cursor_pt.y()),
        )
        self._mood.tick(
            dt,
            is_sleeping=(behavior.activity == PetActivity.SLEEPING),
            is_wandering=(behavior.activity in (PetActivity.WANDERING, PetActivity.RUNNING, PetActivity.JUMPING)),
        )
        self._animator.set_idle_base_expression(self._mood.preferred_idle_expression())

        if (behavior.move_dx != 0.0 or behavior.move_dy != 0.0) and self._drag_offset is None:
            next_x = max(min_x, min(max_x, self.x() + int(round(behavior.move_dx))))
            next_y = self.y() + int(round(behavior.move_dy))
            clamped = self._clamp_to_screen(QPoint(next_x, next_y))
            if clamped.x() != self.x() or clamped.y() != self.y():
                self.move(clamped)

        self._behavior_frame = behavior
        self._anim_state = self._animator.step(dt, behavior=behavior)
        if not self.isVisible():
            return
        if behavior.activity == PetActivity.SLEEPING:
            self._sleep_paint_tick = (self._sleep_paint_tick + 1) % 3
            if self._sleep_paint_tick != 0:
                return
        else:
            self._sleep_paint_tick = 0
        self.update()

    def moveEvent(self, event: QMoveEvent) -> None:  # noqa: N802
        super().moveEvent(event)
        self._bubble.update_anchor(self._pet_anchor_rect())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._bubble.update_anchor(self._pet_anchor_rect())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        """Render the layered animated puppet, particles, or static reference sprite."""
        del event
        painter = QPainter(self)
        try:
            if (
                self._render_mode == "puppet"
                and self._rig is not None
                and self._anim_state is not None
            ):
                if self._anim_state.walk_frame_idx is not None and self._rig.has_walk_cycle:
                    self._rig.render_walk_frame(
                        painter,
                        self.width(),
                        self.height(),
                        self._anim_state.walk_frame_idx,
                        flip_x=(self._anim_state.facing_dir < 0),
                        squash=self._anim_state.walk_squash,
                        lean_deg=self._anim_state.walk_lean,
                        bob_y=self._anim_state.walk_bob_y,
                    )
                else:
                    self._rig.render(
                        painter,
                        self.width(),
                        self.height(),
                        self._anim_state.expression_key,
                        self._anim_state.offsets,
                        flip_x=(self._anim_state.facing_dir < 0),
                    )
                if self._behavior_frame is not None and self._behavior_frame.particles:
                    draw_particles(
                        painter,
                        self._behavior_frame.particles,
                        self.width(),
                        self.height(),
                    )
            else:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.drawPixmap(self.rect(), self._source_pixmap)
        finally:
            painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Start dragging on left-click, or open context menu on right-click."""
        if event.button() == Qt.MouseButton.LeftButton:
            was_sleeping = self._behavior.activity == PetActivity.SLEEPING
            self._behavior.on_user_interaction("drag_start")
            if was_sleeping:
                reaction = self._mood.record_event("wake")
                self._apply_mood_reaction(reaction)
            global_pt = event.globalPosition().toPoint()
            self._press_global_pos = global_pt
            self._drag_offset = global_pt - self.frameGeometry().topLeft()
            self._dragged = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton:
            menu = self._build_context_menu()
            menu.exec(QCursor.pos())
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Drag Miko when held, or gently follow cursor and detect petting strokes."""
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            global_pt = event.globalPosition().toPoint()
            if (
                self._press_global_pos is not None
                and (global_pt - self._press_global_pos).manhattanLength() > 5
            ):
                self._dragged = True
            target = global_pt - self._drag_offset
            self.move(self._clamp_to_screen(target))
            event.accept()
            return

        if self._animator is not None and self._render_mode == "puppet":
            pos = event.position().toPoint()
            nx = (pos.x() - self.width() * 0.5) / max(1.0, self.width() * 0.5)
            ny = (pos.y() - self.height() * 0.45) / max(1.0, self.height() * 0.5)
            self._animator.set_cursor_look(nx, ny)

            # Petting stroke detection over head region
            if pos.y() <= self.height() * 0.6 and self._last_hover_pos is not None:
                delta = (pos - self._last_hover_pos).manhattanLength()
                if delta < 40:
                    self._pet_stroke_distance += delta
                    if self._pet_stroke_distance >= 110.0 and self._pet_cooldown_sec <= 0.0:
                        self._behavior.on_user_interaction("pet")
                        reaction = self._mood.record_event("pet")
                        if self._memory is not None:
                            self._memory.record_interaction("pet")
                            self._memory.save_mood_state(self._mood.state)
                        self._apply_mood_reaction(reaction)
                        self._pet_stroke_distance = 0.0
                        self._pet_cooldown_sec = 2.6
            self._last_hover_pos = pos

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Trigger playful tap (or naughty rapid-poke) reaction if released without dragging."""
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            was_dragged = self._dragged
            self._drag_offset = None
            self._press_global_pos = None
            self._dragged = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not was_dragged and self._animator is not None:
                now = time.monotonic()
                self._recent_tap_times.append(now)
                while self._recent_tap_times and now - self._recent_tap_times[0] > 2.5:
                    self._recent_tap_times.popleft()

                self._behavior.on_user_interaction("tap")
                event_kind = "rapid_poke" if len(self._recent_tap_times) >= 4 else "tap"
                reaction = self._mood.record_event(event_kind)
                if self._memory is not None:
                    self._memory.record_interaction(event_kind)
                    self._memory.save_mood_state(self._mood.state)
                self._apply_mood_reaction(reaction)
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Trigger affectionate pet reaction on double-click."""
        if event.button() == Qt.MouseButton.LeftButton and self._animator is not None:
            self._behavior.on_user_interaction("pet")
            reaction = self._mood.record_event("pet")
            if self._memory is not None:
                self._memory.record_interaction("pet")
                self._memory.save_mood_state(self._mood.state)
            self._apply_mood_reaction(reaction)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        """Relax cursor look when pointer leaves Miko's window."""
        self._last_hover_pos = None
        self._pet_stroke_distance = 0.0
        if self._animator is not None:
            self._animator.clear_cursor_look()
        super().leaveEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        """Ensure timers, AI/audio workers, reminders, memory DB, and bubble shut down."""
        self._closing = True
        self._anim_timer.stop()
        self._screen_observer.shutdown()
        self._wellbeing.close()
        self._reminders.shutdown()
        self._brain.shutdown()
        self._stt.shutdown()
        self._tts.shutdown()
        if self._memory is not None:
            self._memory.save_mood_state(self._mood.state)
            self._memory.close()
            self._memory = None
        self._bubble.dismiss()
        self._bubble.close()
        super().closeEvent(event)

    def quit_cleanly(self) -> None:
        """Stop timers, audio workers, bubble, tray icon, and exit Qt cleanly."""
        self._logger.info("Shutting down Project Miko cleanly.")
        if self._tray_icon is not None:
            self._tray_icon.hide()
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()
