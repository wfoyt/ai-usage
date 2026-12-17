"""CLI & tray entrypoint for `python3 -m usage_analyzer`."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from usage_analyzer import __version__
from usage_analyzer.formatting import format_cli_report
from usage_analyzer.models import UsageSnapshot
from usage_analyzer.providers.antigravity import fetch_antigravity_usage
from usage_analyzer.providers.claude_code import ClaudeCodeClient


def fetch_once() -> UsageSnapshot:
    """Fetch current usage from Antigravity and Claude Code once."""
    ag = fetch_antigravity_usage()
    cc = ClaudeCodeClient().fetch(force=True)
    return UsageSnapshot(
        antigravity=ag,
        claude_code=cc,
        updated_at=datetime.now(timezone.utc),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="usage-analyzer",
        description="KDE Plasma system tray monitor for Antigravity and Claude Code usage limits.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Fetch current usage once, print a formatted report, and exit.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Fetch current usage once, print normalized JSON, and exit.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Override tray auto-refresh interval in seconds (minimum 60).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.json:
        snapshot = fetch_once()
        print(json.dumps(snapshot.to_dict(), indent=2))
        return 0

    if args.once:
        snapshot = fetch_once()
        print(format_cli_report(snapshot))
        return 0

    from usage_analyzer.app import run_tray_app

    return run_tray_app(interval_override=args.interval)


if __name__ == "__main__":
    sys.exit(main())
