"""Verified existing Nautilus Raw Bid/Ask runtime in Sai310421/xauusd-data."""
from dataclasses import dataclass,asdict

@dataclass(frozen=True)
class ExistingNautilusRuntime:
    repository:str="Sai310421/xauusd-data"
    nautilus_version:str="1.230.0"
    python_version:str="3.12"
    catalog_path:str="catalog/raw_bidask"
    cache_key:str="raw-bidask-duka-6sym-2026-07-27-30d-v2"
    guard:str="research/raw_bidask_catalog_guard.py"
    runtime_workflow:str=".github/workflows/quantis-raw-bidask-runtime.yml"
    reference_workflow:str=".github/workflows/g75-tsugi-causal-rawtick-bt.yml"
RUNTIME=ExistingNautilusRuntime()

def validate_ir_for_runtime(ir):
    errors=[]
    if not ir.symbols:errors.append("symbol_not_resolved")
    if not ir.timeframes:errors.append("timeframe_not_resolved")
    if ir.unsupported:errors.append("unsupported_source_constructs")
    if getattr(ir,"blockers",[]):errors.extend(ir.blockers)
    return {"ready":not errors,"errors":sorted(set(errors)),"runtime":asdict(RUNTIME)}

def execution_contract(ir):
    gate=validate_ir_for_runtime(ir)
    if not gate["ready"]:return {"status":"BLOCKED",**gate}
    return {"status":"IR_READY_FOR_RUNTIME","runtime":asdict(RUNTIME),
      "required_data":{"symbols":ir.symbols,"timeframes":ir.timeframes,"type":"QuoteTick","bid_ask":True,"ohlc_fallback":False},
      "next_gate":"runtime_bundle_execution"}
