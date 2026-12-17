"""Dynamic dual-gauge SVG tray icon generation for KDE Plasma."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from usage_analyzer.formatting import severity_for_remaining

_COLORS = {
    "ok": "#22c55e",
    "warn": "#f59e0b",
    "crit": "#ef4444",
    "unknown": "#94a3b8",
}


def _quantize_bucket(remaining_percent: Optional[float]) -> Optional[int]:
    if remaining_percent is None:
        return None
    clamped = max(0.0, min(100.0, remaining_percent))
    return int(round(clamped / 10.0))


def _bar_svg(
    x: int,
    bucket: Optional[int],
    severity: str,
    track_fill: str = "#334155",
) -> str:
    """Render one vertical gauge bar at column x within a 24x24 viewBox."""
    bar_width = 6
    max_height = 14
    top_y = 5
    bottom_y = top_y + max_height
    track = (
        f'<rect x="{x}" y="{top_y}" width="{bar_width}" height="{max_height}" '
        f'rx="2" fill="{track_fill}" opacity="0.55"/>'
    )
    if bucket is None:
        dash_y = top_y + (max_height // 2) - 1
        fg = (
            f'<rect x="{x + 1}" y="{dash_y}" width="{bar_width - 2}" height="2" '
            f'rx="1" fill="{_COLORS["unknown"]}"/>'
        )
        return track + fg

    color = _COLORS.get(severity, _COLORS["unknown"])
    if bucket == 0:
        fill_h = 2
    else:
        fill_h = max(2, round((bucket / 10.0) * max_height))
    fill_y = bottom_y - fill_h
    fg = (
        f'<rect x="{x}" y="{fill_y}" width="{bar_width}" height="{fill_h}" '
        f'rx="2" fill="{color}"/>'
    )
    return track + fg


def render_dual_gauge_svg(
    ag_bucket: Optional[int],
    ag_severity: str,
    cc_bucket: Optional[int],
    cc_severity: str,
) -> str:
    """Return a 24x24 SVG showing Antigravity (left) and Claude Code (right) gauges."""
    left = _bar_svg(5, ag_bucket, ag_severity)
    right = _bar_svg(13, cc_bucket, cc_severity)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">\n'
        '  <rect x="1.5" y="1.5" width="21" height="21" rx="5" '
        'fill="#1e293b" fill-opacity="0.88" stroke="#64748b" stroke-opacity="0.55" stroke-width="1"/>\n'
        f'  {left}\n'
        f'  {right}\n'
        '</svg>\n'
    )


def ensure_tray_icon(
    ag_remaining: Optional[float],
    cc_remaining: Optional[float],
    icon_dir: Path,
) -> str:
    """Ensure a deterministic state-named SVG exists in icon_dir and return its icon name."""
    ag_b = _quantize_bucket(ag_remaining)
    cc_b = _quantize_bucket(cc_remaining)
    ag_sev = severity_for_remaining(ag_remaining)
    cc_sev = severity_for_remaining(cc_remaining)
    ag_tag = "x" if ag_b is None else f"{ag_b}{ag_sev[0]}"
    cc_tag = "x" if cc_b is None else f"{cc_b}{cc_sev[0]}"
    icon_name = f"ua-dual-{ag_tag}-{cc_tag}"
    icon_dir.mkdir(parents=True, exist_ok=True)
    icon_path = icon_dir / f"{icon_name}.svg"
    if not icon_path.exists():
        icon_path.write_text(
            render_dual_gauge_svg(ag_b, ag_sev, cc_b, cc_sev),
            encoding="utf-8",
        )
    return icon_name
