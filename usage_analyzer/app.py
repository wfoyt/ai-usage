"""KDE Plasma AyatanaAppIndicator3 tray application."""

from __future__ import annotations

import fcntl
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3, GLib, Gtk  # noqa: E402

from usage_analyzer.autostart import is_autostart_enabled, set_autostart  # noqa: E402
from usage_analyzer.cache import (  # noqa: E402
    AppConfig,
    get_tray_icon_dir,
    load_config,
    load_snapshot,
    save_config,
    save_snapshot,
)
from usage_analyzer.details_window import UsageDetailsWindow  # noqa: E402
from usage_analyzer.formatting import (  # noqa: E402
    format_bucket_menu_line,
    format_interval_label,
    format_relative_age,
)
from usage_analyzer.icons import ensure_tray_icon  # noqa: E402
from usage_analyzer.models import ProviderUsage, UsageSnapshot  # noqa: E402
from usage_analyzer.providers.antigravity import fetch_antigravity_usage  # noqa: E402
from usage_analyzer.providers.claude_code import ClaudeCodeClient  # noqa: E402

_INTERVAL_CHOICES = [
    (120, "2 min"),
    (300, "5 min"),
    (600, "10 min"),
    (900, "15 min"),
]


class SingleInstanceLock:
    """Advisory flock ensuring only one tray instance runs per user session."""

    def __init__(self) -> None:
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
        if runtime_dir and Path(runtime_dir).is_dir():
            self.path = Path(runtime_dir) / "usage-analyzer.lock"
        else:
            self.path = Path(f"/tmp/usage-analyzer-{os.getuid()}.lock")
        self._fp = None

    def acquire(self) -> bool:
        self._fp = open(self.path, "w", encoding="utf-8")
        try:
            fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fp.write(f"{os.getpid()}\n")
            self._fp.flush()
            return True
        except BlockingIOError:
            self._fp.close()
            self._fp = None
            return False

    def release(self) -> None:
        if self._fp is not None:
            try:
                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
                self._fp.close()
            except OSError:
                pass
            self._fp = None


def _empty_snapshot() -> UsageSnapshot:
    now = datetime.now(timezone.utc)
    return UsageSnapshot(
        antigravity=ProviderUsage(
            provider_id="antigravity",
            display_name="Antigravity",
            extra_info="Loading…",
        ),
        claude_code=ProviderUsage(
            provider_id="claude_code",
            display_name="Claude Code",
            extra_info="Loading…",
        ),
        updated_at=now,
    )


