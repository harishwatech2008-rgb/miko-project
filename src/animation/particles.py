"""Lightweight QPainter renderer for floating mood, movement, and sleep particles."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen

from src.animation.behavior import FloatingParticle


def draw_particles(
    painter: QPainter,
    particles: list[FloatingParticle],
    width: int,
    height: int,
) -> None:
    """Render floating hearts, sparks, sleep 'Z', dust puffs, notes, and punctuation."""
    if not particles:
        return

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    for p in particles:
        alpha = int(round(p.alpha * 255))
        if alpha <= 2:
            continue

        px = p.x * width
        py = p.y * height
        scale = width / 300.0
        size = p.size * scale

        if p.kind == "heart":
            _draw_heart(painter, px, py, size, alpha)
        elif p.kind == "spark":
            _draw_spark(painter, px, py, size, alpha)
        elif p.kind == "zzz":
            _draw_glyph(painter, px, py, size, alpha, "Z", QColor(135, 206, 255, alpha))
        elif p.kind == "note":
            _draw_glyph(painter, px, py, size, alpha, "♪", QColor(255, 130, 185, alpha))
        elif p.kind == "question":
            _draw_glyph(painter, px, py, size, alpha, "?", QColor(110, 195, 255, alpha))
        elif p.kind == "surprise":
            _draw_glyph(painter, px, py, size, alpha, "!", QColor(255, 196, 64, alpha))
        elif p.kind == "dust":
            _draw_dust(painter, px, py, size, alpha)

    painter.restore()


def _draw_heart(painter: QPainter, cx: float, cy: float, size: float, alpha: int) -> None:
    r = size * 0.48
    path = QPainterPath()
    path.moveTo(cx, cy + r * 0.85)
    path.cubicTo(cx - r * 1.4, cy - r * 0.1, cx - r * 0.9, cy - r * 1.15, cx, cy - r * 0.35)
    path.cubicTo(cx + r * 0.9, cy - r * 1.15, cx + r * 1.4, cy - r * 0.1, cx, cy + r * 0.85)

    painter.setPen(QPen(QColor(255, 255, 255, alpha), 1.8))
    painter.setBrush(QColor(255, 86, 148, alpha))
    painter.drawPath(path)


def _draw_spark(painter: QPainter, cx: float, cy: float, size: float, alpha: int) -> None:
    r = size * 0.55
    inner = r * 0.30
    path = QPainterPath()
    points = [
        QPointF(cx, cy - r),
        QPointF(cx + inner, cy - inner),
        QPointF(cx + r, cy),
        QPointF(cx + inner, cy + inner),
        QPointF(cx, cy + r),
        QPointF(cx - inner, cy + inner),
        QPointF(cx - r, cy),
        QPointF(cx - inner, cy - inner),
    ]
    path.moveTo(points[0])
    for pt in points[1:]:
        path.lineTo(pt)
    path.closeSubpath()

    painter.setPen(QPen(QColor(255, 255, 255, alpha), 1.4))
    painter.setBrush(QColor(78, 178, 255, alpha))
    painter.drawPath(path)


def _draw_dust(painter: QPainter, cx: float, cy: float, size: float, alpha: int) -> None:
    a = int(alpha * 0.55)
    painter.setPen(QColor(255, 255, 255, int(a * 0.4)))
    painter.setBrush(QColor(232, 238, 246, a))
    r = size * 0.38
    painter.drawEllipse(QPointF(cx, cy), r, r * 0.72)
    painter.drawEllipse(QPointF(cx - r * 0.55, cy + r * 0.12), r * 0.65, r * 0.52)


def _draw_glyph(
    painter: QPainter,
    cx: float,
    cy: float,
    size: float,
    alpha: int,
    glyph: str,
    fill_color: QColor,
) -> None:
    font = QFont("Segoe UI", max(8, int(round(size * 0.78))), QFont.Weight.Bold)
    painter.setFont(font)
    painter.setPen(QColor(24, 46, 98, alpha))
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        painter.drawText(QPointF(cx + ox, cy + oy), glyph)
    painter.setPen(fill_color)
    painter.drawText(QPointF(cx, cy), glyph)
