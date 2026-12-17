"""Data models for normalized Antigravity and Claude Code quota usage."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def _dt_to_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _dt_from_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass
class QuotaBucket:
    """Single quota bucket (e.g. 5-hour or weekly window)."""

    id: str
    label: str
    window: str
    remaining_percent: float
    reset_time: Optional[datetime] = None
    description: Optional[str] = None

    @property
    def used_percent(self) -> float:
        """Return used percentage clamped to [0, 100]."""
        return max(0.0, min(100.0, 100.0 - self.remaining_percent))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "window": self.window,
            "remaining_percent": round(self.remaining_percent, 2),
            "used_percent": round(self.used_percent, 2),
            "reset_time": _dt_to_iso(self.reset_time),
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuotaBucket:
        return cls(
            id=str(data["id"]),
            label=str(data["label"]),
            window=str(data["window"]),
            remaining_percent=float(data["remaining_percent"]),
            reset_time=_dt_from_iso(data.get("reset_time")),
            description=data.get("description"),
        )


@dataclass
class ProviderGroup:
    """Logical group of quota buckets within a provider."""

    name: str
    buckets: list[QuotaBucket] = field(default_factory=list)
    description: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "buckets": [b.to_dict() for b in self.buckets],
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProviderGroup:
        return cls(
            name=str(data["name"]),
            buckets=[QuotaBucket.from_dict(b) for b in data.get("buckets", [])],
            description=data.get("description"),
        )


@dataclass
class ProviderUsage:
    """Normalized quota status for a single provider."""

    provider_id: str
    display_name: str
    subtitle: Optional[str] = None
    groups: list[ProviderGroup] = field(default_factory=list)
    fetched_at: Optional[datetime] = None
    error: Optional[str] = None
    stale: bool = False
    rate_limited_until: Optional[datetime] = None
    extra_info: Optional[str] = None

    def all_buckets(self) -> list[QuotaBucket]:
        """Return all buckets across every group."""
        return [bucket for group in self.groups for bucket in group.buckets]

    def min_remaining_percent(self) -> Optional[float]:
        """Return lowest remaining percentage across all buckets, or None."""
        buckets = self.all_buckets()
        if not buckets:
            return None
        return min(b.remaining_percent for b in buckets)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "subtitle": self.subtitle,
            "groups": [g.to_dict() for g in self.groups],
            "fetched_at": _dt_to_iso(self.fetched_at),
            "error": self.error,
            "stale": self.stale,
            "rate_limited_until": _dt_to_iso(self.rate_limited_until),
            "extra_info": self.extra_info,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProviderUsage:
        return cls(
            provider_id=str(data["provider_id"]),
            display_name=str(data["display_name"]),
            subtitle=data.get("subtitle"),
            groups=[ProviderGroup.from_dict(g) for g in data.get("groups", [])],
            fetched_at=_dt_from_iso(data.get("fetched_at")),
            error=data.get("error"),
            stale=bool(data.get("stale", False)),
            rate_limited_until=_dt_from_iso(data.get("rate_limited_until")),
            extra_info=data.get("extra_info"),
        )


@dataclass
class UsageSnapshot:
    """Combined snapshot across all tracked providers."""

    antigravity: ProviderUsage
    claude_code: ProviderUsage
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "antigravity": self.antigravity.to_dict(),
            "claude_code": self.claude_code.to_dict(),
            "updated_at": _dt_to_iso(self.updated_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UsageSnapshot:
        updated_at = _dt_from_iso(data.get("updated_at")) or datetime.now(timezone.utc)
        return cls(
            antigravity=ProviderUsage.from_dict(data["antigravity"]),
            claude_code=ProviderUsage.from_dict(data["claude_code"]),
            updated_at=updated_at,
        )
