"""Exact-instrument holiday exclusion regressions; absence is never proof of closure."""
import unittest
from quantis_holiday_hour_reconciliation import (
    CLOSED_HOURS_UTC, is_authoritatively_closed, PROVIDER_RULE, DATED_NOTICE
)


class TestDukascopyHolidayReconciliation(unittest.TestCase):
    def test_only_four_juneteenth_hours_may_be_closed(self):
        self.assertEqual(len(CLOSED_HOURS_UTC), 4)
        for h in CLOSED_HOURS_UTC:
            self.assertTrue(is_authoritatively_closed(h, status="UNVERIFIED_OPEN_HOUR_EMPTY", ticks=0))
        for h in ("2026-06-19T16:00:00+00:00", "2026-06-19T21:00:00+00:00",
                  "2026-04-03T17:00:00+00:00", "2026-05-25T19:00:00+00:00"):
            self.assertFalse(is_authoritatively_closed(h, status="UNVERIFIED_OPEN_HOUR_EMPTY", ticks=0))

    def test_closed_hours_never_override_actual_quotes(self):
        h = "2026-06-19T18:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "OFFICIAL_CLOSED_HOUR_CONFLICTS_WITH_QUOTES"):
            is_authoritatively_closed(h, status="MIRROR_QUOTE", ticks=1)
        with self.assertRaisesRegex(ValueError, "OFFICIAL_CLOSED_HOUR_CONFLICTS_WITH_QUOTES"):
            is_authoritatively_closed(h, status="UNVERIFIED_OPEN_HOUR_EMPTY", ticks=7)

    def test_provider_evidence_is_explicit(self):
        self.assertIn("dukascopy.com", PROVIDER_RULE)
        self.assertIn("dukascopy.com", DATED_NOTICE)


if __name__ == "__main__":
    unittest.main()
