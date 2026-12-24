import unittest
from datetime import timezone

from astro_ai.ephemeris import _parse_to_utc


class TestGlobalTimezoneDSTBoundaries(unittest.TestCase):
    def test_ambiguous_local_time_requires_explicit_fold(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            _parse_to_utc("2024-11-03", "01:30", "America/New_York", None)

    def test_ambiguous_local_time_fold_selects_distinct_instants(self):
        first = _parse_to_utc("2024-11-03", "01:30", "America/New_York", 0)
        second = _parse_to_utc("2024-11-03", "01:30", "America/New_York", 1)

        self.assertEqual(first.tzinfo, timezone.utc)
        self.assertEqual(second.tzinfo, timezone.utc)
        self.assertEqual((second - first).total_seconds(), 3600)

    def test_nonexistent_local_time_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            _parse_to_utc("2024-03-10", "02:30", "America/New_York", None)

    def test_ordinary_local_time_resolves_consistently(self):
        resolved = _parse_to_utc("2024-06-15", "09:15", "Asia/Kolkata", None)
        self.assertEqual(resolved.isoformat(), "2024-06-15T03:45:00+00:00")


if __name__ == "__main__":
    unittest.main()
