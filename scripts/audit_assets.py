"""Automated asset inventory inspector for Project Miko.

Uses PySide6 QImage so no extra image libraries are required in Phase 1/2.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtGui import QImage


SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def inspect_assets(project_root: Path) -> list[dict[str, object]]:
    """Inspect all image files under assets/ without modifying any file."""
    assets_dir = project_root / "assets"
    results: list[dict[str, object]] = []

    if not assets_dir.exists():
        return results

    for path in sorted(assets_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        img = QImage(str(path))
        if img.isNull():
            results.append(
                {
                    "file": path.name,
                    "folder": str(path.parent.relative_to(project_root)).replace("\\", "/"),
                    "bytes": path.stat().st_size,
                    "valid": False,
                    "error": "Failed to decode image",
                }
            )
            continue

        has_alpha = img.hasAlphaChannel()
        corner_alpha = img.pixelColor(0, 0).alpha() if has_alpha else 255

        results.append(
            {
                "file": path.name,
                "folder": str(path.parent.relative_to(project_root)).replace("\\", "/"),
                "bytes": path.stat().st_size,
                "width": img.width(),
                "height": img.height(),
                "has_alpha_channel": has_alpha,
                "top_left_alpha": corner_alpha,
                "valid": True,
            }
        )

    return results


def main() -> int:
    """Run asset inspection and print a readable summary table."""
    project_root = Path(__file__).resolve().parent.parent
    inventory = inspect_assets(project_root)
    print(json.dumps(inventory, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
