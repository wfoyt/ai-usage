"""Formatting and presentation helpers for quota remaining & reset times."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from usage_analyzer.models import ProviderUsage, QuotaBucket, UsageSnapshot


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _now_utc(now: Optional[datetime]) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return _ensure_utc(now)


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return _ensure_utc(dt)


def format_countdown(reset_time: Optional[datetime], now: Optional[datetime] = None) -> str:
    """Format duration remaining until reset_time."""
    if reset_time is None:
        return "no active timer"
    current = _now_utc(now)
    target = _ensure_utc(reset_time)
    delta = target - current
    total_seconds = int(delta.total_seconds())
    if total_seconds <= 0:
        return "resetting now"
    if total_seconds < 60:
        return "<1m"

    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60

    if days >= 1:
        return f"{days}d {hours}h" if hours > 0 else f"{days}d"
    if hours >= 1:
        return f"{hours}h {minutes}m" if minutes > 0 else f"{hours}h"
    return f"{minutes}m"


def _format_clock(local_dt: datetime) -> str:
    return local_dt.strftime("%I:%M %p").lstrip("0")


def format_local_reset(
    reset_time: Optional[datetime],
    now: Optional[datetime] = None,
    compact_today: bool = False,
) -> str:
    """Format reset_time in the user's local timezone."""
    if reset_time is None:
        return "—"
    current_local = _now_utc(now).astimezone()
    target_local = _ensure_utc(reset_time).astimezone()
    clock = _format_clock(target_local)

    today = current_local.date()
    target_date = target_local.date()
    day_diff = (target_date - today).days

    if day_diff == 0:
        return clock if compact_today else f"Today {clock}"
    if day_diff == 1:
        return f"Tomorrow {clock}"
    if 1 < day_diff <= 6:
        return f"{target_local.strftime('%a')} {clock}"
    return f"{target_local.strftime('%b')} {target_local.day}, {clock}"


def format_reset_summary(
    reset_time: Optional[datetime],
    remaining_percent: float,
    now: Optional[datetime] = None,
    compact_today: bool = True,
) -> str:
    """Format a concise reset description combining countdown and local time."""
    if reset_time is None:
        return "full" if remaining_percent >= 99.9 else "no reset timer"
    current = _now_utc(now)
    if _ensure_utc(reset_time) <= current:
        return "resetting now"
    countdown = format_countdown(reset_time, current)
    local_str = format_local_reset(reset_time, current, compact_today=compact_today)
    return f"in {countdown} ({local_str})"


def render_bar(remaining_percent: float, width: int = 10) -> str:
    """Render a fixed-width Unicode progress bar representing remaining quota."""
    clamped = max(0.0, min(100.0, remaining_percent))
    filled = round((clamped / 100.0) * width)
    return ("█" * filled) + ("░" * (width - filled))


def severity_for_remaining(remaining_percent: Optional[float]) -> str:
    """Return severity bucket ('ok', 'warn', 'crit', or 'unknown') from remaining %."""
    if remaining_percent is None:
        return "unknown"
    if remaining_percent > 40.0:
        return "ok"
    if remaining_percent >= 20.0:
        return "warn"
    return "crit"


def status_dot(remaining_percent: Optional[float]) -> str:
    """Return colored status circle emoji for remaining quota."""
    sev = severity_for_remaining(remaining_percent)
    return {
        "ok": "🟢",
        "warn": "🟡",
        "crit": "🔴",
        "unknown": "⚪",
    }[sev]


def format_relative_age(
    fetched_at: Optional[datetime],
    now: Optional[datetime] = None,
) -> str:
    """Format how long ago data was fetched."""
    if fetched_at is None:
        return "never"
    current = _now_utc(now)
    seconds = max(0, int((current - _ensure_utc(fetched_at)).total_seconds()))
    if seconds < 45:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


def format_interval_label(seconds: int) -> str:
    """Format refresh interval seconds cleanly (e.g. 300 -> '5m')."""
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60}m"
    return f"{seconds}s"


def format_bucket_menu_line(
    bucket: QuotaBucket,
    now: Optional[datetime] = None,
    indent: str = "  ",
) -> str:
    """Format a plain-text menu line for a single quota bucket."""
    dot = status_dot(bucket.remaining_percent)
    bar = render_bar(bucket.remaining_percent, width=10)
    pct = round(bucket.remaining_percent)
    reset_info = format_reset_summary(
        bucket.reset_time,
        bucket.remaining_percent,
        now=now,
        compact_today=True,
    )
    return f"{indent}{dot} {bucket.label:<7} [{bar}] {pct:>3}% left · {reset_info}"


def _format_provider_cli(provider: ProviderUsage, now: datetime) -> list[str]:
    lines: list[str] = []
    title = provider.display_name
    if provider.subtitle:
        title = f"{title} ({provider.subtitle})"
    if provider.stale:
        title = f"{title} [cached]"
    lines.append(title)

    if provider.error and not provider.groups:
        lines.append(f"  Error: {provider.error}")
        return lines

    if provider.error:
        lines.append(f"  Note: {provider.error}")

    if not provider.groups and provider.extra_info:
        lines.append(f"  {provider.extra_info}")
        return lines

    show_group_names = len(provider.groups) > 1 or (
        len(provider.groups) == 1 and provider.groups[0].name != provider.display_name
    )
    for group in provider.groups:
        if show_group_names:
            lines.append(f"  {group.name}")
        for bucket in group.buckets:
            pct = f"{bucket.remaining_percent:.0f}%"
            bar = render_bar(bucket.remaining_percent, width=12)
            dot = status_dot(bucket.remaining_percent)
            if bucket.reset_time is not None:
                countdown = format_countdown(bucket.reset_time, now)
                local_at = format_local_reset(bucket.reset_time, now, compact_today=False)
                reset_text = f"resets in {countdown} ({local_at})"
            elif bucket.remaining_percent >= 99.9:
                reset_text = "full (no active timer)"
            else:
                reset_text = "no reset timer"
            indent = "    " if show_group_names else "  "
            lines.append(f"{indent}{dot} {bucket.label:<8} [{bar}] {pct:>4} left · {reset_text}")

    if provider.extra_info:
        lines.append(f"  {provider.extra_info}")
    return lines


def format_cli_report(snapshot: UsageSnapshot, now: Optional[datetime] = None) -> str:
    """Format a complete human-readable report for --once CLI output."""
    current = _now_utc(now)
    sections = [
        _format_provider_cli(snapshot.antigravity, current),
        _format_provider_cli(snapshot.claude_code, current),
    ]
    return "\n\n".join("\n".join(sec) for sec in sections)
