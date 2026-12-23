"""Exness metals swap rollover detection for UTC nanosecond timestamps.
Source: https://get.exness.help/hc/en-us/articles/360014709151-About-swap
XAU/metals: Monday-Friday 21:00 UTC US summer, 22:00 UTC US winter.
The schedule is NOT a swap-rate estimate and never implies zero swap across a rollover.
Official source notes holiday changes. This conservative detector flags
crossed standard rollover boundaries for a missing-rate fail-closed gate.
"""
from datetime import datetime, timedelta, timezone, time
from zoneinfo import ZoneInfo

UTC = timezone.utc
NY = ZoneInfo("America/New_York")

def crossed_metal_rollovers(entry_ns: int, exit_ns: int):
    start = datetime.fromtimestamp(int(entry_ns)/1e9, tz=UTC)
    end = datetime.fromtimestamp(int(exit_ns)/1e9, tz=UTC)
    if end < start:
        raise ValueError("EXIT_BEFORE_ENTRY")
    rollovers = []
    day = (start-timedelta(days=1)).date()
    last = (end+timedelta(days=1)).date()
    while day <= last:
        local = datetime.combine(day,time(17,0),tzinfo=NY)
        utc = local.astimezone(UTC)
        if day.weekday()<5 and start<utc<=end:
            rollovers.append(utc.isoformat())
        day += timedelta(days=1)
    return rollovers
