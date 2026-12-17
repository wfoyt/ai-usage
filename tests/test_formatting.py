"""Unit tests for formatting utilities."""

from datetime import datetime, timedelta, timezone
import unittest

from usage_analyzer.formatting import (
    format_countdown,
    format_local_reset,
    format_relative_age,
    format_reset_summary,
    parse_iso_datetime,
    render_bar,
    severity_for_remaining,
    status_dot,
)


class TestFormatting(unittest.TestCase):
    def test_parse_iso_datetime(self) -> None:
        dt_z = parse_iso_datetime("2026-12-17T23:43:17Z")
        self.assertIsNotNone(dt_z)
        self.assertEqual(dt_z.tzinfo, timezone.utc)
        self.assertEqual(dt_z.hour, 23)

        dt_offset = parse_iso_datetime("2026-12-17T23:40:00+00:00")
        self.assertIsNotNone(dt_offset)
        self.assertEqual(dt_offset.minute, 40)

        self.assertIsNone(parse_iso_datetime(None))
        self.assertIsNone(parse_iso_datetime(""))
        self.assertIsNone(parse_iso_datetime("not-a-date"))

    def test_format_countdown(self) -> None:
        now = datetime(2026, 12, 17, 21, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(format_countdown(None, now), "no active timer")
        self.assertEqual(
            format_countdown(now - timedelta(seconds=5), now),
            "resetting now",
        )
        self.assertEqual(
            format_countdown(now + timedelta(seconds=30), now),
            "<1m",
        )
        self.assertEqual(
            format_countdown(now + timedelta(minutes=15), now),
            "15m",
        )
        self.assertEqual(
            format_countdown(now + timedelta(hours=2, minutes=42), now),
            "2h 42m",
        )
        self.assertEqual(
            format_countdown(now + timedelta(hours=3), now),
            "3h",
        )
        self.assertEqual(
            format_countdown(now + timedelta(days=2, hours=5), now),
            "2d 5h",
        )
        self.assertEqual(
            format_countdown(now + timedelta(days=3), now),
            "3d",
        )

    def test_format_local_reset(self) -> None:
        self.assertEqual(format_local_reset(None), "—")
        local_tz = datetime.now().astimezone().tzinfo
        now_local = datetime(2026, 12, 17, 15, 0, tzinfo=local_tz)
        today_target = datetime(2026, 12, 17, 17, 43, tzinfo=local_tz)
        tomorrow_target = datetime(2026, 12, 18, 13, 54, tzinfo=local_tz)
        weekday_target = datetime(2026, 12, 20, 15, 10, tzinfo=local_tz)
        far_target = datetime(2026, 12, 28, 9, 5, tzinfo=local_tz)

        self.assertEqual(
            format_local_reset(today_target, now_local, compact_today=False),
            "Today 5:43 PM",
        )
        self.assertEqual(
            format_local_reset(today_target, now_local, compact_today=True),
            "5:43 PM",
        )
        self.assertEqual(
            format_local_reset(tomorrow_target, now_local),
            "Tomorrow 1:54 PM",
        )
        self.assertEqual(
            format_local_reset(weekday_target, now_local),
            "Sun 3:10 PM",
        )
        self.assertEqual(
            format_local_reset(far_target, now_local),
            "Dec 28, 9:05 AM",
        )

    def test_format_reset_summary(self) -> None:
        now = datetime(2026, 12, 17, 21, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(format_reset_summary(None, 100.0, now), "full")
        self.assertEqual(format_reset_summary(None, 75.0, now), "no reset timer")
        self.assertEqual(
            format_reset_summary(now - timedelta(seconds=1), 50.0, now),
            "resetting now",
        )
        summary = format_reset_summary(now + timedelta(hours=2, minutes=10), 50.0, now)
        self.assertTrue(summary.startswith("in 2h 10m ("))

    def test_render_bar_and_severity(self) -> None:
        self.assertEqual(render_bar(100.0, 10), "██████████")
        self.assertEqual(render_bar(0.0, 10), "░░░░░░░░░░")
        self.assertEqual(render_bar(50.0, 10), "█████░░░░░")
        self.assertEqual(severity_for_remaining(None), "unknown")
        self.assertEqual(severity_for_remaining(61.0), "ok")
        self.assertEqual(severity_for_remaining(40.0), "warn")
        self.assertEqual(severity_for_remaining(20.0), "warn")
        self.assertEqual(severity_for_remaining(18.6), "crit")
        self.assertEqual(status_dot(90.0), "🟢")
        self.assertEqual(status_dot(30.0), "🟡")
        self.assertEqual(status_dot(10.0), "🔴")
        self.assertEqual(status_dot(None), "⚪")

    def test_format_relative_age(self) -> None:
        now = datetime(2026, 12, 17, 21, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(format_relative_age(None, now), "never")
        self.assertEqual(format_relative_age(now - timedelta(seconds=10), now), "just now")
        self.assertEqual(format_relative_age(now - timedelta(minutes=5), now), "5m ago")
        self.assertEqual(format_relative_age(now - timedelta(hours=2), now), "2h ago")


if __name__ == "__main__":
    unittest.main()
