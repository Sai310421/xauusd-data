"""Pine -> common Strategy IR migration bridge (Phase 3.5)."""
from strategy_ir import StrategyIR,ParameterIR,OrderIntentIR,LifecycleIR,StateIR,DependencyIR
from pine_parser import parse_pine_text

def build_pine_strategy_ir(raw):
    p=parse_pine_text(raw)
    blockers=list(p.blockers)
    # Pine's series/event model is preserved as raw source until Phase 4 lowering.
    if p.orders and not p.bar_confirmation:
        blockers.append("pine_order_bar_confirmation_unresolved")
    orders=[]
    for n,x in enumerate(p.orders):
        side=None
        if len(x["args"])>1:
            d=x["args"][1]
            if "long" in d: side="BUY"
            elif "short" in d: side="SELL"
        orders.append(OrderIntentIR(f"pine_ord{n+1}",x["api"],side,"PINE_STRATEGY",list(x["args"]),None,[],None,"OnBar"))
    params=[]
    for n,x in enumerate(p.parameters):
        args=x["args"]; default=args[0] if args else None
        params.append(ParameterIR(f"pine_input_{n+1}",x["kind"],default,None))
    warnings=list(p.warnings)+["pine_optional_migration_input","pine_series_semantics_require_phase4_lowering"]
    fidelity=max(0.0,min(85.0,85.0-20.0*len(set(blockers))-5.0*len(p.repaint_risks)))
    return StrategyIR(
        source_type="pine",timeframes=list(p.timeframes),parameters=params,orders=orders,
        lifecycle=LifecycleIR(["OnBar"],[]),
        state=StateIR(actions=[{"kind":"pine_semantics","version":p.version,"bar_confirmation":p.bar_confirmation,
                               "security_calls":p.security_calls,"repaint_risks":p.repaint_risks}]),
        dependencies=DependencyIR([],["TradingView_reference_only"]),
        unsupported=list(p.repaint_risks),warnings=warnings,
        conversion_status="BLOCKED" if blockers else "STRUCTURALLY_VALID",
        conversion_fidelity=fidelity,blockers=sorted(set(blockers)),raw_source=raw)
