# AI Usage Analyzer

A lightweight KDE Plasma system tray AppIndicator (`AyatanaAppIndicator3` + `GTK 3`) for CachyOS / Arch Linux that displays remaining quota and reset timers for **Antigravity** and **Claude Code** (both **5-hour** and **weekly** limits).

## Features

- **Dual-Gauge Tray Icon**: Dynamic SVG system tray icon showing remaining quota at a glance (left bar = Antigravity, right bar = Claude Code) color-coded green (`> 40%`), amber (`20–40%`), or red (`< 20%`).
- **Native KDE Plasma Menu**: Click the tray icon to see remaining percentages, Unicode progress bars, countdowns (`in 2h 42m`), and local reset times (`5:43 PM`, `Tomorrow 1:54 PM`, `Sat 2:00 AM`) for:
  - **Antigravity** (all model groups reported by `agy usage --json`, e.g. Gemini Models and Claude & GPT models, 5-hour & weekly)
  - **Claude Code** (5-hour & weekly limits, plus optional model-specific caps)
- **Details Window**: Click any quota row or **Open Details Window…** for a compact Breeze-friendly GTK3 window with full-width colored progress bars.
- **Auto-Refresh & Live Countdowns**: Background refresh every 5 minutes (configurable to 2m, 5m, 10m, or 15m), with countdown labels updated locally every 60 seconds and built-in HTTP 429 rate-limit backoff.
- **Autostart Toggle**: Enable or disable login autostart directly from the tray menu.
- **CLI Modes**: Run `usage-analyzer --once` for a terminal summary or `usage-analyzer --json` for machine-readable JSON.

## Requirements

Uses system Python 3 with standard Arch/CachyOS packages (no virtual environment or PyPI dependencies needed):

- `python`
- `python-gobject`
- `gtk3`
- `libayatana-appindicator`
- `agy` (Antigravity CLI, signed in)
- `claude` (Claude Code CLI, signed in via `~/.claude/.credentials.json`)

## Installation

```bash
./install.sh
```

To also enable automatic startup when logging into KDE Plasma:

```bash
./install.sh --autostart
```

To uninstall:

```bash
./install.sh --uninstall
```

## Usage

Start the system tray indicator:

```bash
usage-analyzer &
```

Or launch **AI Usage Analyzer** from the KDE Plasma Application Launcher.

Print usage once in the terminal:

```bash
usage-analyzer --once
usage-analyzer --json
```

## How Data Is Fetched

- **Antigravity**: Executes `agy usage --json` and reads `remaining_fraction` (`0.0–1.0`) and `reset_time` per model group and window (`5h`, `weekly`).
- **Claude Code**: Reads the local OAuth token fresh from `~/.claude/.credentials.json` (`claudeAiOauth.accessToken`) on each fetch and queries `https://api.anthropic.com/api/oauth/usage` with the required `anthropic-beta: oauth-2025-04-20` and `User-Agent: claude-code/<version>` headers, converting `utilization` (% used) to remaining %.
- Only sanitized usage snapshots are cached in `~/.cache/usage-analyzer/state.json` (`0600`); credentials are never written to cache or logs.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
