"""Declarative 2D puppet rig loader and QPainter layered renderer."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform

_DEFAULT_BONE_PARENTS: dict[str, str | None] = {
    "body": None,
    "tail": "body",
    "collar": "body",
    "head": "body",
    "bell": "collar",
    "paw_tag": "collar",
}


class RigLoadError(RuntimeError):
    """Raised when a rig configuration or one of its sprite layers fails to load."""


@dataclass(slots=True, frozen=True)
class PartAnchor:
    """Base placement, scale, pivot, and draw order for one puppet layer."""

    name: str
    path: str
    z_index: int
    anchor_x: float
    anchor_y: float
    scale: float
    pivot_nx: float
    pivot_ny: float
    parent: str | None = None


@dataclass(slots=True, frozen=True)
class ExpressionDef:
    """Head expression sprite definition and blink pairing."""

    key: str
    label: str
    path: str
    scale: float
    can_blink: bool = True
    blink_expression: str | None = "sleepy"


@dataclass(slots=True)
class LayerOffset:
    """Per-frame animation delta applied on top of a PartAnchor."""

    dx: float = 0.0
    dy: float = 0.0
    rotation: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0


@dataclass(slots=True)
class RigConfig:
    """Complete parsed rig layout from assets/config/rig_*.json."""

    name: str
    version: str
    canvas_width: int
    canvas_height: int
    parts: dict[str, PartAnchor] = field(default_factory=dict)
    expressions: dict[str, ExpressionDef] = field(default_factory=dict)


def load_rig_config(project_root: Path, rig_rel_path: str) -> RigConfig:
    """Parse and validate a puppet rig JSON file."""
    rig_file = project_root / rig_rel_path
    if not rig_file.exists():
        raise RigLoadError(f"Rig config not found: {rig_file}")

    try:
        raw = json.loads(rig_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RigLoadError(f"Invalid JSON in rig config {rig_file}: {exc}") from exc

    if not isinstance(raw, dict):
        raise RigLoadError(f"Rig config must be a JSON object: {rig_file}")

    canvas_w = int(raw.get("canvas_width", 520))
    canvas_h = int(raw.get("canvas_height", 520))
    if canvas_w <= 0 or canvas_h <= 0:
        raise RigLoadError(f"Invalid rig canvas dimensions: {canvas_w}x{canvas_h}")

    parts_raw = raw.get("parts")
    if not isinstance(parts_raw, dict) or not parts_raw:
        raise RigLoadError(f"Rig config missing 'parts' mapping: {rig_file}")

    parts: dict[str, PartAnchor] = {}
    for name, item in parts_raw.items():
        parts[name] = PartAnchor(
            name=name,
            path=str(item["path"]),
            z_index=int(item.get("z_index", 0)),
            anchor_x=float(item["anchor_x"]),
            anchor_y=float(item["anchor_y"]),
            scale=float(item.get("scale", 1.0)),
            pivot_nx=float(item.get("pivot_nx", 0.5)),
            pivot_ny=float(item.get("pivot_ny", 0.5)),
            parent=item.get("parent", _DEFAULT_BONE_PARENTS.get(name)),
        )

    expr_raw = raw.get("expressions")
    if not isinstance(expr_raw, dict) or not expr_raw:
        raise RigLoadError(f"Rig config missing 'expressions' mapping: {rig_file}")

    expressions: dict[str, ExpressionDef] = {}
    for key, item in expr_raw.items():
        blink_expr = item.get("blink_expression")
        expressions[key] = ExpressionDef(
            key=key,
            label=str(item.get("label", key)),
            path=str(item["path"]),
            scale=float(item.get("scale", 1.0)),
            can_blink=bool(item.get("can_blink", False)),
            blink_expression=str(blink_expr) if blink_expr else None,
        )

    return RigConfig(
        name=str(raw.get("name", "miko_rig")),
        version=str(raw.get("version", "1.0")),
        canvas_width=canvas_w,
        canvas_height=canvas_h,
        parts=parts,
        expressions=expressions,
    )


class PuppetRig:
    """In-memory layered 2D puppet renderer with cached pixmaps."""

    def __init__(self, config: RigConfig, project_root: Path) -> None:
        self.config = config
        self._ordered_parts: list[PartAnchor] = sorted(
            config.parts.values(), key=lambda part: part.z_index
        )
        self._part_pixmaps: dict[str, QPixmap] = {}
        self._expression_pixmaps: dict[str, QPixmap] = {}
        self._walk_frames: list[QPixmap] = []

        for part in self._ordered_parts:
            self._part_pixmaps[part.name] = self._load_pixmap(project_root / part.path)

        for key, expr in config.expressions.items():
            self._expression_pixmaps[key] = self._load_pixmap(project_root / expr.path)

        walk_dir = project_root / "assets" / "processed" / "walk_cycle"
        if walk_dir.exists():
            for wf in sorted(walk_dir.glob("walk_*.png")):
                pm = QPixmap(str(wf))
                if not pm.isNull():
                    self._walk_frames.append(pm)

    @staticmethod
    def _load_pixmap(file_path: Path) -> QPixmap:
        if not file_path.exists():
            raise RigLoadError(f"Rig layer image not found: {file_path}")
        pixmap = QPixmap(str(file_path))
        if pixmap.isNull():
            raise RigLoadError(f"Failed to decode rig layer image: {file_path}")
        return pixmap

    @property
    def has_walk_cycle(self) -> bool:
        return len(self._walk_frames) > 0

    def render_walk_frame(
        self,
        painter: QPainter,
        target_width: int,
        target_height: int,
        frame_idx: int,
        *,
        flip_x: bool = False,
        squash: float = 0.0,
        lean_deg: float = 0.0,
        bob_y: float = 0.0,
    ) -> None:
        """Render a 4-legged walking sprite frame aligned to the bottom-center baseline."""
        if not self._walk_frames or target_width <= 0 or target_height <= 0:
            return
        pm = self._walk_frames[frame_idx % len(self._walk_frames)]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Fit frame height comfortably (~84% of widget height) anchored at bottom-center
        scale = (target_height * 0.84) / max(1, pm.height())
        sx = scale * (1.0 - squash * 0.6) * (-1.0 if flip_x else 1.0)
        sy = scale * (1.0 + squash)

        painter.translate(target_width * 0.5, target_height * 0.96 + bob_y)
        if lean_deg != 0.0:
            painter.rotate(lean_deg * (-1.0 if flip_x else 1.0))
        painter.scale(sx, sy)
        painter.drawPixmap(QPointF(-pm.width() * 0.5, -pm.height()), pm)
        painter.restore()

    @property
    def aspect_ratio(self) -> float:
        """Canvas width divided by canvas height."""
        return self.config.canvas_width / self.config.canvas_height

    def expression_keys(self) -> list[str]:
        """Return ordered expression identifiers."""
        return list(self.config.expressions.keys())

    def get_expression_def(self, key: str) -> ExpressionDef:
        """Return an ExpressionDef, falling back to 'neutral' or first entry."""
        if key in self.config.expressions:
            return self.config.expressions[key]
        if "neutral" in self.config.expressions:
            return self.config.expressions["neutral"]
        return next(iter(self.config.expressions.values()))

    def render(
        self,
        painter: QPainter,
        target_width: int,
        target_height: int,
        expression_key: str,
        offsets: dict[str, LayerOffset] | None = None,
        flip_x: bool = False,
    ) -> None:
        """Render all rig layers in z-order into the given painter."""
        if target_width <= 0 or target_height <= 0:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        sx = target_width / self.config.canvas_width
        sy = target_height / self.config.canvas_height
        painter.scale(sx, sy)
        if flip_x:
            painter.translate(self.config.canvas_width, 0.0)
            painter.scale(-1.0, 1.0)

        active_expr = self.get_expression_def(expression_key)
        layer_offsets = offsets or {}
        bone_cache: dict[str, QTransform] = {}

        def _get_bone_transform(part_name: str, visiting: set[str] | None = None) -> QTransform:
            if part_name in bone_cache:
                return bone_cache[part_name]
            part = self.config.parts[part_name]
            seen = set(visiting or ())
            parent_name = part.parent
            if parent_name and parent_name in self.config.parts and parent_name not in seen:
                seen.add(part_name)
                parent_part = self.config.parts[parent_name]
                tf = QTransform(_get_bone_transform(parent_name, seen))
                local_x = part.anchor_x - parent_part.anchor_x
                local_y = part.anchor_y - parent_part.anchor_y
            else:
                tf = QTransform()
                local_x = part.anchor_x
                local_y = part.anchor_y

            delta = layer_offsets.get(part_name)
            dx = delta.dx if delta is not None else 0.0
            dy = delta.dy if delta is not None else 0.0
            rotation = delta.rotation if delta is not None else 0.0
            scale_x = delta.scale_x if delta is not None else 1.0
            scale_y = delta.scale_y if delta is not None else 1.0

            tf.translate(local_x + dx, local_y + dy)
            if rotation != 0.0:
                tf.rotate(rotation)
            tf.scale(scale_x, scale_y)
            bone_cache[part_name] = tf
            return tf

        for part in self._ordered_parts:
            if part.name == "head":
                pixmap = self._expression_pixmaps[active_expr.key]
                base_scale = active_expr.scale
            else:
                pixmap = self._part_pixmaps[part.name]
                base_scale = part.scale

            painter.save()
            painter.setTransform(_get_bone_transform(part.name), combine=True)
            painter.scale(base_scale, base_scale)

            draw_x = -pixmap.width() * part.pivot_nx
            draw_y = -pixmap.height() * part.pivot_ny
            painter.drawPixmap(QPointF(draw_x, draw_y), pixmap)
            painter.restore()

        painter.restore()

    def render_to_image(
        self,
        target_width: int,
        target_height: int,
        expression_key: str,
        offsets: dict[str, LayerOffset] | None = None,
    ) -> QImage:
        """Render a rig frame to an offscreen transparent QImage (useful for previews/tests)."""
        image = QImage(target_width, target_height, QImage.Format.Format_RGBA8888)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            self.render(painter, target_width, target_height, expression_key, offsets)
        finally:
            painter.end()
        return image
