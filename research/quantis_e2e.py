"""QUANTIS phases 5-8 post-run evidence, validation, metrics and dashboard."""
import json, math, hashlib, uuid
from pathlib import Path
import numpy as np
import pandas as pd

def ratio(n,d,name):
    if abs(d)<1e-12:return {"value":"INF" if n>0 else None,"reason":name+"_denominator_zero"}
    return {"value":float(n/d),"reason":None}

def fill_entry_frequency(entries):
    if entries is None:
        return {"entry_count":None,"daily_entries":None,"weekly_entries":None,
                "monthly_entries":None,"trades_per_week":None,"avg_lots":None,
                "entry_frequency_basis":"MISSING_ENTRY_FILL_AUDIT"}
    if not entries:
        return {"entry_count":0,"daily_entries":0.0,"weekly_entries":0.0,
                "monthly_entries":0.0,"trades_per_week":0.0,"avg_lots":None,
                "entry_frequency_basis":"NAUTILUS_ENTRY_FILLS"}
    a=pd.DataFrame(entries)
    if not {"time","qty_lots"}.issubset(a.columns):
        raise ValueError("ENTRY_AUDIT_SCHEMA_MISSING")
    t=pd.to_datetime(a.time.astype("int64"),unit="ns",utc=True)
    counts=pd.Series(1,index=t)
    return {"entry_count":int(len(a)),
            "daily_entries":float(counts.resample("1D").sum().mean()),
            "weekly_entries":float(counts.resample("W").sum().mean()),
            "monthly_entries":float(counts.resample("ME").sum().mean()),
            "trades_per_week":float(counts.resample("W").sum().mean()),
            "avg_lots":float(a.qty_lots.astype(float).mean()),
            "entry_frequency_basis":"NAUTILUS_ENTRY_FILLS"}

