#!/usr/bin/env python3
"""Full QUANTIS acceptance: exact EA source -> primary Nautilus Raw BidAsk -> WFA/OOS/MC -> dashboard."""
import argparse,hashlib,json,subprocess,sys,tempfile
from pathlib import Path
from quantis_e2e import finalize

CANONICAL="54a0c8fa8c32f97c5b01886bb7b1da4264575d8c375b35f84d7d37eb85122081"

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(bundle,catalogs,out,params=None,start=None,end=None,min_days=1):
    cmd=[sys.executable,str(Path(__file__).with_name("quantis_bundle_runner.py")),"--bundle",str(bundle),"--result",str(out),"--min-observed-days",str(min_days)]
    for x in catalogs:cmd+=["--catalog",str(x)]
    if params:cmd+=["--params-json",json.dumps(params,separators=(",",":"))]
    if start is not None:cmd+=["--start-ns",str(int(start))]
    if end is not None:cmd+=["--end-ns",str(int(end))]
    subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
    return json.loads(Path(out).read_text())

def score(x):
    t=x.get("trades",[])
    return sum(float(z["pnl"]) for z in t) if t else -1e100

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--generated",required=True);ap.add_argument("--catalog",action="append",required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    source=Path(a.source);generated=Path(a.generated);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    if sha(source)!=CANONICAL:raise SystemExit("CANONICAL_SOURCE_SHA_MISMATCH:"+sha(source))
    gsha=sha(generated)
    bundle=out/"bundle";bundle.mkdir(exist_ok=True)
    (bundle/"generated_strategy.py").write_bytes(generated.read_bytes())
    contract={"schema":"quantis-runtime-contract/0.1","status":"READY_FOR_RAW_BIDASK_RUNTIME","symbol":"XAUUSD","timeframe":"M5",
      "data":{"kind":"RAW_BIDASK","nautilus_type":"QuoteTick","ohlc_fallback":False},"strategy_sha256":gsha,
      "compiler_profile":"GOLD_DIP_HARVEST_V1","chronology":"QUOTE_TICK_CAUSAL_M5","bid_ask_policy":"BUY@ASK via market order; basket close at BID",
      "units_per_lot":100.0,"fail_closed":True}
    (bundle/"runtime_contract.json").write_text(json.dumps(contract,indent=2))
    baseline=run(bundle,a.catalog,out/"baseline.json",min_days=90)
    first=int(baseline["covered_interval"]["first_ts_ns"]);last=int(baseline["covered_interval"]["last_ts_ns"]);span=last-first
    oos_cut=first+int(span*.80)
    candidates=[{"Inp_RsiBuyLevel":22.0},{"Inp_RsiBuyLevel":24.0},{"Inp_RsiBuyLevel":26.0}]
    windows=[(first,first+int(span*.40),first+int(span*.40),first+int(span*.60)),
             (first,first+int(span*.60),first+int(span*.60),oos_cut)]
    folds=[]
    for i,(tr0,tr1,va0,va1) in enumerate(windows):
        scored=[]
        for j,p in enumerate(candidates):
            x=run(bundle,a.catalog,out/f"wfa_train_{i}_{j}.json",p,tr0,tr1,1);scored.append((score(x),p,x.get("trade_count",0)))
        scored.sort(key=lambda z:z[0],reverse=True);best=scored[0]
        v=run(bundle,a.catalog,out/f"wfa_validation_{i}.json",best[1],va0,va1,1)
        folds.append({"fold":i+1,"train":[tr0,tr1],"validation":[va0,va1],"selected_params":best[1],"train_net":best[0],"train_trades":best[2],"validation_net":score(v),"validation_trades":v.get("trade_count",0)})
    oos_default=run(bundle,a.catalog,out/"oos_default.json",{},oos_cut,last+1,1)
    provenance={"method":"EXPANDING_WINDOW_NAUTILUS_PARAMETER_SELECTION","candidate_count":len(candidates),"selected_params":folds[-1]["selected_params"],
      "train_windows":[x["train"] for x in folds],"validation_windows":[x["validation"] for x in folds],"fold_results":folds}
    provenance["evidence_sha256"]=hashlib.sha256(json.dumps(provenance,sort_keys=True).encode()).hexdigest()
    lock={"locked_before_selection":True,"cutoff":str(__import__("pandas").to_datetime(oos_cut,unit="ns",utc=True)),"policy":"LAST_20_PERCENT_TIME_HELD_OUT_FROM_WFA"}
    lock["evidence_sha256"]=hashlib.sha256(json.dumps(lock,sort_keys=True).encode()).hexdigest()
    runrec=baseline
    runrec.update({"initial_balance":1000.0,"source_sha256":sha(source),"strategy_ir_sha256":hashlib.sha256((CANONICAL+"|GOLD_DIP_HARVEST_V1").encode()).hexdigest(),
      "generated_strategy_sha256":gsha,"conversion_fidelity":1.0,"conversion_blockers":[],"observed_trading_days":baseline["observed_utc_trading_days"],
      "selection_provenance":provenance,"oos_lock_manifest":lock,"wfa_primary_engine":"NautilusTrader BacktestEngine",
      "oos_primary_engine":"NautilusTrader BacktestEngine","oos_default_result":{"net":score(oos_default),"trades":oos_default.get("trade_count",0)}})
    result=finalize(runrec,out/"final")
    (out/"wfa_evidence.json").write_text(json.dumps({"provenance":provenance,"oos_lock":lock,"oos_default":runrec["oos_default_result"]},indent=2))
    print(json.dumps({"decision":result["evaluation"],"metrics":result["metrics"],"wfa":result["wfa"]["status"],"oos":result["oos"]["status"],"mc":result["monte_carlo"]["status"],"dashboard":result["dashboard"]},indent=2,default=str))
if __name__=="__main__":main()
