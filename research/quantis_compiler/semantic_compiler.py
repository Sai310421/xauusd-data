"""QUANTIS Phase 4 semantic compiler.
Only semantics proven equivalent are promoted. Stateful/path-sensitive MQL remains blocked
until a dedicated lowering exists; it is never approximated as a one-shot unconditional order.
"""
from dataclasses import dataclass,field
from strategy_ir import StrategyIR
import re

class CompileError(RuntimeError): pass
@dataclass
class CompileReport:
    ready:bool
    blockers:list[str]=field(default_factory=list)
    supported:list[str]=field(default_factory=list)
    chronology:str="QUOTE_TICK_CAUSAL"
    bid_ask_policy:str="BUY@ASK SELL@BID; exits liquidate on opposite side"
    compiler_profile:str="DIRECT_INTENT_V1"

SUPPORTED_IND={"iMA","iATR","iRSI"}
SUPPORTED_ORD={"MARKET","LIMIT","STOP"}
SAFE_RUNTIME={"MathMin","MathMax","MathPow","MathAbs","MathFloor","MathCeil","NormalizeDouble"}
STATEFUL_RUNTIME={"iTime","SymbolInfoDouble","SymbolInfoInteger","AccountInfoDouble","PositionGetTicket",
                  "SetExpertMagicNumber","CopyBuffer","CopyRates","CopyTime","CopyOpen","CopyHigh","CopyLow","CopyClose"}
STATE_APIS={"PositionsTotal","PositionSelect","PositionSelectByTicket","PositionGetDouble","PositionGetInteger",
            "PositionGetString","PositionClose","PositionModify","OrdersTotal","OrderSelect","OrderGetDouble",
            "OrderGetInteger","OrderGetString","OrderDelete","OrderModify"}

def validate_semantics(ir:StrategyIR)->CompileReport:
    b=[];s=[]
    if ir.source_type=="pine":
        b.append("pine_series_lowering_pending")
    if ir.conversion_status!="STRUCTURALLY_VALID":
        b += ir.blockers or ["ir_not_structurally_valid"]
    for x in ir.indicators:
        (s if x.kind in SUPPORTED_IND else b).append(("indicator:" if x.kind in SUPPORTED_IND else "indicator:")+x.kind)
    for x in ir.orders:
        if x.order_type not in SUPPORTED_ORD: b.append("order_type:"+x.order_type)
        else:s.append("order:"+x.order_type)
        if x.guards:b.append("guard_lowering_pending:"+x.id)
        if x.loop:b.append("loop_lowering_pending:"+x.id)
        if x.event not in (None,"OnTick"):b.append("event_lowering_pending:"+str(x.event))
    if ir.dependencies.external:b += ["external:"+x for x in ir.dependencies.external]
    # A direct-intent compiler cannot execute helper calls, position scans, CopyBuffer or mutable
    # state without changing strategy meaning.
    # DIRECT_INTENT_V1 never lowers calls to declared helper functions.
    # Prefer the extracted graph, but also scan the preserved raw source because
    # one-line/synthetic MQL can evade the line-anchored function-body extractor.
    helper_call=bool(ir.state.helper_call_graph)
    if not helper_call and ir.raw_source:
        declared={f.name for f in ir.lifecycle.functions}
        events=set(ir.lifecycle.events)
        helpers=declared-events
        for h in helpers:
            # A declaration accounts for one occurrence; any additional call means
            # execution depends on helper semantics which this profile cannot lower.
            if len(re.findall(r"\b"+re.escape(h)+r"\s*\(", ir.raw_source)) > 1:
                helper_call=True
                break
    if helper_call:
        b.append("helper_call_lowering_pending")
    if ir.state.position_apis or ir.state.order_management_apis:b.append("stateful_api_lowering_pending")
    for x in ir.state.runtime_apis:
        if x in SAFE_RUNTIME:s.append("runtime:"+x)
        elif x in STATEFUL_RUNTIME:b.append("runtime_lowering_pending:"+x)
        else:b.append("runtime_api:"+x)
    if ir.state.copy_buffers:b.append("copybuffer_lowering_pending")
    if ir.state.actions:b.append("state_action_lowering_pending")
    if any(str(x).startswith("path_sensitive_early_return:") for x in ir.blockers):
        b.append("path_sensitive_lowering_pending")
    if not ir.orders:b.append("no_order_intent")
    return CompileReport(not b,sorted(set(b)),sorted(set(s)))

def _py_literal(expr):
    e=(expr or "").strip()
    if re.fullmatch(r'[-+]?\d+(?:\.\d+)?',e):return e
    if e in ("true","false"):return e.title()
    if re.fullmatch(r'[A-Za-z_]\w*',e):return f"self.params.get({e!r})"
    raise CompileError("expression_not_compiled:"+e)

def generate_nautilus_source(ir:StrategyIR,class_name="GeneratedStrategy")->str:
    rep=validate_semantics(ir)
    if not rep.ready:raise CompileError(";".join(rep.blockers))
    lines=[]
    for o in ir.orders:
        if len(o.args)<1:raise CompileError("order_args_missing:"+o.id)
        qty=_py_literal(o.args[0]); side="OrderSide.BUY" if o.side=="BUY" else "OrderSide.SELL"
        if o.order_type=="MARKET":
            lines.append(f"self.submit_order(self.order_factory.market(instrument_id=self.config.instrument_id, order_side={side}, quantity=Quantity.from_str(str({qty}))))")
        else:
            if len(o.args)<2:raise CompileError("price_arg_missing:"+o.id)
            price=_py_literal(o.args[1]); meth="limit" if o.order_type=="LIMIT" else "stop_market"
            lines.append(f"self.submit_order(self.order_factory.{meth}(instrument_id=self.config.instrument_id, order_side={side}, quantity=Quantity.from_str(str({qty})), price=self.instrument.make_price({price})))")
    body="\n        ".join(lines)
    return f'''# Generated by QUANTIS Phase 4 DIRECT_INTENT_V1. Do not edit.
from nautilus_trader.trading.strategy import Strategy
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity
class GeneratedConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId
class {class_name}(Strategy):
    def __init__(self,config,params=None):
        super().__init__(config); self.params=params or {{}}; self.instrument=None; self._fired=False
    def on_start(self):
        self.instrument=self.cache.instrument(self.config.instrument_id)
        if self.instrument is None: raise RuntimeError("instrument_not_found")
        self.subscribe_quote_ticks(self.config.instrument_id)
    def on_quote_tick(self,tick):
        if self._fired:return
        self._fired=True
        {body}
'''