def metrics(trades,equity,initial=1000.0,total_cost=0.0,entries=None):
    t=pd.DataFrame(trades); e=pd.DataFrame(equity); freq=fill_entry_frequency(entries)
    if t.empty:
        if e.empty:raise ValueError("zero_trades_and_zero_equity")
        eq=e.equity.astype(float).to_numpy();peak=np.maximum.accumulate(eq)
        mdd=float(np.max((peak-eq)/np.where(peak==0,1,peak)))
        result={"net_pnl":0.0,"max_dd":mdd,
                "pf":{"value":None,"reason":"pf_no_trades"},
                "rf":{"value":None,"reason":"rf_no_trades"},
                "win_rate":None,"sharpe":None,"sortino":None,"kelly_f":None,
                "avg_r":None,"total_trades":0,"daily_entries":0.0,
                "weekly_entries":0.0,"monthly_entries":0.0,"trades_per_week":0.0,
                "avg_lots":None,"daily_pnl":0.0,"weekly_pnl":0.0,"monthly_pnl":0.0,
                "daily_return":None,"weekly_return":None,"monthly_return":None,
                "green_months":0,"max_consecutive_losses":0,
                "cost_pct":None,"cost_pct_basis":"TOTAL_COST_OVER_POSITIVE_GROSS_PNL",
                "mae_price":None,"mfe_price":None,"excursion_unit":None,
                "expectancy":None,"cvar":None,"holding_time_sec":None}
        result.update(freq)
        return result
    p=t.pnl.astype(float);wins=p[p>0].sum();losses=-p[p<0].sum();ts=pd.to_datetime(t.exit_time,utc=True)
    daily=pd.Series(p.values,index=ts).resample("1D").sum();weekly=pd.Series(p.values,index=ts).resample("W").sum();monthly=pd.Series(p.values,index=ts).resample("ME").sum()
    eq=e.equity.astype(float).to_numpy();peak=np.maximum.accumulate(eq);dd=(peak-eq)/np.where(peak==0,1,peak);mdd=float(dd.max())
    eqs=pd.Series(e.equity.astype(float).values,index=pd.to_datetime(e.time,utc=True)).sort_index()
    day_eq=eqs.resample("1D").last().dropna();week_eq=eqs.resample("W").last().dropna();month_eq=eqs.resample("ME").last().dropna()
    dr=day_eq.pct_change().dropna();wr_ret=week_eq.pct_change().dropna();mr_ret=month_eq.pct_change().dropna()
    sd=dr.std(ddof=1);down=dr[dr<0];ds=down.std(ddof=1)
    wr=float((p>0).mean());aw=float(p[p>0].mean()) if (p>0).any() else 0.;al=abs(float(p[p<0].mean())) if (p<0).any() else 0.
    lossrun=best=0
    for x in p: lossrun=lossrun+1 if x<0 else 0;best=max(best,lossrun)
    q=np.quantile(p,.05)
    result={"net_pnl":float(p.sum()),"max_dd":mdd,"pf":ratio(wins,losses,"pf"),"rf":ratio(float(p.sum()),mdd*initial,"rf"),
      "win_rate":wr,"sharpe":float(dr.mean()/sd*math.sqrt(252)) if len(dr)>1 and sd>0 else None,
      "sortino":float(dr.mean()/ds*math.sqrt(252)) if len(down)>1 and ds>0 else None,"kelly_f":wr-(1-wr)/(aw/al) if aw>0 and al>0 else None,
      "avg_r":float(t.r.dropna().mean()) if "r" in t and t.r.notna().any() else None,"total_trades":int(len(t)),
      "daily_pnl":float(daily.mean()),"weekly_pnl":float(weekly.mean()),"monthly_pnl":float(monthly.mean()),"daily_return":float(dr.mean()) if len(dr) else None,"weekly_return":float(wr_ret.mean()) if len(wr_ret) else None,"monthly_return":float(mr_ret.mean()) if len(mr_ret) else None,
      "green_months":int((monthly>0).sum()),"max_consecutive_losses":best,"cost_pct":(100*total_cost/float(t.gross_pnl[t.gross_pnl>0].sum())) if "gross_pnl" in t and float(t.gross_pnl[t.gross_pnl>0].sum())>0 else None,"cost_pct_basis":"TOTAL_COST_OVER_POSITIVE_GROSS_PNL",
      "mae_price":float(t.mae_price.dropna().mean()) if "mae_price" in t and t.mae_price.notna().any() else None,"mfe_price":float(t.mfe_price.dropna().mean()) if "mfe_price" in t and t.mfe_price.notna().any() else None,"excursion_unit":"PRICE" if "mae_price" in t and "mfe_price" in t else None,"expectancy":float(p.mean()),
      "cvar":float(p[p<=q].mean()),"cvar_basis":"CLOSED_BASKET_PNL_LOWER_5_PERCENT","holding_time_sec":float((pd.to_datetime(t.exit_time,utc=True)-pd.to_datetime(t.entry_time,utc=True)).dt.total_seconds().mean()) if "entry_time" in t else None}
    result.update(freq)
    return result

def _evidence_sha(obj):
    x={k:v for k,v in obj.items() if k!="evidence_sha256"}
    return hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()

