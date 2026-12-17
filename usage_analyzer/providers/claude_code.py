"""Claude Code usage fetcher via Anthropic's OAuth usage endpoint."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from usage_analyzer.formatting import parse_iso_datetime
from usage_analyzer.models import ProviderGroup, ProviderUsage, QuotaBucket

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
ANTHROPIC_BETA = "oauth-2025-04-20"
DEFAULT_CLAUDE_VERSION = "2.1.348"
MIN_MANUAL_COOLDOWN_SECONDS = 30.0
MIN_429_BACKOFF_SECONDS = 120.0
MAX_429_BACKOFF_SECONDS = 900.0

_cached_claude_version: Optional[str] = None


@dataclass
class ClaudeCredentials:
    """Parsed OAuth credentials from ~/.claude/.credentials.json."""

    access_token: str
    subscription_type: Optional[str] = None
    expires_at_ms: Optional[int] = None

    def is_expired(self, now_ms: Optional[int] = None) -> bool:
        if self.expires_at_ms is None:
            return False
        current = now_ms if now_ms is not None else int(time.time() * 1000)
        return current >= self.expires_at_ms


def find_claude_binary() -> Optional[str]:
    """Locate the `claude` CLI binary across standard and user paths."""
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    candidates = [
        Path("/usr/bin/claude"),
        Path("/usr/sbin/claude"),
        Path("/usr/local/bin/claude"),
        home / ".local" / "bin" / "claude",
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def detect_claude_version() -> str:
    """Detect installed Claude Code version once for the User-Agent header."""
    global _cached_claude_version
    if _cached_claude_version is not None:
        return _cached_claude_version

    claude_bin = find_claude_binary()
    if claude_bin:
        try:
            proc = subprocess.run(
                [claude_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                token = proc.stdout.strip().split()[0]
                if token and token[0].isdigit():
                    _cached_claude_version = token
                    return _cached_claude_version
        except (OSError, subprocess.TimeoutExpired):
            pass

    _cached_claude_version = DEFAULT_CLAUDE_VERSION
    return _cached_claude_version


def load_claude_credentials(
    path: Optional[Path] = None,
) -> ClaudeCredentials:
    """Read Claude Code OAuth credentials fresh from disk."""
    cred_path = path or (Path.home() / ".claude" / ".credentials.json")
    if not cred_path.is_file():
        raise FileNotFoundError(
            "Claude credentials not found — run `claude` to sign in"
        )

    try:
        raw = json.loads(cred_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read Claude credentials: {exc}") from exc

    oauth = raw.get("claudeAiOauth")
    if not isinstance(oauth, dict) or not oauth.get("accessToken"):
        raise ValueError("Missing OAuth access token — run `claude` to sign in")

    sub = oauth.get("subscriptionType")
    expires_raw = oauth.get("expiresAt")
    expires_ms = int(expires_raw) if isinstance(expires_raw, (int, float)) else None
    return ClaudeCredentials(
        access_token=str(oauth["accessToken"]),
        subscription_type=str(sub) if sub else None,
        expires_at_ms=expires_ms,
    )


def _format_subscription(sub: Optional[str]) -> Optional[str]:
    if not sub:
        return None
    mapping = {
        "pro": "Pro",
        "max": "Max",
        "team": "Team",
        "enterprise": "Enterprise",
        "free": "Free",
    }
    return mapping.get(sub.lower(), sub.replace("_", " ").title())


def _extract_remaining_percent(bucket_data: dict[str, Any]) -> float:
    used = bucket_data.get("utilization_precise")
    if used is None:
        used = bucket_data.get("utilization")
    if used is None:
        used = 0.0
    return max(0.0, min(100.0, 100.0 - float(used)))


def parse_claude_usage_json(
    payload: dict[str, Any],
    subscription_type: Optional[str] = None,
    fetched_at: Optional[datetime] = None,
) -> ProviderUsage:
    """Parse Anthropic `/api/oauth/usage` JSON into a normalized ProviderUsage."""
    now = fetched_at or datetime.now(timezone.utc)
    buckets: list[QuotaBucket] = []

    specs = [
        ("five_hour", "claude-5h", "5-Hour", "5h"),
        ("seven_day", "claude-weekly", "Weekly", "weekly"),
        ("seven_day_sonnet", "claude-weekly-sonnet", "Sonnet 7d", "weekly"),
        ("seven_day_opus", "claude-weekly-opus", "Opus 7d", "weekly"),
    ]
    for key, bucket_id, label, window in specs:
        entry = payload.get(key)
        if not isinstance(entry, dict):
            continue
        remaining_pct = _extract_remaining_percent(entry)
        reset_time = parse_iso_datetime(entry.get("resets_at"))
        buckets.append(
            QuotaBucket(
                id=bucket_id,
                label=label,
                window=window,
                remaining_percent=remaining_pct,
                reset_time=reset_time,
            )
        )

    groups = [ProviderGroup(name="Claude Code", buckets=buckets)] if buckets else []

    extra_info: Optional[str] = None
    breakdown = payload.get("seven_day_breakdown")
    if isinstance(breakdown, dict):
        rows = breakdown.get("rows")
        if isinstance(rows, list):
            parts = [
                f"{r.get('display_name', r.get('key'))} {r.get('percent')}%"
                for r in rows
                if isinstance(r, dict) and (r.get("percent") or 0) > 0
            ]
            if parts:
                extra_info = "Weekly share: " + ", ".join(parts)

    return ProviderUsage(
        provider_id="claude_code",
        display_name="Claude Code",
        subtitle=_format_subscription(subscription_type),
        groups=groups,
        fetched_at=now,
        extra_info=extra_info,
    )


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        seconds = float(value.strip())
        return max(0.0, seconds)
    except ValueError:
        return None


class ClaudeCodeClient:
    """Stateful client for Claude Code OAuth usage with 429 backoff & cache preservation."""

    def __init__(
        self,
        credentials_path: Optional[Path] = None,
        initial_cache: Optional[ProviderUsage] = None,
    ) -> None:
        self._credentials_path = credentials_path
        self._last_good: Optional[ProviderUsage] = (
            initial_cache if (initial_cache and initial_cache.groups) else None
        )
        self._rate_limited_until: Optional[datetime] = None
        self._backoff_seconds: float = MIN_429_BACKOFF_SECONDS
        self._last_request_monotonic: Optional[float] = None

    def seed_cache(self, cached: Optional[ProviderUsage]) -> None:
        """Seed last known good usage from disk cache."""
        if cached and cached.groups:
            self._last_good = cached

    def _stale_fallback(
        self,
        error: str,
        rate_limited_until: Optional[datetime] = None,
    ) -> ProviderUsage:
        if self._last_good is not None:
            return ProviderUsage(
                provider_id="claude_code",
                display_name="Claude Code",
                subtitle=self._last_good.subtitle,
                groups=self._last_good.groups,
                fetched_at=self._last_good.fetched_at,
                error=error,
                stale=True,
                rate_limited_until=rate_limited_until,
                extra_info=self._last_good.extra_info,
            )
        return ProviderUsage(
            provider_id="claude_code",
            display_name="Claude Code",
            fetched_at=datetime.now(timezone.utc),
            error=error,
            rate_limited_until=rate_limited_until,
        )

    def fetch(self, force: bool = False, timeout: float = 15.0) -> ProviderUsage:
        """Fetch latest Claude Code usage, honoring rate-limit backoff and cooldowns."""
        now_utc = datetime.now(timezone.utc)
        now_mono = time.monotonic()

        if self._rate_limited_until is not None and now_utc < self._rate_limited_until:
            wait_s = int((self._rate_limited_until - now_utc).total_seconds())
            return self._stale_fallback(
                error=f"Rate-limited (429) — retrying in {max(1, wait_s)}s",
                rate_limited_until=self._rate_limited_until,
            )

        if (
            force
            and self._last_request_monotonic is not None
            and (now_mono - self._last_request_monotonic) < MIN_MANUAL_COOLDOWN_SECONDS
            and self._last_good is not None
        ):
            return self._last_good

        try:
            creds = load_claude_credentials(self._credentials_path)
        except (FileNotFoundError, ValueError) as exc:
            return self._stale_fallback(str(exc))

        if creds.is_expired():
            return self._stale_fallback(
                "Auth token expired — run `claude` to refresh login"
            )

        version = detect_claude_version()
        req = urllib.request.Request(
            USAGE_URL,
            headers={
                "Authorization": f"Bearer {creds.access_token}",
                "anthropic-beta": ANTHROPIC_BETA,
                "User-Agent": f"claude-code/{version}",
                "Content-Type": "application/json",
            },
            method="GET",
        )

        self._last_request_monotonic = now_mono
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                return self._stale_fallback(
                    "Auth expired (401) — run `claude` to refresh login"
                )
            if exc.code == 429:
                retry_after = _parse_retry_after(
                    exc.headers.get("Retry-After") if exc.headers else None
                )
                wait_seconds = max(
                    MIN_429_BACKOFF_SECONDS,
                    retry_after if retry_after is not None else self._backoff_seconds,
                )
                wait_seconds = min(MAX_429_BACKOFF_SECONDS, wait_seconds)
                self._rate_limited_until = now_utc + timedelta(seconds=wait_seconds)
                self._backoff_seconds = min(
                    MAX_429_BACKOFF_SECONDS,
                    max(MIN_429_BACKOFF_SECONDS, self._backoff_seconds * 2.0),
                )
                return self._stale_fallback(
                    error=f"Rate-limited (429) — backing off {int(wait_seconds)}s",
                    rate_limited_until=self._rate_limited_until,
                )
            return self._stale_fallback(f"Claude API HTTP {exc.code}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return self._stale_fallback(f"Network error: {exc}")

        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            return self._stale_fallback(f"Invalid JSON from Claude API: {exc}")

        usage = parse_claude_usage_json(
            payload,
            subscription_type=creds.subscription_type,
            fetched_at=datetime.now(timezone.utc),
        )
        self._last_good = usage
        self._rate_limited_until = None
        self._backoff_seconds = MIN_429_BACKOFF_SECONDS
        return usage
