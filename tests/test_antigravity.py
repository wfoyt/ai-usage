"""Unit tests for Antigravity usage parsing and fetching."""

import unittest
from unittest.mock import patch

from usage_analyzer.providers.antigravity import (
    fetch_antigravity_usage,
    parse_antigravity_json,
)

SAMPLE_AGY_JSON = {
    "conversation_id": "",
    "status": "SUCCESS",
    "response": "ok",
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "description": "Gemini 4 Neon, Gemini 4 Carbon",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 0.6103426218032837,
                            "reset_time": "2026-12-18T19:54:20Z",
                        },
                        {
                            "id": "gemini-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 0.9340264201164246,
                            "reset_time": "2026-12-17T23:43:17Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [
                        {
                            "id": "3p-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 0.5,
                            "reset_time": "2026-12-20T21:10:03Z",
                        },
                        {
                            "id": "3p-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 1,
                        },
                    ],
                },
            ]
        },
    },
}


class TestAntigravityProvider(unittest.TestCase):
    def test_parse_verified_fixture_orders_5h_before_weekly(self) -> None:
        usage = parse_antigravity_json(SAMPLE_AGY_JSON)
        self.assertIsNone(usage.error)
        self.assertEqual(len(usage.groups), 2)

        gemini = usage.groups[0]
        self.assertEqual(gemini.name, "Gemini Models")
        self.assertEqual([b.window for b in gemini.buckets], ["5h", "weekly"])
        self.assertAlmostEqual(gemini.buckets[0].remaining_percent, 93.402642, places=4)
        self.assertEqual(gemini.buckets[0].label, "5-Hour")
        self.assertIsNotNone(gemini.buckets[0].reset_time)
        self.assertAlmostEqual(gemini.buckets[1].remaining_percent, 61.034262, places=4)
        self.assertEqual(gemini.buckets[1].label, "Weekly")

        third_party = usage.groups[1]
        self.assertEqual([b.window for b in third_party.buckets], ["5h", "weekly"])
        self.assertEqual(third_party.buckets[0].remaining_percent, 100.0)
        self.assertIsNone(third_party.buckets[0].reset_time)
        self.assertEqual(third_party.buckets[1].remaining_percent, 50.0)

        self.assertAlmostEqual(usage.min_remaining_percent(), 50.0, places=4)

    def test_parse_error_status(self) -> None:
        usage = parse_antigravity_json({"status": "ERROR", "error": "not signed in"})
        self.assertIsNotNone(usage.error)
        self.assertIn("not signed in", usage.error)
        self.assertEqual(usage.groups, [])

    def test_missing_binary(self) -> None:
        with patch(
            "usage_analyzer.providers.antigravity.find_agy_binary",
            return_value=None,
        ):
            usage = fetch_antigravity_usage()
        self.assertIsNotNone(usage.error)
        self.assertIn("not found", usage.error)


if __name__ == "__main__":
    unittest.main()
