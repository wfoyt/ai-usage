"""Unit tests for Claude Code OAuth usage parsing and client behavior."""

from datetime import datetime, timedelta, timezone
import email.message
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from usage_analyzer.providers.claude_code import (
    ClaudeCodeClient,
    parse_claude_usage_json,
)

SAMPLE_CLAUDE_JSON = {
    "five_hour": {
        "utilization": 44.0,
        "utilization_precise": 43.8,
        "resets_at": "2026-12-17T23:40:00+00:00",
    },
    "seven_day": {
        "utilization": 82.0,
        "utilization_precise": 81.4,
        "resets_at": "2026-12-19T08:00:00+00:00",
    },
    "seven_day_opus": None,
    "seven_day_sonnet": None,
    "seven_day_breakdown": {
        "rows": [
            {"key": "claude_code", "display_name": "Claude Code", "percent": 100}
        ]
    },
}


class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestClaudeCodeProvider(unittest.TestCase):
    def test_parse_converts_used_to_remaining(self) -> None:
        usage = parse_claude_usage_json(SAMPLE_CLAUDE_JSON, subscription_type="pro")
        self.assertIsNone(usage.error)
        self.assertEqual(usage.subtitle, "Pro")
        self.assertEqual(len(usage.groups), 1)
        buckets = usage.groups[0].buckets
        self.assertEqual(len(buckets), 2)

        five_h, weekly = buckets
        self.assertEqual(five_h.window, "5h")
        self.assertAlmostEqual(five_h.remaining_percent, 56.2, places=2)
        self.assertAlmostEqual(five_h.used_percent, 43.8, places=2)
        self.assertIsNotNone(five_h.reset_time)

        self.assertEqual(weekly.window, "weekly")
        self.assertAlmostEqual(weekly.remaining_percent, 18.6, places=2)
        self.assertAlmostEqual(weekly.used_percent, 81.4, places=2)
        self.assertIn("Claude Code 100%", usage.extra_info or "")

    def test_parse_optional_model_caps_and_null_reset(self) -> None:
        payload = {
            "five_hour": {"utilization": 0.0, "resets_at": None},
            "seven_day": {"utilization": 25.0, "resets_at": "2026-12-20T08:00:00+00:00"},
            "seven_day_sonnet": {"utilization": 10.0, "resets_at": "2026-12-20T08:00:00+00:00"},
        }
        usage = parse_claude_usage_json(payload)
        buckets = usage.groups[0].buckets
        self.assertEqual(len(buckets), 3)
        self.assertEqual(buckets[0].remaining_percent, 100.0)
        self.assertIsNone(buckets[0].reset_time)
        self.assertEqual(buckets[2].label, "Sonnet 7d")
        self.assertEqual(buckets[2].remaining_percent, 90.0)

    def test_missing_credentials_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = ClaudeCodeClient(credentials_path=Path(tmp) / "missing.json")
            usage = client.fetch(force=True)
        self.assertIsNotNone(usage.error)
        self.assertIn("not found", usage.error)

    def test_expired_token_preserves_cached_buckets(self) -> None:
        cached = parse_claude_usage_json(SAMPLE_CLAUDE_JSON, subscription_type="pro")
        with tempfile.TemporaryDirectory() as tmp:
            cred_path = Path(tmp) / ".credentials.json"
            cred_path.write_text(
                json.dumps(
                    {
                        "claudeAiOauth": {
                            "accessToken": "tok-old",
                            "expiresAt": 1000,
                            "subscriptionType": "pro",
                        }
                    }
                ),
                encoding="utf-8",
            )
            client = ClaudeCodeClient(credentials_path=cred_path, initial_cache=cached)
            usage = client.fetch(force=True)
        self.assertTrue(usage.stale)
        self.assertIn("expired", usage.error or "")
        self.assertEqual(len(usage.all_buckets()), 2)

    def test_http_429_triggers_backoff_and_preserves_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cred_path = Path(tmp) / ".credentials.json"
            future_ms = int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp() * 1000)
            cred_path.write_text(
                json.dumps(
                    {
                        "claudeAiOauth": {
                            "accessToken": "tok-valid",
                            "expiresAt": future_ms,
                            "subscriptionType": "pro",
                        }
                    }
                ),
                encoding="utf-8",
            )
            client = ClaudeCodeClient(credentials_path=cred_path)

            with patch(
                "usage_analyzer.providers.claude_code.detect_claude_version",
                return_value="2.1.348",
            ), patch(
                "urllib.request.urlopen",
                return_value=_FakeResponse(json.dumps(SAMPLE_CLAUDE_JSON)),
            ):
                first = client.fetch(force=True)
            self.assertFalse(first.stale)
            self.assertAlmostEqual(first.all_buckets()[0].remaining_percent, 56.2, places=2)

            headers = email.message.Message()
            headers["Retry-After"] = "180"
            http_429 = urllib.error.HTTPError(
                url="https://api.anthropic.com/api/oauth/usage",
                code=429,
                msg="Too Many Requests",
                hdrs=headers,
                fp=io.BytesIO(b"{}"),
            )
            client._last_request_monotonic = None
            with patch(
                "usage_analyzer.providers.claude_code.detect_claude_version",
                return_value="2.1.348",
            ), patch("urllib.request.urlopen", side_effect=http_429):
                second = client.fetch(force=True)

            self.assertTrue(second.stale)
            self.assertIsNotNone(second.rate_limited_until)
            self.assertIn("429", second.error or "")
            self.assertEqual(len(second.all_buckets()), 2)

            # Subsequent immediate call should honor backoff without calling urlopen
            with patch("urllib.request.urlopen", side_effect=AssertionError("should not call")):
                third = client.fetch(force=True)
            self.assertTrue(third.stale)
            self.assertIn("429", third.error or "")

    def test_http_401_reports_auth_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cred_path = Path(tmp) / ".credentials.json"
            future_ms = int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp() * 1000)
            cred_path.write_text(
                json.dumps(
                    {
                        "claudeAiOauth": {
                            "accessToken": "tok-revoked",
                            "expiresAt": future_ms,
                            "subscriptionType": "pro",
                        }
                    }
                ),
                encoding="utf-8",
            )
            client = ClaudeCodeClient(credentials_path=cred_path)
            http_401 = urllib.error.HTTPError(
                url="https://api.anthropic.com/api/oauth/usage",
                code=401,
                msg="Unauthorized",
                hdrs=email.message.Message(),
                fp=io.BytesIO(b"{}"),
            )
            with patch(
                "usage_analyzer.providers.claude_code.detect_claude_version",
                return_value="2.1.348",
            ), patch("urllib.request.urlopen", side_effect=http_401):
                usage = client.fetch(force=True)
        self.assertIn("401", usage.error or "")


if __name__ == "__main__":
    unittest.main()
