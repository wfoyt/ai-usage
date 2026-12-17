"""Antigravity usage fetcher using `agy usage --json`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from usage_analyzer.formatting import parse_iso_datetime
from usage_analyzer.models import ProviderGroup, ProviderUsage, QuotaBucket

_WINDOW_LABELS = {
    "5h": "5-Hour",
    "weekly": "Weekly",
}


def _bucket_sort_key(bucket: QuotaBucket) -> tuple[int, str]:
    order = {"5h": 0, "weekly": 1}
    return (order.get(bucket.window, 2), bucket.id)


def find_agy_binary() -> Optional[str]:
    """Locate the `agy` CLI binary across standard and user paths."""
    found = shutil.which("agy")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".local" / "bin" / "agy",
        home / ".gemini" / "antigravity-cli" / "bin" / "agy",
        Path("/usr/local/bin/agy"),
        Path("/usr/bin/agy"),
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def parse_antigravity_json(
    payload: dict[str, Any],
    fetched_at: Optional[datetime] = None,
) -> ProviderUsage:
    """Parse `agy usage --json` output into a normalized ProviderUsage."""
    now = fetched_at or datetime.now(timezone.utc)
    status = payload.get("status")
    if status != "SUCCESS":
        err_msg = payload.get("error") or payload.get("response") or f"agy returned status {status!r}"
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error=str(err_msg).strip(),
        )

    command_data = (payload.get("command") or {}).get("data") or {}
    raw_groups = command_data.get("groups")
    groups: list[ProviderGroup] = []

    if isinstance(raw_groups, list):
        for raw_group in raw_groups:
            group_name = str(raw_group.get("name") or "Models")
            group_desc = raw_group.get("description")
            buckets: list[QuotaBucket] = []
            for raw_bucket in raw_group.get("buckets") or []:
                window = str(raw_bucket.get("window") or "")
                label = _WINDOW_LABELS.get(window) or str(raw_bucket.get("name") or window or "Quota")
                frac = raw_bucket.get("remaining_fraction")
                if frac is None:
                    continue
                remaining_pct = max(0.0, min(100.0, float(frac) * 100.0))
                reset_time = parse_iso_datetime(raw_bucket.get("reset_time"))
                buckets.append(
                    QuotaBucket(
                        id=str(raw_bucket.get("id") or f"{group_name}-{window}"),
                        label=label,
                        window=window or "other",
                        remaining_percent=remaining_pct,
                        reset_time=reset_time,
                        description=raw_bucket.get("description"),
                    )
                )
            buckets.sort(key=_bucket_sort_key)
            if buckets:
                groups.append(
                    ProviderGroup(
                        name=group_name,
                        buckets=buckets,
                        description=group_desc,
                    )
                )

    extra_info: Optional[str] = None
    if not groups:
        summary = (payload.get("response") or command_data.get("description") or "").strip()
        if summary:
            extra_info = summary.splitlines()[0][:140]
        else:
            extra_info = "No quota buckets reported"

    return ProviderUsage(
        provider_id="antigravity",
        display_name="Antigravity",
        groups=groups,
        fetched_at=now,
        extra_info=extra_info,
    )


def fetch_antigravity_usage(timeout: float = 20.0) -> ProviderUsage:
    """Invoke `agy usage --json` and return parsed quota usage."""
    now = datetime.now(timezone.utc)
    agy_bin = find_agy_binary()
    if not agy_bin:
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error="`agy` CLI not found in PATH or ~/.local/bin",
        )

    env = os.environ.copy()
    local_bin = str(Path.home() / ".local" / "bin")
    path_parts = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    if local_bin not in path_parts:
        env["PATH"] = f"{local_bin}{os.pathsep}{env.get('PATH', '')}".strip(os.pathsep)

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error=f"`agy usage --json` timed out after {int(timeout)}s",
        )
    except OSError as exc:
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error=f"Failed to run `agy`: {exc}",
        )

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        first_line = detail.splitlines()[-1] if detail else f"exit code {proc.returncode}"
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error=f"`agy usage` failed: {first_line[:140]}",
        )

    raw_out = proc.stdout.strip()
    if not raw_out:
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error="`agy usage --json` returned empty output",
        )

    try:
        payload = json.loads(raw_out)
    except json.JSONDecodeError as exc:
        return ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            fetched_at=now,
            error=f"Invalid JSON from `agy usage`: {exc}",
        )

    return parse_antigravity_json(payload, fetched_at=now)
