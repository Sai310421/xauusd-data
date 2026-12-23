"""Registered market-data and execution metadata resolver.
The caller may provide only strategy source. Resolution is deterministic and records provenance.
Unknown instruments fail closed; they are never silently mapped to XAUUSD.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class RegisteredData:
    repository:str
    symbol:str
    kind:str
    engine:str
    version:str
    chunks:tuple
    cache_prefix:str
    units_per_lot:float|None=None
    ohlc_fallback:bool=False

_REGISTRY={
 "XAUUSD":RegisteredData("Sai310421/xauusd-data","XAUUSD","RAW_BIDASK","NautilusTrader","1.230.0",("a","b","c","d"),"xauusd-raw-bidask-20260225-90bd-",100.0),
}
XAUUSD_90D=_REGISTRY["XAUUSD"]

def normalize_symbol(symbol):
    return str(symbol).upper().replace("/","").replace('"',"").strip()

def registered_symbols():
    return tuple(sorted(_REGISTRY))

def resolve_registered(symbol,timeframe,require_bidask=True):
    key=normalize_symbol(symbol)
    if key not in _REGISTRY:
        raise FileNotFoundError("registered_symbol_missing:"+str(symbol))
    d=_REGISTRY[key]
    if require_bidask and d.kind!="RAW_BIDASK":
        raise RuntimeError("raw_bidask_required")
    return {"repository":d.repository,"symbol":d.symbol,"timeframe":str(timeframe).upper().replace("PERIOD_",""),
            "kind":d.kind,"engine":d.engine,"version":d.version,"chunks":list(d.chunks),
            "cache_prefix":d.cache_prefix,"units_per_lot":d.units_per_lot,"ohlc_fallback":False}

def infer_registered_symbol(ir, preferred=None):
    if preferred:
        key=normalize_symbol(preferred)
        if key in _REGISTRY:return key,"explicit"
        raise FileNotFoundError("registered_symbol_missing:"+str(preferred))
    literals=[normalize_symbol(x) for x in getattr(ir,"symbols",[]) if x not in ("_Symbol","")]
    known=[x for x in literals if x in _REGISTRY]
    if len(set(known))==1:return known[0],"source_literal"
    if len(set(known))>1:raise RuntimeError("ambiguous_registered_symbols:"+",".join(sorted(set(known))))
    if literals:raise FileNotFoundError("registered_symbol_missing:"+",".join(literals))
    if len(_REGISTRY)==1:return next(iter(_REGISTRY)),"single_registered_market_default"
    raise RuntimeError("symbol_unresolved")
