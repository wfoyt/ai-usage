"""Optional GTK3 details window with color-coded progress bars and reset info."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from usage_analyzer.formatting import (  # noqa: E402
    format_countdown,
    format_local_reset,
    format_relative_age,
    severity_for_remaining,
)
from usage_analyzer.models import ProviderUsage, QuotaBucket, UsageSnapshot  # noqa: E402

_CSS = b"""
.ua-card {
    border-radius: 8px;
    padding: 10px 12px;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    background-color: alpha(@theme_fg_color, 0.03);
}
.ua-section-title {
    font-weight: 700;
    font-size: 1.05em;
}
.ua-group-title {
    font-weight: 600;
    font-size: 0.94em;
}
.ua-muted {
    opacity: 0.72;
    font-size: 0.88em;
}
.ua-error {
    color: #ef4444;
    font-size: 0.88em;
}
.ua-warn {
    color: #f59e0b;
    font-size: 0.88em;
}
progressbar trough {
    min-height: 10px;
    border-radius: 5px;
}
progressbar progress {
    min-height: 10px;
    border-radius: 5px;
}
progressbar.ua-ok progress {
    background-color: #22c55e;
    background-image: none;
}
progressbar.ua-warn progress {
    background-color: #f59e0b;
    background-image: none;
}
progressbar.ua-crit progress {
    background-color: #ef4444;
    background-image: none;
}
"""

_INTERVAL_OPTIONS = [
    (120, "2m"),
    (300, "5m"),
    (600, "10m"),
    (900, "15m"),
]


class UsageDetailsWindow(Gtk.Window):
    """Compact Breeze-friendly window displaying Antigravity & Claude Code limits."""

    def __init__(
        self,
        on_refresh: Callable[[], None],
        on_interval_changed: Callable[[int], None],
        initial_interval: int = 300,
    ) -> None:
        super().__init__(title="AI Usage Analyzer")
        self._on_refresh = on_refresh
        self._on_interval_changed = on_interval_changed
        self._updating_combo = False

        self.set_default_size(450, -1)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("usage-analyzer")
        self.connect("delete-event", self._on_delete_event)

        self._install_css()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(14)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        self.add(outer)

        self._content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.pack_start(self._content_box, True, True, 0)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        outer.pack_end(footer, False, False, 0)

        self._status_label = Gtk.Label(label="Loading…")
        self._status_label.set_xalign(0.0)
        self._status_label.get_style_context().add_class("ua-muted")
        footer.pack_start(self._status_label, True, True, 0)

        interval_label = Gtk.Label(label="Refresh:")
        interval_label.get_style_context().add_class("ua-muted")
        footer.pack_start(interval_label, False, False, 0)

        self._interval_combo = Gtk.ComboBoxText()
        for secs, label in _INTERVAL_OPTIONS:
            self._interval_combo.append(str(secs), label)
        self.set_interval_selection(initial_interval)
        self._interval_combo.connect("changed", self._on_combo_changed)
        footer.pack_start(self._interval_combo, False, False, 0)

        self._refresh_btn = Gtk.Button(label="Refresh")
        self._refresh_btn.connect("clicked", lambda _b: self._on_refresh())
        footer.pack_start(self._refresh_btn, False, False, 0)

        close_btn = Gtk.Button(label="Close")
        close_btn.connect("clicked", lambda _b: self.hide())
        footer.pack_start(close_btn, False, False, 0)

        outer.show_all()

    @staticmethod
    def _install_css() -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _on_delete_event(self, _widget: Gtk.Widget, _event: Gdk.Event) -> bool:
        self.hide()
        return True

    def _on_combo_changed(self, combo: Gtk.ComboBoxText) -> None:
        if self._updating_combo:
            return
        active_id = combo.get_active_id()
        if active_id is not None:
            self._on_interval_changed(int(active_id))

    def set_interval_selection(self, seconds: int) -> None:
        """Select matching refresh interval in the combo box."""
        self._updating_combo = True
        try:
            if not self._interval_combo.set_active_id(str(seconds)):
                self._interval_combo.set_active_id("300")
        finally:
            self._updating_combo = False

    def set_refreshing(self, refreshing: bool) -> None:
        """Update Refresh button sensitivity/label during fetch."""
        self._refresh_btn.set_sensitive(not refreshing)
        self._refresh_btn.set_label("Refreshing…" if refreshing else "Refresh")

    def update(self, snapshot: UsageSnapshot) -> None:
        """Rebuild card widgets from the latest UsageSnapshot."""
        now = datetime.now(timezone.utc)
        for child in list(self._content_box.get_children()):
            self._content_box.remove(child)
            child.destroy()

        self._content_box.pack_start(
            self._build_provider_card(snapshot.antigravity, now),
            False,
            False,
            0,
        )
        self._content_box.pack_start(
            self._build_provider_card(snapshot.claude_code, now),
            False,
            False,
            0,
        )
        self._content_box.show_all()

        age = format_relative_age(snapshot.updated_at, now)
        self._status_label.set_text(f"Updated {age}")

    def _build_provider_card(self, provider: ProviderUsage, now: datetime) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("ua-card")

        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = provider.display_name
        if provider.subtitle:
            title = f"{title} ({provider.subtitle})"
        title_lbl = Gtk.Label(label=title)
        title_lbl.set_xalign(0.0)
        title_lbl.get_style_context().add_class("ua-section-title")
        header_row.pack_start(title_lbl, True, True, 0)

        if provider.fetched_at is not None:
            age_text = format_relative_age(provider.fetched_at, now)
            if provider.stale:
                age_text = f"cached · {age_text}"
            age_lbl = Gtk.Label(label=age_text)
            age_lbl.get_style_context().add_class("ua-muted")
            header_row.pack_end(age_lbl, False, False, 0)

        card.pack_start(header_row, False, False, 0)

        if provider.error:
            err_lbl = Gtk.Label(label=provider.error)
            err_lbl.set_xalign(0.0)
            err_lbl.set_line_wrap(True)
            err_lbl.set_max_width_chars(56)
            err_cls = "ua-warn" if provider.stale else "ua-error"
            err_lbl.get_style_context().add_class(err_cls)
            card.pack_start(err_lbl, False, False, 0)

        if not provider.groups:
            if not provider.error:
                empty_lbl = Gtk.Label(label=provider.extra_info or "No active quota data")
                empty_lbl.set_xalign(0.0)
                empty_lbl.set_line_wrap(True)
                empty_lbl.get_style_context().add_class("ua-muted")
                card.pack_start(empty_lbl, False, False, 0)
            return card

        show_group_names = len(provider.groups) > 1 or (
            len(provider.groups) == 1 and provider.groups[0].name != provider.display_name
        )
        for group in provider.groups:
            if show_group_names:
                grp_lbl = Gtk.Label(label=group.name)
                grp_lbl.set_xalign(0.0)
                grp_lbl.get_style_context().add_class("ua-group-title")
                if group.description:
                    grp_lbl.set_tooltip_text(group.description)
                card.pack_start(grp_lbl, False, False, 0)

            for bucket in group.buckets:
                card.pack_start(self._build_bucket_row(bucket, now), False, False, 0)

        if provider.extra_info:
            info_lbl = Gtk.Label(label=provider.extra_info)
            info_lbl.set_xalign(0.0)
            info_lbl.set_line_wrap(True)
            info_lbl.get_style_context().add_class("ua-muted")
            card.pack_start(info_lbl, False, False, 0)

        return card

    @staticmethod
    def _build_bucket_row(bucket: QuotaBucket, now: datetime) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_lbl = Gtk.Label(label=bucket.label)
        name_lbl.set_xalign(0.0)
        top.pack_start(name_lbl, True, True, 0)

        pct_text = f"{bucket.remaining_percent:.0f}% left ({bucket.used_percent:.0f}% used)"
        pct_lbl = Gtk.Label(label=pct_text)
        pct_lbl.set_xalign(1.0)
        top.pack_end(pct_lbl, False, False, 0)
        box.pack_start(top, False, False, 0)

        bar = Gtk.ProgressBar()
        bar.set_fraction(max(0.0, min(1.0, bucket.remaining_percent / 100.0)))
        sev = severity_for_remaining(bucket.remaining_percent)
        if sev in ("ok", "warn", "crit"):
            bar.get_style_context().add_class(f"ua-{sev}")
        box.pack_start(bar, False, False, 0)

        if bucket.reset_time is not None:
            countdown = format_countdown(bucket.reset_time, now)
            local_at = format_local_reset(bucket.reset_time, now, compact_today=False)
            reset_str = f"Resets in {countdown} · {local_at}"
        elif bucket.remaining_percent >= 99.9:
            reset_str = "Full · no active reset timer"
        else:
            reset_str = "No active reset timer"

        reset_lbl = Gtk.Label(label=reset_str)
        reset_lbl.set_xalign(0.0)
        reset_lbl.get_style_context().add_class("ua-muted")
        box.pack_start(reset_lbl, False, False, 0)

        return box
