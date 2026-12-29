"""Preflight EXISTING Nautilus Raw Bid/Ask artifacts, without running any BT.

Reports observed days and the maximum number of UTC dates with no unresolved
hours. Completeness of mirror receipts is NOT independent primary-source or
market-calendar certification; this process never approves production data.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

from verify_master_catalog import verify
from quantis_holiday_hour_reconciliation import is_authoritatively_closed, POLICY_ID, PROVIDER_RULE, DATED_NOTICE

VALID = {"MIRROR_QUOTE", "SCHEDULED_CLOSED"}
PARTS = "abcd"


def report_catalog(root: Path, source_run: int, min_days: int = 89):
    if not 1 <= min_days <= 366:
        raise ValueError("BAD_MIN_DAYS")
    verified = verify(root, version=4, source_run=source_run)
    days = defaultdict(lambda: {"hours": 0, "unverified": [], "raw_quotes": 0})
    unresolved = []
    dated_holiday_closed_hours = []
    for part in PARTS:
        man = json.loads((root / f"xauusd-mirror-v4-{part}" / "catalog_manifest.json").read_text())
        hours = man["stats"]["XAUUSD"]["hourly_coverage"]
        for h in hours:
            date = dt.datetime.fromisoformat(h["hour"]).date().isoformat()
            entry = days[date]
            entry["hours"] += 1
            status = h["status"]
            if status not in VALID:
                if is_authoritatively_closed(h["hour"], status=status, ticks=int(h["ticks"])):
                    dated_holiday_closed_hours.append(h["hour"])
                else:
                    entry["unverified"].append(h["hour"])
                    unresolved.append(h["hour"])
            if status == "MIRROR_QUOTE":
                entry["raw_quotes"] += int(h["ticks"])
    complete_observed_days = [
        day for day, x in sorted(days.items())
        if x["hours"] == 24 and not x["unverified"] and x["raw_quotes"] > 0
    ]
    # Count UTC Monday-Friday candidates separately. Sunday partial sessions
    # cannot be counted as an additional trading day without an authenticated
    # market-session calendar. These remain preflight counts, not certification.
    complete_weekdays = [day for day in complete_observed_days
                         if dt.date.fromisoformat(day).weekday() < 5]
    # A UTC day with a quote is not automatically a broker trading *session*.
    # Distinct daily UTC dates are used only as a conservative diagnostic.
    result = {
        "schema": "quantis-existing-nautilus-catalog-preflight/1",
        "source_run": source_run,
        "source_type": "SECONDARY_PINNED_MIRROR",
        "research_catalog_total_ticks": verified["total_ticks"],
        "research_observed_utc_days": verified["sum_utc_days_present"],
        "fully_observed_utc_dates": len(complete_observed_days),
        "complete_candidate_weekdays": len(complete_weekdays),
        "complete_candidate_weekday_list": complete_weekdays,
        "fully_observed_utc_date_list": complete_observed_days,
        "unverified_hour_count": len(unresolved),
        "provider_calendar_closed_hours": sorted(dated_holiday_closed_hours),
        "provider_calendar_closed_hour_count": len(dated_holiday_closed_hours),
        "calendar_reconciliation": {
            "policy": POLICY_ID,
            "provider_hours_url": PROVIDER_RULE,
            "dated_notice_url": DATED_NOTICE,
            "matching_rule": "XAU_US_HOLIDAY_SUMMER_17_21_UTC",
            "raw_data_modified": False
        },
        "unverified_hours": sorted(set(unresolved)),
        "required_days_policy": min_days,
        "date_count_reaches_target": len(complete_observed_days) >= min_days,
        "weekday_count_reaches_target": len(complete_weekdays) >= min_days,
        "certification": "NOT_CERTIFIED_PRIMARY_SOURCE_AND_MARKET_CALENDAR_REQUIRED",
        "is_formal_raw_bt_allowed": False,
        "production_fidelity_approved": False,
        "catalog_sha256": {p: verified["parts"][p]["catalog_sha256"] for p in PARTS},
        "raw_catalog_source_digest_validated": True,
    }
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("catalog"))
    p.add_argument("--run-id", type=int, default=51480600848)
    p.add_argument("--min-days", type=int, default=89)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    result = report_catalog(args.root, args.run_id, args.min_days)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("fully_observed_utc_date_list", "complete_candidate_weekday_list", "unverified_hours", "catalog_sha256")}, indent=2), flush=True)


if __name__ == "__main__":
    main()
