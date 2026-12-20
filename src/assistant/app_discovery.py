"""Dynamic Windows Start Menu and PATH application discovery."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True, frozen=True)
class DiscoveredApp:
    """An installed Windows application discovered via Start Menu or PATH."""

    name: str
    launch_target: str  # .lnk path or executable path
    kind: str  # "shortcut" | "exe"


def discover_start_menu_apps() -> list[DiscoveredApp]:
    """Scan Windows Start Menu Programs folders for .lnk application shortcuts."""
    roots: list[Path] = []
    prog_data = os.environ.get("ProgramData")
    app_data = os.environ.get("APPDATA")
    if prog_data:
        roots.append(Path(prog_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if app_data:
        roots.append(Path(app_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")

    apps: list[DiscoveredApp] = []
    seen: set[str] = set()
    for root in roots:
        try:
            if not root.exists():
                continue
            for lnk in root.rglob("*.lnk"):
                stem = lnk.stem.strip()
                key = stem.lower()
                if not stem or key in seen or "uninstall" in key:
                    continue
                seen.add(key)
                apps.append(DiscoveredApp(name=stem, launch_target=str(lnk), kind="shortcut"))
        except OSError:
            continue
    return apps


def find_installed_app(query: str) -> DiscoveredApp | None:
    """Find a matching installed Windows app by name from Start Menu or PATH."""
    q = query.lower().strip()
    if not q:
        return None

    apps = discover_start_menu_apps()
    # Exact stem match first, then substring match
    for app in apps:
        if app.name.lower() == q:
            return app
    for app in apps:
        if q in app.name.lower():
            return app

    exe = shutil.which(q) or shutil.which(f"{q}.exe")
    if exe:
        return DiscoveredApp(name=Path(exe).stem, launch_target=exe, kind="exe")
    return None
