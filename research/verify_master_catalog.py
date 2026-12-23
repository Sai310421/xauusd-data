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

def verify(root):
    result = {"source_run_id": SOURCE_RUN, "schema_version": 1, "parts": {}, "legacy_fidelity_warning": "Data builder discarded same-timestamp quotes and accepted 404 empty-hour skips; not yet fully fidelity-certified."}
    intervals = []
    for name in PARTS:
        p = root / (PREFIX + name)
        manifest = p / "catalog_manifest.json"
        if not manifest.is_file():
            raise ValueError(f"MISSING_MANIFEST:{name}")
        m = json.loads(manifest.read_text())
        if m.get("status") != "COMPLETE" or m.get("data_kind") != "RAW_BIDASK" or m.get("ohlc_resample_used") is not False:
            raise ValueError(f"INVALID_MANIFEST:{name}")
        if m.get("symbols") != ["XAUUSD"]:
            raise ValueError(f"SYMBOL_MISMATCH:{name}")
        digest = tree_digest(p)
        if digest != m.get("catalog_sha256"):
            raise ValueError(f"CATALOG_HASH_MISMATCH:{name}:{digest}")
        ticks = int(m["stats"]["XAUUSD"]["ticks"])
        if ticks <= 0:
            raise ValueError(f"ZERO_TICKS:{name}")
        intervals.append((m["start"], m["end_exclusive"], name))
        result["parts"][name] = {"start": m["start"], "end_exclusive": m["end_exclusive"], "ticks": ticks, "catalog_sha256": digest}
    intervals.sort()
    for prev, curr in zip(intervals, intervals[1:]):
        if prev[1] != curr[0]:
            raise ValueError(f"GAP_OR_OVERLAP:{prev}:{curr}")
    result["total_ticks"] = sum(x["ticks"] for x in result["parts"].values())
    result["start"] = intervals[0][0]
    result["end_exclusive"] = intervals[-1][1]
    return result

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    evidence = verify(args.root)
    args.out.write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))
