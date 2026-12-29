"""Compile one MQL/Pine source into an immutable QUANTIS Nautilus bundle."""
from pathlib import Path
import argparse,hashlib,json
from source_pipeline import analyze_source
from nautilus_adapter import build_nautilus_strategy
from runtime_bridge import write_bundle
from gold_dip_harvest_lowering import CANONICAL_SOURCE_SHA256

def sha_bytes(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser();ap.add_argument("source");ap.add_argument("--out",required=True);ap.add_argument("--symbol");ap.add_argument("--timeframe");ap.add_argument("--units-per-lot",type=float);a=ap.parse_args()
 src=Path(a.source);raw=src.read_bytes();source_sha=hashlib.sha256(raw).hexdigest()
 ir=analyze_source(str(src));compiled=build_nautilus_strategy(ir)
 if compiled["profile"]=="GOLD_DIP_HARVEST_V1" and source_sha!=CANONICAL_SOURCE_SHA256:
  raise SystemExit(f"CANONICAL_SOURCE_SHA_MISMATCH:{source_sha}")
 out=Path(a.out);contract=write_bundle(ir,compiled["source"],out,a.symbol,a.timeframe,a.units_per_lot)
 evidence={"source_sha256":source_sha,"canonical_source_sha256":CANONICAL_SOURCE_SHA256 if compiled["profile"]=="GOLD_DIP_HARVEST_V1" else None,
  "strategy_ir_sha256":hashlib.sha256((out/"strategy_ir.json").read_bytes()).hexdigest(),"generated_strategy_sha256":contract["strategy_sha256"],
  "compiler_profile":compiled["profile"],
  "ir_structural_score_pct":ir.conversion_fidelity,
  "ir_conversion_status":ir.conversion_status,
  "ir_blockers":list(ir.blockers),
  "conversion_fidelity":None,
  "conversion_fidelity_basis":"SEMANTIC_EQUIVALENCE_UNVERIFIED",
  "conversion_status":"STRUCTURAL_COMPILATION_ONLY",
  # MT5 trade-by-trade reconciliation is final-only, not a compiler prerequisite.
  "conversion_blockers":["semantic_parity_not_independently_verified"]}
 (out/"compile_evidence.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8");print(json.dumps(evidence,indent=2))
if __name__=="__main__":main()
