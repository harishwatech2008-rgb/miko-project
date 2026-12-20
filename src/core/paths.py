"""Runtime path resolution for source and PyInstaller-frozen builds."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True, frozen=True)
class RuntimePaths:
    """Separates read-only bundled resources from writable user data."""

    bundle_root: Path
    data_root: Path
    is_frozen: bool


def resolve_runtime_paths(source_root: Path | None = None) -> RuntimePaths:
    """Resolve bundle and writable data directories for dev or frozen execution."""
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        local_app_data = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        data = local_app_data / "ProjectMiko"
        data.mkdir(parents=True, exist_ok=True)
        return RuntimePaths(bundle_root=bundle, data_root=data, is_frozen=True)

    root = source_root or Path(__file__).resolve().parents[2]
    return RuntimePaths(bundle_root=root, data_root=root, is_frozen=False)
