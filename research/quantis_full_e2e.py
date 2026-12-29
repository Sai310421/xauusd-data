#!/usr/bin/env python3
"""Full QUANTIS acceptance: exact EA source -> primary Nautilus Raw BidAsk -> WFA/OOS/MC -> dashboard."""
import argparse,hashlib,json,subprocess,sys,tempfile
from pathlib import Path
from quantis_e2e import finalize

CANONICAL="54a0c8fa8c32f97c5b01886bb7b1da4264575d8c375b35f84d7d37eb85122081"

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def _can_reuse(out,bundle,catalogs,params,start,end,min_days):
    if not Path(out).is_file():return None
    try:
        x=json.loads(Path(out).read_text())
        from quantis_bundle_integrity import verify_bundle
        provenance=verify_bundle(bundle)
        c=json.loads((Path(bundle)/"runtime_contract.json").read_text())
        expected=[json.loads((Path(root)/"catalog_manifest.json").read_text())["catalog_sha256"] for root in catalogs]
        req=x.get("requested_interval_ns",{})
        if (x.get("source_sha256")!=provenance["source_sha256"]
            or x.get("strategy_ir_sha256")!=provenance["strategy_ir_sha256"]
            or x.get("generated_strategy_sha256")!=provenance["generated_strategy_sha256"]
            or x.get("bundle_integrity_status")!=provenance["status"]
            or x.get("semantic_equivalence")!=provenance["semantic_equivalence"]
            or x.get("strategy_sha256")!=c.get("strategy_sha256")
            or x.get("catalog_identity")!=expected
            or x.get("params")!=(params or {})
            or req.get("start")!=start or req.get("end")!=end
            or x.get("observed_utc_trading_days",0)<min_days
            or x.get("raw_event_count",0)<=0 or x.get("engine_version")!="1.230.0"
            or x.get("status") not in ("NAUTILUS_RAW_BIDASK_EXECUTED","BLOCKED_SWAP_SCHEDULE_REQUIRED")):
            return None
        return x
    except (ValueError,KeyError,TypeError,OSError):
        return None

def run(bundle,catalogs,out,params=None,start=None,end=None,min_days=1):
    cache=_can_reuse(out,bundle,catalogs,params,start,end,min_days)
    if cache is not None:
        print(f"BT_CHECKPOINT_VERIFIED_REUSE {out} ticks={cache['raw_event_count']}",flush=True)
        return cache
    cmd=[sys.executable,str(Path(__file__).with_name("quantis_bundle_runner.py")),
         "--bundle",str(bundle),"--result",str(out),"--min-observed-days",str(min_days)]
    for root in catalogs:cmd+=["--catalog",str(root)]
    if params:cmd+=["--params-json",json.dumps(params,separators=(",",":"))]
    if start is not None:cmd+=["--start-ns",str(int(start))]
    if end is not None:cmd+=["--end-ns",str(int(end))]
    print(f"BT_START {out} params={params} start={start} end={end}",flush=True)
    subprocess.run(cmd,check=True,stdout=None)
    evidence=_can_reuse(out,bundle,catalogs,params,start,end,min_days)
    if evidence is None:raise RuntimeError(f"BACKTEST_OUTPUT_EVIDENCE_INVALID:{out}")
    print(f"BT_COMPLETE {out} ticks={evidence['raw_event_count']}",flush=True)
    return evidence