def wfa(trades,folds=4,selection_provenance=None):
    p=selection_provenance or {}
    required=("method","candidate_count","selected_params","train_windows","validation_windows","fold_results","evidence_sha256")
    missing=[k for k in required if not p.get(k)]
    if missing:return {"status":"BLOCKED","reason":"wfa_evidence_missing:"+",".join(missing),"folds":[]}
    if p["evidence_sha256"]!=_evidence_sha(p):return {"status":"BLOCKED","reason":"wfa_hash_mismatch","folds":[]}
    n=len(p["train_windows"])
    if not n or n!=len(p["validation_windows"]) or n!=len(p["fold_results"]):
        return {"status":"BLOCKED","reason":"wfa_window_count_mismatch","folds":[]}
    if p["candidate_count"]<2:return {"status":"BLOCKED","reason":"insufficient_candidate_selection","folds":[]}
    for i,(train,val,fold) in enumerate(zip(p["train_windows"],p["validation_windows"],p["fold_results"])):
        tr0,tr1=map(int,train);va0,va1=map(int,val)
        if not(tr0<tr1<=va0<va1) or list(fold["train"])!=list(train) or list(fold["validation"])!=list(val):
            return {"status":"BLOCKED","reason":"overlapping_or_inconsistent_wfa_windows","folds":[]}
        if fold.get("validation_mode")!="CONTINUOUS_HISTORICAL_REPLAY":
            return {"status":"BLOCKED","reason":"wfa_validation_lost_open_inventory","folds":[]}
        try:
            before=float(fold["validation_initial_equity"])
            after=float(fold["validation_terminal_equity"])
            net=float(fold["validation_net"])
        except (KeyError,TypeError,ValueError):
            return {"status":"BLOCKED","reason":"wfa_validation_equity_evidence_missing","folds":[]}
        if not math.isfinite(before) or not math.isfinite(after) or abs(after-before-net)>1e-8:
            return {"status":"BLOCKED","reason":"wfa_validation_mtm_reconciliation_fail","folds":[]}
        if fold.get("validation_trades",0)<=0 or fold.get("train_trades",0)<=0:
            return {"status":"INSUFFICIENT","reason":f"fold_{i+1}_zero_trades","folds":[]}
    if p["selected_params"]!=p["fold_results"][-1]["selected_params"]:
        return {"status":"BLOCKED","reason":"selected_params_inconsistent","folds":[]}
    prices_complete=all(fold.get("train_cost_status")=="NAUTILUS_RAW_BIDASK_EXECUTED" and fold.get("validation_cost_status")=="NAUTILUS_RAW_BIDASK_EXECUTED" for fold in p["fold_results"])
    return {"status":"COMPLETE" if prices_complete else "COST_INCOMPLETE",
        "selection_provenance":p,"folds":p["fold_results"],
        "reason":None if prices_complete else "swap_or_execution_cost_unpriced_during_wfa"}

def independent_oos(run):
    r=run.get("oos_selected_result") or {}
    p=run.get("selection_provenance") or {}
    m=run.get("oos_lock_manifest") or {}
    if not m or m.get("evidence_sha256")!=_evidence_sha(m):
        return {"status":"BLOCKED","reason":"oos_lock_hash_invalid"}
    cutoff=int(pd.to_datetime(m["cutoff"],utc=True).value)
    interval=r.get("covered_interval") or {}
    try:
        start=int(interval.get("first_ts_ns") or 0)
        end=int(interval.get("last_ts_ns") or 0)
        before=float(r.get("equity_at_cut"))
        after=float(r.get("terminal_equity"))
        reported=float(r.get("net"))
    except (ValueError,TypeError):
        return {"status":"BLOCKED","reason":"oos_continuous_equity_evidence_missing"}
    valid=(r.get("mode")=="CONTINUOUS_HISTORICAL_REPLAY"
        and r.get("inherited_state") is True
        and r.get("params")==p.get("selected_params")
        and m.get("locked_before_selection") is True
        and int(r.get("oos_cut_ns") or 0)==cutoff
        and r.get("raw_event_count",0)>0
        and r.get("strategy_sha256")==run.get("generated_strategy_sha256")
        and r.get("engine_version")==run.get("engine_version")
        and 0<start<cutoff<=end
        and abs((after-before)-reported)<1e-8
        and r.get("trades",0)>=0
        and r.get("status") in ("NAUTILUS_RAW_BIDASK_EXECUTED","BLOCKED_SWAP_SCHEDULE_REQUIRED"))
    full_cost=(r.get("status")=="NAUTILUS_RAW_BIDASK_EXECUTED")
    status=("COMPLETE" if full_cost else "COST_INCOMPLETE") if valid else "BLOCKED"
    return {"status":status,"reason":None if valid and full_cost else
        ("oos_unpriced_swap" if valid else "independent_oos_continuous_replay_evidence_invalid"),
        "n":r.get("trades",0),"net":r.get("net"),
        "lock_manifest":m,"params":r.get("params"),"covered_interval":interval,
        "equity_at_cut":before,"terminal_equity":after}

