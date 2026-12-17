"""Atomic cache and user configuration persistence."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from usage_analyzer.models import UsageSnapshot

DEFAULT_REFRESH_INTERVAL = 300
MIN_REFRESH_INTERVAL = 60


def get_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "usage-analyzer"


def get_config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "usage-analyzer"


def get_state_path() -> Path:
    return get_cache_dir() / "state.json"


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def get_tray_icon_dir() -> Path:
    return get_cache_dir() / "icons"


@dataclass
class AppConfig:
    """User configuration persisted under ~/.config/usage-analyzer/config.json."""

    refresh_interval_seconds: int = DEFAULT_REFRESH_INTERVAL

    def clamped_interval(self) -> int:
        return max(MIN_REFRESH_INTERVAL, int(self.refresh_interval_seconds))


def _atomic_write(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_snapshot(snapshot: UsageSnapshot, path: Optional[Path] = None) -> None:
    """Persist sanitized usage snapshot (never credentials) with 0600 permissions."""
    target = path or get_state_path()
    data = json.dumps(snapshot.to_dict(), indent=2)
    _atomic_write(target, data, mode=0o600)


def load_snapshot(path: Optional[Path] = None) -> Optional[UsageSnapshot]:
    """Load cached usage snapshot from disk, returning None if absent/corrupt."""
    target = path or get_state_path()
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return UsageSnapshot.from_dict(raw)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def load_config(path: Optional[Path] = None) -> AppConfig:
    """Load user config, falling back to defaults if missing or invalid."""
    target = path or get_config_path()
    if not target.is_file():
        return AppConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        interval = int(raw.get("refresh_interval_seconds", DEFAULT_REFRESH_INTERVAL))
        return AppConfig(refresh_interval_seconds=max(MIN_REFRESH_INTERVAL, interval))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return AppConfig()


def save_config(config: AppConfig, path: Optional[Path] = None) -> None:
    """Persist user config atomically."""
    target = path or get_config_path()
    payload = {
        "refresh_interval_seconds": config.clamped_interval(),
    }
    _atomic_write(target, json.dumps(payload, indent=2) + "\n", mode=0o644)