def score(x, research=False):
    t=x.get("trades",[])
    valid={"NAUTILUS_RAW_BIDASK_EXECUTED"}
    if research:valid.add("BLOCKED_SWAP_SCHEDULE_REQUIRED")
    if x.get("status") not in valid:return -1e100
    equity=x.get("runtime_audit",{}).get("last_tick_equity")
    if equity is None:return -1e100
    if not isinstance(equity,(int,float)):return -1e100
    return float(equity)-1000.0

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--bundle",required=True);ap.add_argument("--catalog",action="append",required=True);ap.add_argument("--out",required=True);ap.add_argument("--research-mirror",action="store_true");a=ap.parse_args()
    source=Path(a.source);bundle=Path(a.bundle);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    if sha(source)!=CANONICAL:raise SystemExit("CANONICAL_SOURCE_SHA_MISMATCH:"+sha(source))
    evidence=json.loads((bundle/"compile_evidence.json").read_text())
    contract=json.loads((bundle/"runtime_contract.json").read_text())
    gsha=evidence["generated_strategy_sha256"]
    # Lock the entire OOS boundary from registered MARKET DATA before executing
    # any strategy. Never inspect full-period strategy performance pre-selection.
    market_manifests=[json.loads((Path(root)/"catalog_manifest.json").read_text()) for root in a.catalog]
    intervals=sorted((int(m["first_ts_ns"]),int(m["last_ts_ns"])) for m in market_manifests)
    if len(intervals)!=4 or any(left[1]>=right[0] for left,right in zip(intervals,intervals[1:])):
        raise RuntimeError("NONINDEPENDENT_OR_OVERLAPPING_REGISTERED_CATALOGS")
    first=int(intervals[0][0]);last=int(intervals[-1][1]);span=last-first
    if span<=0:raise RuntimeError("BAD_REGISTERED_INTERVAL")
    oos_cut=first+int(span*.80)
    lock={"locked_before_selection":True,"cutoff":str(__import__("pandas").to_datetime(oos_cut,unit="ns",utc=True)),"policy":"LAST_20_PERCENT_TIME_HELD_OUT_FROM_WFA"}
    lock["evidence_sha256"]=hashlib.sha256(json.dumps(lock,sort_keys=True).encode()).hexdigest()
    (out/"oos_lock_before_selection.json").write_text(json.dumps(lock,indent=2))
    candidates=[{"Inp_RsiBuyLevel":22.0},{"Inp_RsiBuyLevel":24.0},{"Inp_RsiBuyLevel":26.0}]
    windows=[(first,first+int(span*.40),first+int(span*.40),first+int(span*.60)),
             (first,first+int(span*.60),first+int(span*.60),oos_cut)]
    folds=[]
    for i,(tr0,tr1,va0,va1) in enumerate(windows):
        scored=[]
        for j,p in enumerate(candidates):
            x=run(bundle,a.catalog,out/f"wfa_train_{i}_{j}.json",p,tr0,tr1,1);scored.append((score(x,a.research_mirror),p,x.get("trade_count",0),x.get("status")))
        scored.sort(key=lambda z:z[0],reverse=True);best=scored[0]
        if best[0]==-1e100:raise RuntimeError("NO_VALID_WFA_CANDIDATE")
        # WFA validation of a path-dependent grid must carry inventory from train
        # through the validation segment. Cold-start OOS at va0 would overstate safety.
        v=run(bundle,a.catalog,out/f"wfa_validation_continuous_{i}.json",best[1],tr0,va1,1)
        previous=[pt for pt in v.get("equity",[]) if int(pt["time"])<va0]
        if not previous:raise RuntimeError("WFA_VALIDATION_INHERITED_EQUITY_MISSING")
        initial_val_equity=float(previous[-1]["equity"])
        terminal_val_equity=v.get("runtime_audit",{}).get("last_tick_equity")
        if terminal_val_equity is None:raise RuntimeError("WFA_VALIDATION_TERMINAL_EQUITY_MISSING")
        val_net=float(terminal_val_equity)-initial_val_equity
        val_trades=sum(1 for trade in v.get("trades",[]) if va0<=int(trade["exit_time"])<va1)
        folds.append({"fold":i+1,"train":[tr0,tr1],"validation":[va0,va1],
            "selected_params":best[1],"train_net":best[0],"train_trades":best[2],
            "train_cost_status":best[3],"validation_net":val_net,
            "validation_trades":val_trades,"validation_cost_status":v.get("status"),
            "validation_mode":"CONTINUOUS_HISTORICAL_REPLAY",
            "validation_initial_equity":initial_val_equity,
            "validation_terminal_equity":float(terminal_val_equity)})
    # Path-dependent averaging-down baskets cannot be evaluated by starting OOS flat.
    # Replay selected frozen parameters from the beginning; evaluate only AFTER the
    # pre-registered cutoff, including any inventory inherited across the boundary.
    oos_replay=run(bundle,a.catalog,out/"oos_selected_full_replay.json",
                   folds[-1]["selected_params"],first,last+1,90)
    prior=[x for x in oos_replay.get("equity",[]) if int(x["time"])<oos_cut]
    if not prior:raise RuntimeError("OOS_INHERITED_EQUITY_AT_CUTOFF_MISSING")
    equity_at_cut=float(prior[-1]["equity"])
    terminal=oos_replay.get("runtime_audit",{}).get("last_tick_equity")
    if terminal is None:raise RuntimeError("OOS_TERMINAL_MTM_MISSING")
    oos_trades=[x for x in oos_replay["trades"] if int(x["exit_time"])>=oos_cut]
    oos_record={"mode":"CONTINUOUS_HISTORICAL_REPLAY","net":float(terminal)-equity_at_cut,
        "trades":len(oos_trades),"params":oos_replay.get("params"),
        "status":oos_replay.get("status"),"covered_interval":oos_replay.get("covered_interval"),
        "raw_event_count":oos_replay.get("raw_event_count"),
        "strategy_sha256":oos_replay.get("strategy_sha256"),
        "engine_version":oos_replay.get("engine_version"),
        "oos_cut_ns":oos_cut,"equity_at_cut":equity_at_cut,
        "terminal_equity":float(terminal),"inherited_state":True}
    provenance={"method":"EXPANDING_WINDOW_NAUTILUS_PARAMETER_SELECTION","candidate_count":len(candidates),"selected_params":folds[-1]["selected_params"],
      "train_windows":[x["train"] for x in folds],"validation_windows":[x["validation"] for x in folds],"fold_results":folds}
    provenance["evidence_sha256"]=hashlib.sha256(json.dumps(provenance,sort_keys=True).encode()).hexdigest()
    pinned=json.loads((out/"current_catalog_manifest.json").read_text())
    if a.research_mirror:
        if pinned.get("schema_version")!=4:raise RuntimeError("RESEARCH_MIRROR_EXPECTED_V4")
        gaps=pinned.get("open_hour_gaps",{})
        raw_data_blockers=["THIRD_PARTY_MIRROR_NOT_SOURCE_AUTHENTICATED"]
        if any(gaps.values()):raw_data_blockers.append("MIRROR_UNVERIFIED_OPEN_HOURS")
    else:
        if pinned.get("schema_version")!=3:raise RuntimeError("PRODUCTION_EXPECTED_V3")
        raw_data_blockers=[]
    # The final dashboard describes the FROZEN WFA-SELECTED strategy, not a
    # silently substituted default-parameter baseline.
    runrec=oos_replay
    runrec["parameter_selection_basis"]="WFA_FROZEN_LAST_FOLD;NOT_SOURCE_DEFAULT_UNLESS_IDENTICAL"
    runrec["source_default_rsi_level"]=24.0
    runrec["raw_data_fidelity_blockers"]=raw_data_blockers
    runrec["research_mode"]=bool(a.research_mirror)
    runrec["catalog_quality_evidence"]=pinned
    runrec["catalog_identity"]=[pinned["parts"][name]["catalog_sha256"] for name in "abcd"]
    if len(set(runrec["catalog_identity"]))!=4 or not all(runrec["catalog_identity"]):
        raise RuntimeError("MASTER_CATALOG_INTEGRITY_EVIDENCE_MISSING")
    runrec.update({"initial_balance":1000.0,"source_sha256":sha(source),"strategy_ir_sha256":evidence["strategy_ir_sha256"],
      "generated_strategy_sha256":gsha,"conversion_fidelity":evidence["conversion_fidelity"],"conversion_blockers":evidence["conversion_blockers"],"observed_trading_days":oos_replay["observed_utc_trading_days"],
      "selection_provenance":provenance,"oos_lock_manifest":lock,"wfa_primary_engine":"NautilusTrader BacktestEngine",
      "oos_primary_engine":"NautilusTrader BacktestEngine","oos_selected_result":oos_record})
    result=finalize(runrec,out/"final")
    if a.research_mirror and result["evaluation"]["decision"]=="PASS":raise RuntimeError("RESEARCH_DATA_MUST_NOT_PASS")
    (out/"wfa_evidence.json").write_text(json.dumps({"provenance":provenance,"oos_lock":lock,"oos_selected":runrec["oos_selected_result"]},indent=2))
    print(json.dumps({"decision":result["evaluation"],"metrics":result["metrics"],"wfa":result["wfa"]["status"],"oos":result["oos"]["status"],"mc":result["monte_carlo"]["status"],"dashboard":result["dashboard"]},indent=2,default=str))
if __name__=="__main__":main()
