"""Conservative, dated XAU/USD holiday-hour reconciliation for existing research data.

Reconcile an absent hour only when a provider-published, instrument-specific
market-hours rule says trading is closed. Never manufacture QuoteTicks.
Dukascopy XAU/USD summer US-national-holiday break: 17:00-21:00 UTC.
Juneteenth 2026 was Friday 2026-06-19.
Sources:
https://www.dukascopy.com/swiss/english/forex/forex-trading-accounts/link/
https://www.dukascopy.com/swiss/english/about/ournews/?page=2
"""
from __future__ import annotations

import datetime as dt

POLICY_ID = "DUKASCOPY_XAUUSD_US_HOLIDAY_SUMMER_JUNETEENTH_2026"
PROVIDER_RULE = "https://www.dukascopy.com/swiss/english/forex/forex-trading-accounts/link/"
DATED_NOTICE = "https://www.dukascopy.com/swiss/english/about/ournews/?page=2"
CLOSED_HOURS_UTC = frozenset(
    f"2026-06-19T{hour:02d}:00:00+00:00" for hour in (17, 18, 19, 20)
)


def is_authoritatively_closed(hour_iso: str, *, status: str, ticks: int) -> bool:
    if hour_iso not in CLOSED_HOURS_UTC:
        return False
    stamp = dt.datetime.fromisoformat(hour_iso)
    if stamp.utcoffset() != dt.timedelta(0):
        return False
    if status != "UNVERIFIED_OPEN_HOUR_EMPTY" or ticks != 0:
        raise ValueError("OFFICIAL_CLOSED_HOUR_CONFLICTS_WITH_QUOTES:" + hour_iso)
    return True
