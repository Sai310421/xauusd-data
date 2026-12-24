"""Audit 2026 XAUUSD non-quoted hours against dated Dukascopy holiday notices.
Evidence for holiday dates is first-party; precise closure hours remain
INFERRED FROM ARCHIVED FEED and must not be called officially certified.
"""
import argparse,datetime as dt,json
from pathlib import Path
HOLIDAYS={
 "EASTER_GOOD_FRIDAY":{
  "hours":["2026-04-02T22:00:00+00:00","2026-04-02T23:00:00+00:00"]+
          [f"2026-04-03T{h:02d}:00:00+00:00" for h in range(21)],
  "notice":"https://www.dukascopy.com/europe/english/about/ournews/easter-weekend-market-closures-2026/",
  "note":"Apr 3 holiday published; preceding early close time inferred from historical quote absence."},
 "MEMORIAL_DAY":{
  "hours":["2026-05-25T19:00:00+00:00","2026-05-25T20:00:00+00:00"],
  "notice":"https://www.dukascopy.com/swiss/russian/about/ournews/market-closures-on-monday-25-may/",
  "note":"May 25 bullion trading breaks published; exact hours inferred from feed."},
 "JUNETEENTH":{
  "hours":[f"2026-06-19T{h:02d}:00:00+00:00" for h in range(17,21)],
  "notice":"https://www.dukascopy.com/europe/english/about/ournews/?page=1",
  "note":"Juneteenth special break published; precise early close inferred from feed."}
}
def reconcile(manifest):
    observed={x for hours in manifest.get("open_hour_gaps",{}).values() for x in hours}
    expected={x for holiday in HOLIDAYS.values() for x in holiday["hours"]}
    unexplained=sorted(observed-expected)
    missing=sorted(expected-observed)
    return {"status":"HOLIDAY_PERIODS_MATCH" if not unexplained and not missing else "UNRECONCILED_GAPS",
        "all_open_hours_reviewed":len(observed),"holiday_periods":HOLIDAYS,
        "unexplained_open_hours":unexplained,"unexpected_quoted_holiday_hours":missing,
        "confidence":"HOLIDAY_DATES_OFFICIAL;EXACT_HOURS_INFERRED_NOT_INDEPENDENTLY_CERTIFIED"}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--manifest",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    evidence=reconcile(json.loads(a.manifest.read_text()))
    a.out.write_text(json.dumps(evidence,indent=2))
    print(evidence["status"],len(evidence["unexplained_open_hours"]),flush=True)
    if evidence["status"]!="HOLIDAY_PERIODS_MATCH":raise SystemExit(1)
