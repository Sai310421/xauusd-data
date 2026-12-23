"""Phase-5 one-command E2E verifier.
Runs the exact same guard + QUANTIS bundle runner used by CI.
"""
from __future__ import annotations
import argparse,subprocess,sys
from pathlib import Path

def run(cmd):
    print("+"," ".join(map(str,cmd)),flush=True)
    subprocess.run(list(map(str,cmd)),check=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--catalog",default="catalog/raw_bidask")
    ap.add_argument("--bundle",default="research/quantis_smoke_bundle")
    ap.add_argument("--result",default="results/quantis/phase5_smoke.json")
    a=ap.parse_args()
    run([sys.executable,"research/raw_bidask_catalog_guard.py","--catalog",a.catalog,"--symbols","XAUUSD"])
    # Runtime contract is immutable evidence. The runner verifies its SHA; never rewrite it here.
    run([sys.executable,"research/quantis_bundle_runner.py","--bundle",a.bundle,"--catalog",a.catalog,"--result",a.result])
    if not Path(a.result).exists():raise SystemExit("PHASE5_RESULT_MISSING")
    print("PHASE5_E2E_OK")
if __name__=="__main__":main()