class UsageIndicatorApp:
    """System tray AppIndicator monitoring Antigravity and Claude Code limits."""

    def __init__(self, interval_override: Optional[int] = None) -> None:
        self._config: AppConfig = load_config()
        if interval_override is not None:
            self._config.refresh_interval_seconds = max(60, int(interval_override))

        self._icon_dir = get_tray_icon_dir()
        cached = load_snapshot()
        self._snapshot: UsageSnapshot = cached if cached is not None else _empty_snapshot()

        self._claude_client = ClaudeCodeClient(
            initial_cache=cached.claude_code if cached else None
        )
        self._fetch_lock = threading.Lock()
        self._fetching = False
        self._poll_source_id: Optional[int] = None
        self._tick_source_id: Optional[int] = None
        self._details_window: Optional[UsageDetailsWindow] = None
        self._reset_triggered_ids: set[str] = set()

        initial_icon = ensure_tray_icon(
            self._snapshot.antigravity.min_remaining_percent(),
            self._snapshot.claude_code.min_remaining_percent(),
            self._icon_dir,
        )
        self._indicator = AyatanaAppIndicator3.Indicator.new_with_path(
            "usage-analyzer",
            initial_icon,
            AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS,
            str(self._icon_dir),
        )
        self._indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)

        self._update_tray_visuals()
        self._rebuild_menu()

        self._tick_source_id = GLib.timeout_add_seconds(60, self._on_tick)
        self._schedule_poll_timer()
        self.trigger_refresh(force=False)

    def _schedule_poll_timer(self) -> None:
        if self._poll_source_id is not None:
            GLib.source_remove(self._poll_source_id)
            self._poll_source_id = None
        interval = self._config.clamped_interval()
        self._poll_source_id = GLib.timeout_add_seconds(interval, self._on_poll)

    def _on_poll(self) -> bool:
        self.trigger_refresh(force=False)
        return True

    def _on_tick(self) -> bool:
        """Refresh relative countdowns locally every 60s without API calls."""
        now = datetime.now(timezone.utc)
        crossed_reset = False
        for provider in (self._snapshot.antigravity, self._snapshot.claude_code):
            for bucket in provider.all_buckets():
                if (
                    bucket.reset_time is not None
                    and bucket.reset_time <= now
                    and bucket.id not in self._reset_triggered_ids
                ):
                    self._reset_triggered_ids.add(bucket.id)
                    crossed_reset = True

        self._rebuild_menu()
        if self._details_window is not None and self._details_window.get_visible():
            self._details_window.update(self._snapshot)

        if crossed_reset:
            self.trigger_refresh(force=False)
        return True

    def trigger_refresh(self, force: bool = True) -> None:
        """Start a non-blocking background fetch if one is not already running."""
        with self._fetch_lock:
            if self._fetching:
                return
            self._fetching = True

        if self._details_window is not None:
            self._details_window.set_refreshing(True)
        self._rebuild_menu()

        thread = threading.Thread(
            target=self._fetch_worker,
            args=(force,),
            daemon=True,
        )
        thread.start()

    def _fetch_worker(self, force: bool) -> None:
        ag_usage = fetch_antigravity_usage()
        # Preserve previous Antigravity buckets if a transient CLI failure happens
        if ag_usage.error and not ag_usage.groups and self._snapshot.antigravity.groups:
            prev = self._snapshot.antigravity
            ag_usage = ProviderUsage(
                provider_id="antigravity",
                display_name="Antigravity",
                subtitle=prev.subtitle,
                groups=prev.groups,
                fetched_at=prev.fetched_at,
                error=ag_usage.error,
                stale=True,
                extra_info=prev.extra_info,
            )

        cc_usage = self._claude_client.fetch(force=force)
        snapshot = UsageSnapshot(
            antigravity=ag_usage,
            claude_code=cc_usage,
            updated_at=datetime.now(timezone.utc),
        )
        try:
            save_snapshot(snapshot)
        except OSError:
            pass

        GLib.idle_add(self._apply_snapshot, snapshot)

    def _apply_snapshot(self, snapshot: UsageSnapshot) -> bool:
        with self._fetch_lock:
            self._fetching = False

        self._snapshot = snapshot
        self._reset_triggered_ids.clear()
        self._update_tray_visuals()
        self._rebuild_menu()

        if self._details_window is not None:
            self._details_window.set_refreshing(False)
            if self._details_window.get_visible():
                self._details_window.update(self._snapshot)
        return False

    def _update_tray_visuals(self) -> None:
        ag_min = self._snapshot.antigravity.min_remaining_percent()
        cc_min = self._snapshot.claude_code.min_remaining_percent()
        icon_name = ensure_tray_icon(ag_min, cc_min, self._icon_dir)
        self._indicator.set_icon_full(icon_name, "AI Usage Analyzer")

        ag_txt = f"{round(ag_min)}%" if ag_min is not None else "?"
        cc_txt = f"{round(cc_min)}%" if cc_min is not None else "?"
        self._indicator.set_title(f"AI Usage — AG: {ag_txt} | Claude: {cc_txt}")

    def _rebuild_menu(self) -> None:
        """Build a plain-UTF8 Gtk.Menu compatible with KDE StatusNotifierItem."""
        now = datetime.now(timezone.utc)
        menu = Gtk.Menu()

        self._append_provider_section(menu, self._snapshot.antigravity, now)
        menu.append(Gtk.SeparatorMenuItem())
        self._append_provider_section(menu, self._snapshot.claude_code, now)
        menu.append(Gtk.SeparatorMenuItem())

        age_text = format_relative_age(self._snapshot.updated_at, now)
        interval_lbl = format_interval_label(self._config.clamped_interval())
        status_text = (
            f"Refreshing… · Refresh: {interval_lbl}"
            if self._fetching
            else f"Updated {age_text} · Refresh: {interval_lbl}"
        )
        status_item = Gtk.MenuItem(label=status_text)
        status_item.set_sensitive(False)
        menu.append(status_item)

        refresh_item = Gtk.MenuItem(label="↻ Refresh Now")
        refresh_item.set_sensitive(not self._fetching)
        refresh_item.connect("activate", lambda _item: self.trigger_refresh(force=True))
        menu.append(refresh_item)

        details_item = Gtk.MenuItem(label="Open Details Window…")
        details_item.connect("activate", lambda _item: self.show_details_window())
        menu.append(details_item)

        menu.append(self._build_interval_submenu())

        autostart_item = Gtk.CheckMenuItem(label="Autostart on Login")
        autostart_item.set_active(is_autostart_enabled())
        autostart_item.connect("toggled", self._on_autostart_toggled)
        menu.append(autostart_item)

        menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda _item: self.quit())
        menu.append(quit_item)

        menu.show_all()
        self._indicator.set_menu(menu)

    def _append_provider_section(
        self,
        menu: Gtk.Menu,
        provider: ProviderUsage,
        now: datetime,
    ) -> None:
        header_parts = [provider.display_name]
        if provider.subtitle:
            header_parts.append(f"({provider.subtitle})")
        if provider.stale:
            header_parts.append("[cached]")
        header = Gtk.MenuItem(label=" ".join(header_parts))
        header.set_sensitive(False)
        menu.append(header)

        if provider.error:
            err_item = Gtk.MenuItem(label=f"  ⚠ {provider.error}")
            err_item.set_sensitive(False)
            menu.append(err_item)

        if not provider.groups:
            if not provider.error:
                info_item = Gtk.MenuItem(
                    label=f"  {provider.extra_info or 'No active quota data'}"
                )
                info_item.set_sensitive(False)
                menu.append(info_item)
            return

        show_group_names = len(provider.groups) > 1 or (
            len(provider.groups) == 1 and provider.groups[0].name != provider.display_name
        )
        for group in provider.groups:
            if show_group_names:
                grp_item = Gtk.MenuItem(label=f"  {group.name}")
                grp_item.set_sensitive(False)
                menu.append(grp_item)

            indent = "    " if show_group_names else "  "
            for bucket in group.buckets:
                line = format_bucket_menu_line(bucket, now=now, indent=indent)
                item = Gtk.MenuItem(label=line)
                item.connect("activate", lambda _i: self.show_details_window())
                menu.append(item)

    def _build_interval_submenu(self) -> Gtk.MenuItem:
        parent = Gtk.MenuItem(label="Refresh Interval")
        submenu = Gtk.Menu()
        current = self._config.clamped_interval()
        group_leader: Optional[Gtk.RadioMenuItem] = None

        for secs, label in _INTERVAL_CHOICES:
            item = Gtk.RadioMenuItem.new_with_label(
                group_leader.get_group() if group_leader else [],
                label,
            )
            if group_leader is None:
                group_leader = item
            if secs == current:
                item.set_active(True)
            item.connect("toggled", self._on_interval_radio_toggled, secs)
            submenu.append(item)

        parent.set_submenu(submenu)
        return parent

    def _on_interval_radio_toggled(
        self,
        item: Gtk.RadioMenuItem,
        seconds: int,
    ) -> None:
        if item.get_active() and seconds != self._config.clamped_interval():
            self.set_refresh_interval(seconds)

    def set_refresh_interval(self, seconds: int) -> None:
        """Persist new refresh interval and reset the background poll timer."""
        self._config.refresh_interval_seconds = max(60, int(seconds))
        try:
            save_config(self._config)
        except OSError:
            pass
        self._schedule_poll_timer()
        self._rebuild_menu()
        if self._details_window is not None:
            self._details_window.set_interval_selection(self._config.clamped_interval())

    @staticmethod
    def _on_autostart_toggled(item: Gtk.CheckMenuItem) -> None:
        set_autostart(item.get_active())

    def show_details_window(self) -> None:
        """Show and raise the GTK3 Details Window."""
        if self._details_window is None:
            self._details_window = UsageDetailsWindow(
                on_refresh=lambda: self.trigger_refresh(force=True),
                on_interval_changed=self.set_refresh_interval,
                initial_interval=self._config.clamped_interval(),
            )
        self._details_window.set_refreshing(self._fetching)
        self._details_window.set_interval_selection(self._config.clamped_interval())
        self._details_window.update(self._snapshot)
        self._details_window.show_all()
        self._details_window.present()

    def quit(self) -> None:
        """Cleanly exit the GTK main loop."""
        if self._poll_source_id is not None:
            GLib.source_remove(self._poll_source_id)
            self._poll_source_id = None
        if self._tick_source_id is not None:
            GLib.source_remove(self._tick_source_id)
            self._tick_source_id = None
        Gtk.main_quit()


def run_tray_app(interval_override: Optional[int] = None) -> int:
    """Launch the single-instance GTK/AppIndicator main loop."""
    lock = SingleInstanceLock()
    if not lock.acquire():
        print("usage-analyzer is already running.", file=sys.stderr)
        return 0

    try:
        app = UsageIndicatorApp(interval_override=interval_override)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: app.quit() or True)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: app.quit() or True)
        Gtk.main()
    finally:
        lock.release()
    return 0
