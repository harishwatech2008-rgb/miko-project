"""Build script for packaging Project Miko into a Windows .exe via PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image


def generate_app_icon(project_root: Path) -> Path:
    """Create a multi-size Windows .ico file from Miko's master reference."""
    src_png = project_root / "assets" / "original" / "full_body" / "miko_master_reference.png"
    out_ico = project_root / "build" / "miko.ico"
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_png) as img:
        rgba = img.convert("RGBA")
        rgba.save(
            out_ico,
            format="ICO",
            sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    return out_ico


def main() -> int:
    project_root = Path(__file__).resolve().parent.parent
    ico = generate_app_icon(project_root)
    print(f"Generated Windows icon: {ico}")

    spec_file = project_root / "project_miko.spec"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(spec_file)]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(project_root), check=False)
    if proc.returncode != 0:
        return proc.returncode

    exe_path = project_root / "dist" / "ProjectMiko" / "ProjectMiko.exe"
    print(f"Built executable: {exe_path} (exists={exe_path.exists()})")
    return 0 if exe_path.exists() else 1


if __name__ == "__main__":
    raise SystemExit(main())