def mc(trades,runs=1000,seed=310421,block_size=None):
    p=np.array([x["pnl"] for x in trades],float)
    n=len(p)
    if not n:return {"status":"INSUFFICIENT"}
    rng=np.random.default_rng(seed);final=[];dds=[]
    b=int(block_size or max(1,round(n**(1/3))))
    method="MOVING_BLOCK_BOOTSTRAP" if n>=8 and b>1 else "IID_TRADE_BOOTSTRAP"
    for _ in range(runs):
        if method=="MOVING_BLOCK_BOOTSTRAP":
            starts=rng.integers(0,n,size=int(np.ceil(n/b)))
            s=np.concatenate([np.take(p,np.arange(st,st+b)%n) for st in starts])[:n]
        else:s=rng.choice(p,size=n,replace=True)
        eq=np.r_[0,np.cumsum(s)];peak=np.maximum.accumulate(eq);final.append(eq[-1]);dds.append(float((peak-eq).max()))
    return {"status":"COMPLETE","method":method,"block_size":b if method=="MOVING_BLOCK_BOOTSTRAP" else None,"runs":runs,"seed":seed,"final_p05":float(np.quantile(final,.05)),"final_median":float(np.median(final)),"drawdown_p95_usd":float(np.quantile(dds,.95))}

def dashboard(run,path):
    import matplotlib.pyplot as plt
    e=pd.DataFrame(run["equity"]);t=pd.DataFrame(run["trades"]);m=run["metrics"];fig=plt.figure(figsize=(14,9));gs=fig.add_gridspec(3,2,height_ratios=[2,1,1.2])
    ax=fig.add_subplot(gs[0,:]);ax.plot(pd.to_datetime(e.time),e.equity);ax.set_title("QUANTIS | automated NQ + gold | "+run["symbol"]+" | Net P&L $%.2f | Green Months %s"%(m["net_pnl"],m["green_months"]))
    a=fig.add_subplot(gs[1,0])
    if not t.empty:
        d=pd.Series(t.pnl.values,index=pd.to_datetime(t.exit_time,utc=True)).resample("1D").sum()
        a.bar(d.index,d.values)
    a.set_title("DAILY P&L")
    eq=e.equity.astype(float).to_numpy();dd=(np.maximum.accumulate(eq)-eq)/np.maximum.accumulate(eq);a=fig.add_subplot(gs[1,1]);a.plot(pd.to_datetime(e.time),dd*100);a.set_title("DRAWDOWN %")
    a=fig.add_subplot(gs[2,:]);a.axis("off");keys=["win_rate","pf","rf","sharpe","sortino","kelly_f","avg_r","total_trades","trades_per_week","avg_lots","daily_return","weekly_return","monthly_return","monthly_pnl","max_dd","max_consecutive_losses","cost_pct","mae_price","mfe_price","expectancy","cvar"]
    a.text(.01,.95,"\n".join(k+": "+str(m.get(k)) for k in keys[:9]),va="top",family="monospace");a.text(.5,.95,"\n".join(k+": "+str(m.get(k)) for k in keys[9:]),va="top",family="monospace");fig.tight_layout();fig.savefig(path,dpi=140);plt.close(fig)

