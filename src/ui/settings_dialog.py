"""Unified Settings & Digital Wellbeing Dashboard dialog for Project Miko 2.0."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.voice.stt import list_audio_inputs

if TYPE_CHECKING:
    from src.ui.pet_window import MikoPetWindow


def _fmt_hms(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, _s = divmod(rem, 60)
    return f"{h}h {m}m" if h else f"{m}m"


class MikoSettingsDialog(QDialog):
    """Tabbed settings and wellbeing dashboard."""

    def __init__(self, pet: MikoPetWindow) -> None:
        super().__init__(pet)
        self._pet = pet
        self.setWindowTitle("Project Miko 2.0 — Settings & Wellbeing")
        self.resize(520, 480)

        layout = QVBoxLayout(self)
        tabs = QTabWidget(self)
        layout.addWidget(tabs)

        tabs.addTab(self._build_voice_tab(), "Voice & Mic")
        tabs.addTab(self._build_behavior_tab(), "Autonomy & UI")
        tabs.addTab(self._build_brain_tab(), "Screen & AI")
        tabs.addTab(self._build_wellbeing_tab(), "Wellbeing & Startup")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self._apply_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Wire live mic meter & diagnostics signals
        self._pet._stt.mic_level_changed.connect(self._on_mic_level)
        self._pet._stt.mic_test_finished.connect(self._on_mic_test_done)
        self._pet._stt.vad_state_changed.connect(self._on_vad_changed)
        self._pet._stt.stt_state_changed.connect(self._on_stt_state)
        self._pet._stt.mic_status_changed.connect(self._on_mic_status)
        self._pet._stt.transcription_ready.connect(self._on_diag_transcribed)
        self._pet._stt.stt_error.connect(self._on_diag_error)

    def _build_voice_tab(self) -> QWidget:
        w = QWidget(self)
        form = QFormLayout(w)
        cfg = self._pet._config

        dev_row = QHBoxLayout()
        self._mic_combo = QComboBox(w)
        self._refresh_devices()
        idx = self._mic_combo.findData(cfg.mic_device_id)
        if idx >= 0:
            self._mic_combo.setCurrentIndex(idx)
        refresh_btn = QPushButton("Refresh", w)
        refresh_btn.clicked.connect(self._refresh_devices)
        dev_row.addWidget(self._mic_combo, stretch=1)
        dev_row.addWidget(refresh_btn)
        form.addRow("Microphone:", dev_row)

        test_row = QHBoxLayout()
        self._test_btn = QPushButton("Test Mic", w)
        self._test_btn.clicked.connect(self._run_mic_test)
        self._start_listen_btn = QPushButton("Start Listening", w)
        self._start_listen_btn.clicked.connect(self._pet._stt.start_listening)
        self._stop_listen_btn = QPushButton("Stop Listening", w)
        self._stop_listen_btn.clicked.connect(self._pet._stt.stop_listening)
        self._mic_bar = QProgressBar(w)
        self._mic_bar.setRange(0, 100)
        test_row.addWidget(self._test_btn)
        test_row.addWidget(self._start_listen_btn)
        test_row.addWidget(self._stop_listen_btn)
        form.addRow("Controls:", test_row)
        form.addRow("Input Level:", self._mic_bar)

        self._mic_status_lbl = QLabel("Ready", w)
        self._diag_format_lbl = QLabel(
            f"{self._pet._stt.active_sample_rate} Hz, {self._pet._stt.active_channels} ch", w
        )
        self._diag_vad_lbl = QLabel("Silence", w)
        self._diag_stt_lbl = QLabel("Ready", w)
        self._diag_last_text_lbl = QLabel(self._pet._stt.last_transcription or "(none)", w)
        self._diag_last_err_lbl = QLabel(self._pet._stt.last_error or "(none)", w)
        form.addRow("Mic Status:", self._mic_status_lbl)
        form.addRow("Audio Format:", self._diag_format_lbl)
        form.addRow("Voice Activity:", self._diag_vad_lbl)
        form.addRow("Recognition:", self._diag_stt_lbl)
        form.addRow("Last Transcript:", self._diag_last_text_lbl)
        form.addRow("Last Error:", self._diag_last_err_lbl)

        self._cont_chk = QCheckBox("Continuous Always-On Listening (VAD)", w)
        self._cont_chk.setChecked(cfg.continuous_listening)
        form.addRow("", self._cont_chk)

        self._mute_chk = QCheckBox("Mute Microphone (Privacy Off)", w)
        self._mute_chk.setChecked(self._pet._stt.is_muted)
        form.addRow("", self._mute_chk)

        self._wake_chk = QCheckBox("Require Wake Word in Continuous Mode", w)
        self._wake_chk.setChecked(cfg.wake_word_enabled)
        form.addRow("", self._wake_chk)

        self._wake_edit = QLineEdit(cfg.wake_word, w)
        form.addRow("Wake Word:", self._wake_edit)

        self._lang_combo = QComboBox(w)
        for code, label in (("auto", "Auto (English / Tamil / Tanglish)"), ("en", "English"), ("ta", "Tamil")):
            self._lang_combo.addItem(label, code)
        lidx = self._lang_combo.findData(cfg.whisper_language)
        if lidx >= 0:
            self._lang_combo.setCurrentIndex(lidx)
        form.addRow("Speech Language:", self._lang_combo)

        self._whisper_combo = QComboBox(w)
        for m in ("base.en", "base", "small"):
            self._whisper_combo.addItem(m, m)
        widx = self._whisper_combo.findData(cfg.whisper_model)
        if widx >= 0:
            self._whisper_combo.setCurrentIndex(widx)
        form.addRow("Whisper Model:", self._whisper_combo)

        self._tts_chk = QCheckBox("Enable Voice Output (TTS)", w)
        self._tts_chk.setChecked(self._pet._tts.enabled)
        form.addRow("", self._tts_chk)

        self._cat_chk = QCheckBox("Enable Cat Vocalizations (Meow / Purr)", w)
        self._cat_chk.setChecked(self._pet._tts.cat_sounds_enabled)
        form.addRow("", self._cat_chk)

        self._speed_spin = QDoubleSpinBox(w)
        self._speed_spin.setRange(0.7, 1.5)
        self._speed_spin.setSingleStep(0.05)
        self._speed_spin.setValue(self._pet._tts.speech_speed)
        form.addRow("Speech Speed:", self._speed_spin)
        return w

    def _build_behavior_tab(self) -> QWidget:
        w = QWidget(self)
        form = QFormLayout(w)
        cfg = self._pet._config

        self._autonomy_combo = QComboBox(w)
        for lvl in ("quiet", "normal", "playful", "mischievous", "autonomous"):
            self._autonomy_combo.addItem(lvl.title(), lvl)
        aidx = self._autonomy_combo.findData(cfg.autonomy_level)
        if aidx >= 0:
            self._autonomy_combo.setCurrentIndex(aidx)
        form.addRow("Autonomy Level:", self._autonomy_combo)

        self._wander_chk = QCheckBox("Autonomous Desktop Wandering", w)
        self._wander_chk.setChecked(self._pet._behavior.wander_enabled)
        form.addRow("", self._wander_chk)

        self._top_chk = QCheckBox("Always on Top", w)
        self._top_chk.setChecked(self._pet._always_on_top)
        form.addRow("", self._top_chk)

        self._click_through_chk = QCheckBox("Click-Through Mode (Ignore Mouse)", w)
        self._click_through_chk.setChecked(cfg.click_through)
        form.addRow("", self._click_through_chk)

        self._bubbles_chk = QCheckBox("Show Floating Speech Bubbles", w)
        self._bubbles_chk.setChecked(self._pet._show_bubbles)
        form.addRow("", self._bubbles_chk)

        self._sleep_spin = QSpinBox(w)
        self._sleep_spin.setRange(0, 3600)
        self._sleep_spin.setSuffix(" sec (0=off)")
        self._sleep_spin.setValue(int(self._pet._behavior.sleep_after_seconds))
        form.addRow("Sleep After Inactivity:", self._sleep_spin)
        return w

    def _build_brain_tab(self) -> QWidget:
        w = QWidget(self)
        form = QFormLayout(w)
        cfg = self._pet._config

        self._screen_chk = QCheckBox("Enable Screen Awareness", w)
        self._screen_chk.setChecked(self._pet._screen_observer.enabled)
        form.addRow("", self._screen_chk)

        self._ocr_chk = QCheckBox("Periodic Background OCR (Error Detection)", w)
        self._ocr_chk.setChecked(cfg.auto_ocr_enabled)
        form.addRow("", self._ocr_chk)

        self._screen_int_spin = QSpinBox(w)
        self._screen_int_spin.setRange(2, 120)
        self._screen_int_spin.setSuffix(" sec")
        self._screen_int_spin.setValue(cfg.screen_interval_seconds)
        form.addRow("Screen Check Interval:", self._screen_int_spin)

        self._llm_chk = QCheckBox("Enable Local AI Brain (Ollama)", w)
        self._llm_chk.setChecked(self._pet._brain.enabled)
        form.addRow("", self._llm_chk)

        self._llm_model_edit = QLineEdit(self._pet._brain.model, w)
        form.addRow("Ollama Model:", self._llm_model_edit)

        self._confirm_chk = QCheckBox("Confirm Medium/High-Risk Actions", w)
        self._confirm_chk.setChecked(self._pet._assistant.confirm_actions)
        form.addRow("", self._confirm_chk)
        return w

    def _build_wellbeing_tab(self) -> QWidget:
        w = QWidget(self)
        vbox = QVBoxLayout(w)
        cfg = self._pet._config
        stats = self._pet._wellbeing.get_stats()

        self._wb_chk = QCheckBox("Enable Personal Care & Break Reminders", w)
        self._wb_chk.setChecked(self._pet._wellbeing.enabled)
        vbox.addWidget(self._wb_chk)

        box = QGroupBox("Usage Statistics (Local Only)", w)
        bform = QFormLayout(box)
        bform.addRow("Today Active:", QLabel(_fmt_hms(stats.today_active_sec), box))
        bform.addRow("Continuous Session:", QLabel(_fmt_hms(stats.continuous_sec), box))
        bform.addRow("Breaks Taken Today:", QLabel(str(stats.breaks_today), box))
        bform.addRow("Weekly Active:", QLabel(_fmt_hms(stats.weekly_active_sec), box))
        apps_txt = ", ".join(f"{a} ({_fmt_hms(s)})" for a, s in stats.top_apps) or "None yet"
        bform.addRow("Top Apps Today:", QLabel(apps_txt, box))
        vbox.addWidget(box)

        focus_row = QHBoxLayout()
        btn_f30 = QPushButton("Focus 30m", w)
        btn_f60 = QPushButton("Focus 60m", w)
        btn_fclr = QPushButton("End Focus", w)
        btn_f30.clicked.connect(lambda: self._pet._wellbeing.set_focus_mode(30))
        btn_f60.clicked.connect(lambda: self._pet._wellbeing.set_focus_mode(60))
        btn_fclr.clicked.connect(self._pet._wellbeing.clear_focus_mode)
        focus_row.addWidget(btn_f30)
        focus_row.addWidget(btn_f60)
        focus_row.addWidget(btn_fclr)
        vbox.addLayout(focus_row)

        data_row = QHBoxLayout()
        btn_exp = QPushButton("Export Usage JSON...", w)
        btn_clr = QPushButton("Clear Usage History", w)
        btn_exp.clicked.connect(self._export_wellbeing)
        btn_clr.clicked.connect(self._clear_wellbeing)
        data_row.addWidget(btn_exp)
        data_row.addWidget(btn_clr)
        vbox.addLayout(data_row)

        self._startup_chk = QCheckBox("Start Project Miko automatically with Windows", w)
        self._startup_chk.setChecked(cfg.start_with_windows)
        vbox.addWidget(self._startup_chk)
        vbox.addStretch(1)
        return w

    def _refresh_devices(self) -> None:
        cur = str(self._mic_combo.currentData() or "")
        self._mic_combo.clear()
        self._mic_combo.addItem("System Default", "")
        for dev in list_audio_inputs():
            label = f"{dev.description} (Default)" if dev.is_default else dev.description
            self._mic_combo.addItem(label, dev.device_id)
        idx = self._mic_combo.findData(cur)
        if idx >= 0:
            self._mic_combo.setCurrentIndex(idx)

    def _run_mic_test(self) -> None:
        self._mic_status_lbl.setText("Listening for 1.2 seconds... speak now!")
        self._pet._stt.set_device_id(str(self._mic_combo.currentData() or ""))
        self._pet._stt.test_microphone(1200)

    def _on_mic_level(self, level: float) -> None:
        self._mic_bar.setValue(int(max(0.0, min(1.0, level)) * 100))

    def _on_mic_test_done(self, ok: bool, peak: float, msg: str) -> None:
        self._mic_bar.setValue(int(min(100, peak * 400)))
        self._mic_status_lbl.setText(msg)
        self._diag_format_lbl.setText(
            f"{self._pet._stt.active_sample_rate} Hz, {self._pet._stt.active_channels} ch"
        )

    def _on_vad_changed(self, active: bool) -> None:
        self._diag_vad_lbl.setText("Speech Detected" if active else "Silence")

    def _on_stt_state(self, state: str) -> None:
        self._diag_stt_lbl.setText(state.title())

    def _on_mic_status(self, status: str) -> None:
        self._mic_status_lbl.setText(status.title())
        self._diag_format_lbl.setText(
            f"{self._pet._stt.active_sample_rate} Hz, {self._pet._stt.active_channels} ch"
        )

    def _on_diag_transcribed(self, text: str) -> None:
        if text:
            self._diag_last_text_lbl.setText(text[:80])

    def _on_diag_error(self, err: str) -> None:
        self._diag_last_err_lbl.setText(err[:80])

    def _export_wellbeing(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Usage History", "miko_wellbeing.json", "JSON (*.json)")
        if path:
            self._pet._wellbeing.export_json(Path(path))
            QMessageBox.information(self, "Exported", f"Saved usage stats to {path}")

    def _clear_wellbeing(self) -> None:
        self._pet._wellbeing.clear_history()
        QMessageBox.information(self, "Cleared", "Wellbeing usage history cleared.")

    def _apply_and_accept(self) -> None:
        self._pet.apply_settings_from_dialog(
            mic_device_id=str(self._mic_combo.currentData() or ""),
            continuous_listening=self._cont_chk.isChecked(),
            mic_muted=self._mute_chk.isChecked(),
            wake_word_enabled=self._wake_chk.isChecked(),
            wake_word=self._wake_edit.text().strip() or "miko",
            whisper_language=str(self._lang_combo.currentData() or "auto"),
            whisper_model=str(self._whisper_combo.currentData() or "base.en"),
            voice_enabled=self._tts_chk.isChecked(),
            cat_sounds_enabled=self._cat_chk.isChecked(),
            speech_speed=float(self._speed_spin.value()),
            autonomy_level=str(self._autonomy_combo.currentData() or "normal"),
            wander_enabled=self._wander_chk.isChecked(),
            always_on_top=self._top_chk.isChecked(),
            click_through=self._click_through_chk.isChecked(),
            show_bubbles=self._bubbles_chk.isChecked(),
            sleep_seconds=int(self._sleep_spin.value()),
            screen_enabled=self._screen_chk.isChecked(),
            auto_ocr=self._ocr_chk.isChecked(),
            screen_interval=int(self._screen_int_spin.value()),
            llm_enabled=self._llm_chk.isChecked(),
            llm_model=self._llm_model_edit.text().strip() or "qwen2.5:3b",
            confirm_actions=self._confirm_chk.isChecked(),
            wellbeing_enabled=self._wb_chk.isChecked(),
            start_with_windows=self._startup_chk.isChecked(),
        )
        self.accept()
