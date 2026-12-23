"""Phase 4 execution contract for the existing xauusd-data Raw Bid/Ask runtime."""
from dataclasses import dataclass,asdict
from existing_nautilus_runtime import RUNTIME
from semantic_compiler import validate_semantics
from gold_dip_harvest_lowering import validate_gold_dip_harvest_ir
from registered_data import infer_registered_symbol,resolve_registered
import hashlib,json

class RuntimeContractError(RuntimeError): pass

def _binding(values, runtime_name):
    vals=[x for x in values if x not in ("_Symbol","_Period","PERIOD_CURRENT")]
    if vals:return vals
    return [runtime_name]

def build_runtime_contract(ir, strategy_source:str, symbol=None, timeframe=None, units_per_lot=None):
    is_gdh=not validate_gold_dip_harvest_ir(ir)
    sem=validate_semantics(ir)
    symbol,symbol_source=infer_registered_symbol(ir,symbol)
    inferred_tfs=[str(x).upper().replace("PERIOD_","").replace('"',"") for x in ir.timeframes if x not in ("_Period","PERIOD_CURRENT")]
    if timeframe is None:
        timeframe=("M5" if is_gdh else (inferred_tfs[0] if len(set(inferred_tfs))==1 else "M1"))
        timeframe_source="profile_default" if is_gdh or not inferred_tfs else "source_literal"
    else: timeframe_source="explicit"
    market=resolve_registered(symbol,timeframe)
    if units_per_lot is None: units_per_lot=market.get("units_per_lot")
    units_source="registry" if market.get("units_per_lot")==units_per_lot else "explicit"
    if not is_gdh and not sem.ready:
        raise RuntimeContractError("semantic_gate:"+",".join(sem.blockers))
    symbols=_binding(ir.symbols,symbol)
    tfs=_binding(ir.timeframes,timeframe)
    if symbol.upper() not in [x.upper().replace('"',"") for x in symbols]:
        raise RuntimeContractError("runtime_symbol_not_allowed")
    normtf=timeframe.upper().replace("PERIOD_","")
    if normtf not in [x.upper().replace("PERIOD_","") for x in tfs]:
        raise RuntimeContractError("runtime_timeframe_not_allowed")
    if is_gdh and normtf!="M5": raise RuntimeContractError("gdh_requires_m5_runtime")
    if is_gdh and (units_per_lot is None or float(units_per_lot)<=0):
        raise RuntimeContractError("units_per_lot_required_for_mql_volume")
    sha=hashlib.sha256(strategy_source.encode()).hexdigest()
    return {
      "schema":"quantis-runtime-contract/0.1","status":"READY_FOR_RAW_BIDASK_RUNTIME",
      "runtime":asdict(RUNTIME),"symbol":symbol.upper(),"timeframe":normtf,
      "resolution":{"symbol":symbol_source,"timeframe":timeframe_source,"units_per_lot":units_source},
      "data":{"kind":"RAW_BIDASK","nautilus_type":"QuoteTick","ohlc_fallback":False},
      "strategy_sha256":sha,
      "compiler_profile":"GOLD_DIP_HARVEST_V1" if is_gdh else sem.compiler_profile,
      "chronology":"QUOTE_TICK_CAUSAL_M5" if is_gdh else sem.chronology,
      "bid_ask_policy":"BUY@ASK via market order; basket close at BID" if is_gdh else sem.bid_ask_policy,
      "units_per_lot":float(units_per_lot) if units_per_lot is not None else None,
      "fail_closed":True
    }

def write_bundle(ir,strategy_source,out_dir,symbol=None,timeframe=None,units_per_lot=None):
    from pathlib import Path
    p=Path(out_dir);p.mkdir(parents=True,exist_ok=True)
    contract=build_runtime_contract(ir,strategy_source,symbol,timeframe,units_per_lot)
    (p/"generated_strategy.py").write_text(strategy_source,encoding="utf-8")
    (p/"runtime_contract.json").write_text(json.dumps(contract,indent=2),encoding="utf-8")
    (p/"strategy_ir.json").write_text(json.dumps(ir.dict(),indent=2),encoding="utf-8")
    return contract
