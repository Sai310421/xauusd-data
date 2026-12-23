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
    # Seal SHA exactly as CI does.
    import hashlib,json
    b=Path(a.bundle);cp=b/"runtime_contract.json";c=json.loads(cp.read_text())
    c["strategy_sha256"]=hashlib.sha256((b/"generated_strategy.py").read_bytes()).hexdigest()
    cp.write_text(json.dumps(c,indent=2))
    run([sys.executable,"research/quantis_bundle_runner.py","--bundle",a.bundle,"--catalog",a.catalog,"--result",a.result])
    if not Path(a.result).exists():raise SystemExit("PHASE5_RESULT_MISSING")
    print("PHASE5_E2E_OK")
if __name__=="__main__":main()
