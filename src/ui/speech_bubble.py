"""Frameless floating anime speech & quick-chat bubble anchored to Miko."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class MikoBubbleWindow(QWidget):
    """Lightweight rounded speech bubble & quick-chat bar floating near Miko."""

    message_submitted = Signal(str)
    mic_clicked = Signal()

    _TAIL_HEIGHT = 10
    _BUBBLE_WIDTH = 292

    def __init__(self, always_on_top: bool = True) -> None:
        super().__init__()
        self._always_on_top = always_on_top
        self._chat_open = False
        self._tail_on_top = False
        self._anchor_rect = QRect(0, 0, 300, 300)

        self._configure_flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(self._BUBBLE_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12 + self._TAIL_HEIGHT)
        outer.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        self._name_label = QLabel("Miko", self)
        self._name_label.setStyleSheet(
            "color: #1c4e8a; font-weight: 700; font-size: 11px; background: transparent;"
        )
        header.addWidget(self._name_label)

        self._mood_badge = QLabel("Cheerful", self)
        self._mood_badge.setStyleSheet(
            "color: #1c65b8; background-color: #e6f2ff; border: 1px solid #9ecbff;"
            "border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 600;"
        )
        header.addWidget(self._mood_badge)
        header.addStretch(1)

        self._close_btn = QPushButton("×", self)
        self._close_btn.setFixedSize(18, 18)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setStyleSheet(
            "QPushButton { color: #5b799e; background: transparent; border: none;"
            " font-size: 14px; font-weight: 700; }"
            "QPushButton:hover { color: #1c4e8a; }"
        )
        self._close_btn.clicked.connect(self.dismiss)
        header.addWidget(self._close_btn)
        outer.addLayout(header)

        self._message_label = QLabel("Nya~!", self)
        self._message_label.setWordWrap(True)
        self._message_label.setStyleSheet(
            "color: #1f2b3d; font-size: 12px; line-height: 1.3; background: transparent;"
        )
        outer.addWidget(self._message_label)

        self._input_row = QWidget(self)
        input_layout = QHBoxLayout(self._input_row)
        input_layout.setContentsMargins(0, 2, 0, 0)
        input_layout.setSpacing(6)

        self._input_box = QLineEdit(self._input_row)
        self._input_box.setPlaceholderText("Talk to Miko...")
        self._input_box.setStyleSheet(
            "QLineEdit { background: #f4f9ff; color: #1a2433; border: 1px solid #9ecbff;"
            " border-radius: 9px; padding: 4px 8px; font-size: 11px; }"
            "QLineEdit:focus { border: 1.5px solid #3584e4; background: #ffffff; }"
        )
        self._input_box.returnPressed.connect(self._emit_input)
        input_layout.addWidget(self._input_box, stretch=1)

        self._send_btn = QPushButton("Send", self._input_row)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #3584e4; color: #ffffff; border: none;"
            " border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background: #2670ca; }"
        )
        self._send_btn.clicked.connect(self._emit_input)
        input_layout.addWidget(self._send_btn)

        self._mic_btn = QPushButton("Mic", self._input_row)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Click to speak to Miko (offline Whisper STT)")
        self._mic_btn.clicked.connect(self.mic_clicked.emit)
        input_layout.addWidget(self._mic_btn)
        self.set_listening(False)

        self._input_row.setVisible(False)
        outer.addWidget(self._input_row)

        self._level_bar = QProgressBar(self)
        self._level_bar.setRange(0, 100)
        self._level_bar.setTextVisible(False)
        self._level_bar.setFixedHeight(5)
        self._level_bar.setStyleSheet(
            "QProgressBar { background: #e6effa; border: none; border-radius: 2px; }"
            "QProgressBar::chunk { background: #3584e4; border-radius: 2px; }"
        )
        self._level_bar.setVisible(False)
        outer.addWidget(self._level_bar)

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._on_auto_hide_timeout)

    def _configure_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def set_always_on_top(self, enabled: bool) -> None:
        """Keep bubble always-on-top state synchronized with Miko's window."""
        if self._always_on_top == enabled:
            return
        was_visible = self.isVisible()
        self._always_on_top = enabled
        self._configure_flags()
        if was_visible:
            self.show()
            self.raise_()

    def show_speech(
        self,
        text: str,
        mood_label: str,
        anchor_rect: QRect,
        auto_hide_ms: int = 4200,
    ) -> None:
        """Display a speech bubble above Miko (auto-hides if chat input is closed)."""
        self._message_label.setText(text)
        self._mood_badge.setText(mood_label)
        self._anchor_rect = anchor_rect
        self._resize_and_position(anchor_rect)
        self.show()
        self.raise_()

        if not self._chat_open and auto_hide_ms > 0:
            self._auto_hide_timer.start(auto_hide_ms)
        else:
            self._auto_hide_timer.stop()

    def open_chat(
        self,
        anchor_rect: QRect,
        mood_label: str,
        initial_text: str | None = None,
    ) -> None:
        """Open interactive quick-chat input attached to Miko's speech bubble."""
        self._chat_open = True
        self._auto_hide_timer.stop()
        self._input_row.setVisible(True)
        self._mood_badge.setText(mood_label)
        if initial_text:
            self._message_label.setText(initial_text)
        self._anchor_rect = anchor_rect
        self._resize_and_position(anchor_rect)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input_box.setFocus()

    def set_mic_level(self, level: float) -> None:
        """Update the live microphone input meter inside the bubble."""
        self._level_bar.setValue(int(max(0.0, min(1.0, level)) * 100))

    def set_listening(self, listening: bool) -> None:
        """Update the Mic button appearance and level meter while recording."""
        if hasattr(self, "_level_bar"):
            self._level_bar.setVisible(listening)
            if not listening:
                self._level_bar.setValue(0)
        if listening:
            self._mic_btn.setText("Stop")
            self._mic_btn.setStyleSheet(
                "QPushButton { background: #e04f5f; color: #ffffff; border: none;"
                " border-radius: 9px; padding: 4px 9px; font-size: 11px; font-weight: 700; }"
                "QPushButton:hover { background: #c93d4d; }"
            )
        else:
            self._mic_btn.setText("Mic")
            self._mic_btn.setStyleSheet(
                "QPushButton { background: #e6f2ff; color: #1c65b8; border: 1px solid #9ecbff;"
                " border-radius: 9px; padding: 4px 9px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: #d4e8ff; }"
            )

    def dismiss(self) -> None:
        """Hide the bubble and collapse chat input."""
        self._auto_hide_timer.stop()
        self._chat_open = False
        self._input_row.setVisible(False)
        self.hide()

    def update_anchor(self, anchor_rect: QRect) -> None:
        """Reposition bubble smoothly when Miko moves or resizes."""
        self._anchor_rect = anchor_rect
        if self.isVisible():
            self._resize_and_position(anchor_rect)

    def _on_auto_hide_timeout(self) -> None:
        if not self._chat_open:
            self.hide()

    def _emit_input(self) -> None:
        text = self._input_box.text().strip()
        if not text:
            return
        self._input_box.clear()
        self.message_submitted.emit(text)

    def _resize_and_position(self, anchor_rect: QRect) -> None:
        self.adjustSize()
        screen = (
            QApplication.screenAt(anchor_rect.center())
            or QApplication.primaryScreen()
        )
        if screen is None:
            x = anchor_rect.center().x() - self.width() // 2
            y = anchor_rect.top() - self.height() - 4
            self.move(x, y)
            return

        area = screen.availableGeometry()
        x = anchor_rect.center().x() - self.width() // 2
        x = max(area.left() + 8, min(x, area.right() - self.width() - 8))

        above_y = anchor_rect.top() - self.height() + 2
        if above_y >= area.top() + 6:
            self._tail_on_top = False
            self.layout().setContentsMargins(14, 12, 14, 12 + self._TAIL_HEIGHT)
            self.adjustSize()
            y = anchor_rect.top() - self.height() + 2
        else:
            self._tail_on_top = True
            self.layout().setContentsMargins(14, 12 + self._TAIL_HEIGHT, 14, 12)
            self.adjustSize()
            y = min(area.bottom() - self.height() - 6, anchor_rect.bottom() - 2)

        self.move(QPoint(x, y))
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            w = float(self.width())
            h = float(self.height())
            tail = float(self._TAIL_HEIGHT)
            radius = 14.0

            if self._tail_on_top:
                body_rect_top = tail + 1.5
                body_rect_bot = h - 1.5
            else:
                body_rect_top = 1.5
                body_rect_bot = h - tail - 1.5

            path = QPainterPath()
            path.addRoundedRect(1.5, body_rect_top, w - 3.0, body_rect_bot - body_rect_top, radius, radius)

            tail_x = max(
                28.0,
                min(w - 28.0, float(self._anchor_rect.center().x() - self.x())),
            )
            tail_path = QPainterPath()
            if self._tail_on_top:
                tail_path.moveTo(tail_x - 8.0, body_rect_top + 1.0)
                tail_path.lineTo(tail_x, 1.5)
                tail_path.lineTo(tail_x + 8.0, body_rect_top + 1.0)
            else:
                tail_path.moveTo(tail_x - 8.0, body_rect_bot - 1.0)
                tail_path.lineTo(tail_x, h - 1.5)
                tail_path.lineTo(tail_x + 8.0, body_rect_bot - 1.0)
            tail_path.closeSubpath()
            full_path = path.united(tail_path)

            painter.setPen(QPen(QColor(72, 148, 232, 235), 2.0))
            painter.setBrush(QColor(255, 255, 255, 244))
            painter.drawPath(full_path)
        finally:
            painter.end()
