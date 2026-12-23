"""Fail-closed verification of four Raw BidAsk catalog artifacts before release promotion."""
import argparse
import hashlib
import json
from pathlib import Path

PREFIX = "xauusd-raw-bidask-20260225-90bd-"
PARTS = "abcd"
SOURCE_RUN = 51377271667

def tree_digest(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == "catalog_manifest.json":
            continue
        h.update(str(p.relative_to(root)).encode())
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()

def verify(root, version=1, source_run=SOURCE_RUN):
    result = {"source_run_id": source_run, "schema_version": version, "parts": {},
              "legacy_fidelity_warning": "Legacy builder discarded same-timestamp quotes; fidelity not certified." if version==1 else None}
    intervals = []
    for name in PARTS:
        p = root / (PREFIX + (f"v3-{name}" if version==3 else name))
        if not p.is_dir(): p = root / (f"xauusd-90bd-v3-{name}" if version==3 else f"xauusd-90bd-{name}")
        manifest = p / "catalog_manifest.json"
        if not manifest.is_file():
            raise ValueError(f"MISSING_MANIFEST:{name}")
        m = json.loads(manifest.read_text())
        if m.get("status") != "COMPLETE" or m.get("data_kind") != "RAW_BIDASK" or m.get("ohlc_resample_used") is not False:
            raise ValueError(f"INVALID_MANIFEST:{name}")
        if m.get("instrument_id") != "XAUUSD.SIM" or m.get("chunk") != name:
            raise ValueError(f"SYMBOL_MISMATCH:{name}")
        digest = tree_digest(p)
        if version==3:
            if m.get("catalog_sha256")!=digest:raise ValueError(f"V3_HASH_MISMATCH:{name}")
            hours=m.get("stats",{}).get("XAUUSD",{}).get("hourly_coverage",[])
            if len(hours)!=768:raise ValueError(f"V3_HOURLY_INVENTORY_INCOMPLETE:{name}:{len(hours)}")
            if any(x.get("status") not in (200,"SCHEDULED_CLOSED") for x in hours):raise ValueError(f"V3_UNRESOLVED_FETCH:{name}")
        ticks = int(m["ticks"])
        if ticks <= 0:
            raise ValueError(f"ZERO_TICKS:{name}")
        first=int(m["first_ts_ns"]);last=int(m["last_ts_ns"])
        if first>=last or int(m.get("utc_trading_days_present",0))<20:
            raise ValueError(f"INVALID_TIME_COVERAGE:{name}")
        intervals.append((first,last,name))
        result["parts"][name] = {"first_ts_ns": first, "last_ts_ns": last, "ticks": ticks, "utc_trading_days_present":m["utc_trading_days_present"], "catalog_sha256": digest}
    intervals.sort()
    for prev, curr in zip(intervals, intervals[1:]):
        if prev[1] >= curr[0]:
            raise ValueError(f"OVERLAP_OR_UNSORTED:{prev}:{curr}")
    result["total_ticks"] = sum(x["ticks"] for x in result["parts"].values())
    result["first_ts_ns"] = intervals[0][0]
    result["last_ts_ns"] = intervals[-1][1]
    result["sum_utc_days_present"] = sum(int(x["utc_trading_days_present"]) for x in result["parts"].values())
    if result["sum_utc_days_present"]<90: raise ValueError("INSUFFICIENT_OBSERVED_UTC_DAYS")
    return result

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--version", type=int, choices=(1,3), default=1)
    ap.add_argument("--source-run", type=int, default=SOURCE_RUN)
    args = ap.parse_args()
    evidence = verify(args.root, args.version, args.source_run)
    args.out.write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))
