"""XDG autostart desktop entry helper (~/.config/autostart/usage-analyzer.desktop)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

DESKTOP_FILENAME = "usage-analyzer.desktop"


def get_autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "autostart" / DESKTOP_FILENAME


def resolve_exec_command() -> str:
    """Resolve the safest Exec command for desktop/autostart invocation."""
    installed = Path.home() / ".local" / "bin" / "usage-analyzer"
    if installed.is_file() and os.access(installed, os.X_OK):
        return str(installed)
    found = shutil.which("usage-analyzer")
    if found:
        return found
    repo_root = Path(__file__).resolve().parent.parent
    return f"/usr/bin/env PYTHONPATH={repo_root} /usr/bin/python3 -m usage_analyzer"


def build_desktop_entry(exec_cmd: str, autostart: bool = False) -> str:
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=AI Usage Analyzer",
        "Comment=System tray monitor for Antigravity and Claude Code usage limits",
        f"Exec={exec_cmd}",
        "Icon=usage-analyzer",
        "Terminal=false",
        "Categories=Utility;System;Monitor;",
        "StartupNotify=false",
    ]
    if autostart:
        lines.append("X-KDE-autostart-after=panel")
    return "\n".join(lines) + "\n"


def is_autostart_enabled() -> bool:
    return get_autostart_path().is_file()


def set_autostart(enabled: bool) -> bool:
    """Enable or disable the XDG autostart desktop entry. Returns resulting state."""
    path = get_autostart_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            build_desktop_entry(resolve_exec_command(), autostart=True),
            encoding="utf-8",
        )
        return True
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return path.is_file()
    return False
