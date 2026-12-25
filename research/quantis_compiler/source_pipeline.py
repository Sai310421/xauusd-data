"""QUANTIS source-to-backtest orchestration.
Phase 1 parses source; Phase 2 builds typed Strategy IR; Phase 3 compiles it for Nautilus.
"""
from pathlib import Path
import json,hashlib
from mql_parser import parse_mql_file
from ir_builder import build_strategy_ir
from strategy_ir import StrategyIR
from pine_ir_builder import build_pine_strategy_ir
from nautilus_adapter import build_nautilus_strategy
from runtime_bridge import build_runtime_contract,RuntimeContractError
from registered_data import resolve_registered
from gold_dip_harvest_lowering import CANONICAL_SOURCE_SHA256

def analyze_source(path:str)->StrategyIR:
    p=Path(path)
    if p.suffix.lower()==".pine":
        return build_pine_strategy_ir(p.read_text(encoding="utf-8",errors="ignore"))
    if p.suffix.lower() not in (".mq5",".mq4"):
        ir=StrategyIR(source_type={".py":"python"}.get(p.suffix.lower(),"unknown"))
        ir.unsupported=["semantic_parser_not_implemented"]
        ir.blockers=["semantic_parser_not_implemented"]
        ir.conversion_status="BLOCKED"
        return ir
    return build_strategy_ir(parse_mql_file(path), p.read_text(encoding="utf-8",errors="ignore"))

def source_pipeline(path:str,costs=None,validation=None,compile_runtime=False):
    ir=analyze_source(path)
    phase3_ready=ir.conversion_status=="STRUCTURALLY_VALID" and not ir.blockers
    compiled=None;runtime=None;data=None;compile_error=None
    if compile_runtime:
        try:
            compiled=build_nautilus_strategy(ir)
            if compiled["profile"]=="GOLD_DIP_HARVEST_V1":
                actual_sha=hashlib.sha256(Path(path).read_bytes()).hexdigest()
                if actual_sha!=CANONICAL_SOURCE_SHA256:
                    raise RuntimeContractError("CANONICAL_SOURCE_SHA_MISMATCH:"+actual_sha)
            runtime=build_runtime_contract(ir,compiled["source"])
            data=resolve_registered(runtime["symbol"],runtime["timeframe"])
        except Exception as e:
            compile_error=str(e)
    return {
      "status":("READY_FOR_BACKTEST" if runtime else ("RUNTIME_BLOCKED" if compile_runtime else ("IR_READY_FOR_NAUTILUS_COMPILER" if phase3_ready else "IR_BLOCKED"))),
      "source":path,
      "ir":ir.dict(),
      "phase1_parser":"COMPLETE",
      "phase2_strategy_ir":"COMPLETE",
      "phase3_nautilus_compiler":("COMPLETE" if compiled else ("BLOCKED" if compile_runtime else "PENDING")),
      "data_resolution":("COMPLETE" if data else ("BLOCKED" if compile_runtime else "PENDING")),
      "compiler":({k:v for k,v in compiled.items() if k!="source"} if compiled else None),
      "runtime_contract":runtime,
      "registered_data":data,
      "blocker":compile_error,
      "primary_engine":"NautilusTrader",
      "reference_engine":"quantis_bt",
      "cost_model":costs or {},
      "validation_plan":validation or {"wfa":True,"oos":True,"monte_carlo":True},
      "warning":"IR structural validity is not execution fidelity. No BT/PASS is valid before Phase 3+."
    }

if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument("source");ap.add_argument("--compile-runtime",action="store_true");args=ap.parse_args()
    print(json.dumps(source_pipeline(args.source,compile_runtime=args.compile_runtime),indent=2,ensure_ascii=False))
