"""Unit tests for dynamic SVG tray icons and atomic cache persistence."""

from datetime import datetime, timezone
from pathlib import Path
import stat
import tempfile
import unittest

from usage_analyzer.cache import load_snapshot, save_snapshot
from usage_analyzer.icons import ensure_tray_icon
from usage_analyzer.models import ProviderGroup, ProviderUsage, QuotaBucket, UsageSnapshot


class TestIconsAndCache(unittest.TestCase):
    def test_ensure_tray_icon_quantizes_and_colors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            icon_dir = Path(tmp)
            name = ensure_tray_icon(61.0, 18.6, icon_dir)
            self.assertEqual(name, "ua-dual-6o-2c")
            svg_path = icon_dir / f"{name}.svg"
            self.assertTrue(svg_path.is_file())
            content = svg_path.read_text(encoding="utf-8")
            self.assertIn("<svg", content)
            self.assertIn("#22c55e", content)  # ok (>40%)
            self.assertIn("#ef4444", content)  # crit (<20%)

            warn_name = ensure_tray_icon(30.0, None, icon_dir)
            self.assertEqual(warn_name, "ua-dual-3w-x")
            warn_svg = (icon_dir / f"{warn_name}.svg").read_text(encoding="utf-8")
            self.assertIn("#f59e0b", warn_svg)  # warn (20..40%)
            self.assertIn("#94a3b8", warn_svg)  # unknown

    def test_cache_roundtrip_and_permissions(self) -> None:
        now = datetime(2026, 12, 17, 21, 5, 0, tzinfo=timezone.utc)
        reset = datetime(2026, 12, 17, 23, 40, 0, tzinfo=timezone.utc)
        snap = UsageSnapshot(
            antigravity=ProviderUsage(
                provider_id="antigravity",
                display_name="Antigravity",
                groups=[
                    ProviderGroup(
                        name="Gemini Models",
                        buckets=[
                            QuotaBucket(
                                id="gemini-5h",
                                label="5-Hour",
                                window="5h",
                                remaining_percent=93.4,
                                reset_time=reset,
                            )
                        ],
                    )
                ],
                fetched_at=now,
            ),
            claude_code=ProviderUsage(
                provider_id="claude_code",
                display_name="Claude Code",
                subtitle="Pro",
                groups=[
                    ProviderGroup(
                        name="Claude Code",
                        buckets=[
                            QuotaBucket(
                                id="claude-5h",
                                label="5-Hour",
                                window="5h",
                                remaining_percent=56.2,
                                reset_time=reset,
                            )
                        ],
                    )
                ],
                fetched_at=now,
            ),
            updated_at=now,
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            save_snapshot(snap, path=state_path)
            mode = stat.S_IMODE(state_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            loaded = load_snapshot(path=state_path)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.updated_at, now)
            self.assertAlmostEqual(
                loaded.claude_code.all_buckets()[0].remaining_percent,
                56.2,
                places=2,
            )
            self.assertEqual(loaded.antigravity.all_buckets()[0].reset_time, reset)


if __name__ == "__main__":
    unittest.main()