def finalize(run,out_dir):
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True)
    run.setdefault("run_id","quantis-"+uuid.uuid4().hex)
    run["metrics"]=metrics(run["trades"],run["equity"],run.get("initial_balance",1000),run.get("total_cost",0),run.get("entry_events"))
    audit=run.get("runtime_audit",{})
    terminal=audit.get("last_tick_equity")
    run["metrics"]["realized_net_pnl"]=run["metrics"]["net_pnl"]
    if terminal is not None:
        run["metrics"]["terminal_equity"]=float(terminal)
        run["metrics"]["net_pnl"]=float(terminal)-float(run.get("initial_balance",1000))
        run["metrics"]["unrealized_and_open_cost_effect"]=run["metrics"]["net_pnl"]-run["metrics"]["realized_net_pnl"]
    run["metrics"]["max_dd"]=max(run["metrics"]["max_dd"],float(run.get("runtime_audit",{}).get("max_tick_dd",0)))
    run["metrics"]["rf"]=ratio(run["metrics"]["net_pnl"],run["metrics"]["max_dd"]*run.get("initial_balance",1000.0),"rf")
    run["metrics"]["dd_source"]="MAX_OF_TICK_AUDIT_AND_SAMPLED_EQUITY"
    run["wfa"]=wfa(run["trades"],selection_provenance=run.get("selection_provenance"));run["oos"]=independent_oos(run);run["monte_carlo"]=mc(run["trades"])
    if run.get("runtime_audit",{}).get("open_positions_at_end",0)>0:
        run["monte_carlo"]["status"]="CENSORED_OPEN_BASKET"
        run["monte_carlo"]["reason"]="closed_trade_bootstrap_cannot_model_terminal_unrealized_tail"
    risk_mdd=run["metrics"].get("max_dd")
    risk_net=run["metrics"].get("net_pnl")
    run["strategy_quality"]={
        "max_dd_threshold":0.20,
        "mdd_under_limit":bool(risk_mdd is not None and math.isfinite(risk_mdd) and risk_mdd<=0.20),
        "net_pnl_positive":bool(risk_net is not None and math.isfinite(risk_net) and risk_net>0),
        "risk_decision":"RESEARCH_ONLY" if risk_mdd is None or risk_net is None else
            ("REJECT" if risk_mdd>0.20 or risk_net<=0 else "PENDING_FULL_COST_AND_OOS"),
        "separate_from_pipeline_evidence_decision":True}
    reasons=[]
    if "max_tick_dd" not in run.get("runtime_audit",{}):reasons.append("tick_dd_evidence_missing")
    if "last_tick_equity" not in run.get("runtime_audit",{}):reasons.append("terminal_mark_to_market_evidence_missing")
    if run["metrics"].get("entry_count") is None:reasons.append("entry_fill_frequency_evidence_missing")
    for x in ("wfa","oos","monte_carlo"):
        if run[x]["status"]!="COMPLETE":reasons.append(x+"_incomplete")
    for k in ("mae_price","mfe_price"):
        if run["metrics"].get(k) is None:reasons.append(k+"_missing")
    required_evidence=("source_sha256","strategy_ir_sha256","generated_strategy_sha256","raw_event_count","engine","engine_version","cost_model","catalog_identity","covered_interval","order_count","fill_count","conversion_fidelity","units_per_lot")
    for k in required_evidence:
        if not run.get(k):reasons.append(k+"_missing")
    if run.get("conversion_blockers"):reasons.append("conversion_blockers_present")
    if run.get("conversion_fidelity") is None:reasons.append("semantic_fidelity_unverified")
    execution=run.get("execution_assumptions",{})
    if execution.get("risk_engine_bypass") is True:reasons.append("broker_risk_engine_bypassed")
    if execution.get("high_margin_requirements_modelled") is False:reasons.append("exness_hmr_not_modelled")
    # External MT5 trade-by-trade reconciliation is reserved for Phase 9 final audit.\n    # No Phase 1-8 internal-evidence PASS may be mistaken for production-fidelity approval.\n    run["mt5_reconciliation"]={"status":"DEFERRED_FINAL_ONLY","production_fidelity_approved":False}
    if run.get("synthetic_l1_size_quote_count",0)>0:reasons.append("synthetic_l1_quote_size_replacement")
    for blocker in run.get("raw_data_fidelity_blockers",[]):reasons.append("data_fidelity:"+str(blocker))
    if run.get("runtime_audit",{}).get("open_positions_at_end",0)>0:reasons.append("open_positions_at_end_unrealized")
    if run.get("runtime_audit",{}).get("orders_rejected",0)>0:reasons.append("order_rejections_present")
    if run.get("runtime_audit",{}).get("orders_canceled",0)>0:reasons.append("order_cancellations_present")
    if run.get("swap_gate",{}).get("ready") is not True:reasons.append("swap_schedule_required")
    if run.get("observed_trading_days",0)<90:reasons.append("insufficient_observed_trading_days")
    if run.get("trade_count",len(run.get("trades",[])))<=0:reasons.append("zero_trades")
    if run.get("order_count",0)<run.get("trade_count",0):reasons.append("order_trade_count_inconsistent")
    if run.get("fill_count",0)<run.get("trade_count",0)*2:reasons.append("fill_trade_count_inconsistent")
    run["evaluation"]={"decision":"HOLD" if reasons else "PASS","reasons":sorted(set(reasons))}
    dashboard_path=out/"dashboard.png";dashboard(run,dashboard_path)
    run["dashboard"]={"run_id":run["run_id"],"sha256":hashlib.sha256(dashboard_path.read_bytes()).hexdigest(),"path":"dashboard.png"}
    (out/"evaluation.json").write_text(json.dumps(run,indent=2,default=str),encoding="utf-8");return run