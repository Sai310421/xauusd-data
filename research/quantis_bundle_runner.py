"""QUANTIS generated-strategy Nautilus Raw Bid/Ask runner.
Primary evidence comes from the compiled strategy executed by Nautilus, never the reference oracle.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,importlib.metadata,json
from decimal import Decimal
from pathlib import Path
import nautilus_trader
from nautilus_trader.backtest.engine import BacktestEngine,BacktestEngineConfig
from nautilus_trader.config import LoggingConfig,RiskEngineConfig
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.objects import Money,Quantity
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.enums import AccountType,OmsType,BookType
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from exness_rollover import crossed_metal_rollovers
from quantis_bundle_integrity import verify_bundle
def sha256(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def num(x):return float(x.as_double()) if hasattr(x,"as_double") else float(x)
def l1(xs):
 one=Quantity.from_int(1)
 return [QuoteTick(instrument_id=t.instrument_id,bid_price=t.bid_price,ask_price=t.ask_price,
  bid_size=one if num(t.bid_size)<=0 else t.bid_size,ask_size=one if num(t.ask_size)<=0 else t.ask_size,
  ts_event=t.ts_event,ts_init=t.ts_init) if num(t.bid_size)<=0 or num(t.ask_size)<=0 else t for t in xs]
def main():
 ap=argparse.ArgumentParser();ap.add_argument("--bundle",required=True);ap.add_argument("--catalog",action="append",required=True);ap.add_argument("--result",required=True);ap.add_argument("--min-observed-days",type=int,default=90);ap.add_argument("--params-json",default="{}");ap.add_argument("--start-ns",type=int);ap.add_argument("--end-ns",type=int);a=ap.parse_args()
 b=Path(a.bundle);bundle_evidence=verify_bundle(b);c=json.loads((b/"runtime_contract.json").read_text());sp=b/"generated_strategy.py"
 if c.get("status")!="READY_FOR_RAW_BIDASK_RUNTIME" or c["data"].get("ohlc_fallback") is not False:raise SystemExit("CONTRACT_FAIL_CLOSED")
 if sha256(sp)!=c["strategy_sha256"]:raise SystemExit("STRATEGY_SHA_MISMATCH")
 # Read only metadata up front; all quote batches are bounded and replayed once.
 mans=[];catalogs=[];inst=None
 for root in map(Path,a.catalog):
  man=json.loads((root/"catalog_manifest.json").read_text())
  if man.get("status")!="COMPLETE" or man.get("data_kind")!="RAW_BIDASK" or man.get("ohlc_resample_used") is not False:raise SystemExit("INVALID_RAW_CATALOG")
  cat=ParquetDataCatalog(str(root));i=next((x for x in cat.instruments() if c["symbol"] in str(x.id)),None)
  if i is None:raise SystemExit("INSTRUMENT_NOT_FOUND")
  if inst is not None and str(inst.id)!=str(i.id):raise SystemExit("INSTRUMENT_MISMATCH")
  inst=inst or i;mans.append(man);catalogs.append((cat,man))
 minimum=min(int(m["first_ts_ns"]) for m in mans)
 maximum=max(int(m["last_ts_ns"]) for m in mans)+1
 first_bound=max(minimum,a.start_ns if a.start_ns is not None else minimum)
 end_bound=min(maximum,a.end_ns if a.end_ns is not None else maximum)
 if end_bound<=first_bound:raise SystemExit("NO_RAW_QUOTE_TICKS")
 spec=importlib.util.spec_from_file_location("quantis_generated",sp);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 engine=BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="WARNING"),risk_engine=RiskEngineConfig(bypass=True)))
 engine.add_venue(venue=inst.id.venue,oms_type=OmsType.HEDGING,account_type=AccountType.MARGIN,book_type=BookType.L1_MBP,base_currency=USD,starting_balances=[Money(1000,USD)],default_leverage=Decimal("2000"))
 engine.add_instrument(inst);upl=c.get("units_per_lot")
 if upl is None or float(upl)<=0:raise SystemExit("UNITS_PER_LOT_MISSING")
 try: cfg=m.GeneratedConfig(instrument_id=inst.id,units_per_lot=float(upl))
 except TypeError: cfg=m.GeneratedConfig(instrument_id=inst.id)
 params=json.loads(a.params_json);strategy=m.GeneratedStrategy(cfg,params=params);engine.add_strategy(strategy)
 day_ns=86_400_000_000_000
 current=(first_bound//day_ns)*day_ns
 observed_dates=set();event_count=0;actual_first=None;actual_last=None;zero_size_quote_count=0
 while current<end_bound:
  lo=max(current,first_bound);hi=min(current+day_ns,end_bound)
  batch=[]
  for cat,man in catalogs:
   if int(man["last_ts_ns"])<lo or int(man["first_ts_ns"])>=hi:continue
   try:
    q=cat.query(data_cls=QuoteTick,identifiers=[inst.id.value],start=lo,end=hi-1)
   except (ValueError,AssertionError) as exc:
    if "No rows found" in str(exc) or "No data found" in str(exc):q=[]
    else:raise
   batch.extend(x for x in q if lo<=int(x.ts_event)<hi)
  if batch:
   batch.sort(key=lambda x:(int(x.ts_init),int(x.ts_event)))
   actual_first=int(batch[0].ts_event) if actual_first is None else min(actual_first,int(batch[0].ts_event))
   actual_last=int(batch[-1].ts_event) if actual_last is None else max(actual_last,int(batch[-1].ts_event))
   event_count+=len(batch);observed_dates.add(current//day_ns)
   zero_size_quote_count+=sum(1 for quote in batch if num(quote.bid_size)<=0 or num(quote.ask_size)<=0)
   engine.add_data(l1(batch));engine.run(streaming=True);engine.clear_data()
   print(f"BT_DAY_COMPLETE day_ns={current} ticks={len(batch)} cumulative={event_count}",flush=True)
  current+=day_ns
 engine.end()
 observed=len(observed_dates)
 if event_count<=0:raise SystemExit("NO_RAW_QUOTE_TICKS")
 if observed<a.min_observed_days:raise SystemExit(f"INSUFFICIENT_TRADING_DAYS:{observed}<{a.min_observed_days}")
 out={"status":"NAUTILUS_RAW_BIDASK_EXECUTED","engine":"NautilusTrader BacktestEngine","engine_version":importlib.metadata.version("nautilus_trader"),
  "symbol":c["symbol"],"timeframe":c["timeframe"],"raw_event_count":event_count,"synthetic_l1_size_quote_count":zero_size_quote_count,"observed_utc_trading_days":observed,"minimum_observed_days_required":a.min_observed_days,
  "requested_interval_ns":{"start":a.start_ns,"end":a.end_ns},
  "source_sha256":bundle_evidence["source_sha256"],"strategy_ir_sha256":bundle_evidence["strategy_ir_sha256"],
  "strategy_sha256":c["strategy_sha256"],"generated_strategy_sha256":bundle_evidence["generated_strategy_sha256"],
  "semantic_equivalence":bundle_evidence["semantic_equivalence"],"bundle_integrity_status":bundle_evidence["status"],"catalog_identity":[x.get("catalog_sha256") for x in mans],
  "covered_interval":{"first_ts_ns":actual_first,"last_ts_ns":actual_last},
  "compiler_profile":c.get("compiler_profile"),"units_per_lot":float(upl),"params":params,"runtime_audit":getattr(strategy,"audit",{}),"trades":getattr(strategy,"trade_audit",[]),"entry_events":getattr(strategy,"entry_audit",[]),"equity":getattr(strategy,"equity_audit",[])}
 trades=out["trades"];out["order_count"]=out["runtime_audit"].get("orders_submitted",0);out["fill_count"]=out["runtime_audit"].get("fills",0);out["trade_count"]=len(trades)
 out["total_cost"]=sum(float(x.get("commission",0))+float(x.get("slippage",0))+float(x.get("swap",0)) for x in trades)
 if not out["equity"]:
  raise SystemExit("MARK_TO_MARKET_EQUITY_MISSING")
 # Downstream metrics require chronological mark-to-market equity, not close-only balance snapshots.
 out["equity"].sort(key=lambda x:int(x["time"]))
 out["execution_assumptions"]={
  "raw_zero_size_quote_count":zero_size_quote_count,
  "synthetic_one_unit_quote_size_if_zero":zero_size_quote_count>0,
  "risk_engine_bypass":True,
  "broker":"EXNESS_BROKER_CONFIGURATION_NOT_REPLAYED",
  "margin_model":"NAUTILUS_SIM_HEDGING_LEVERAGE_2000_FIXED",
  "high_margin_requirements_modelled":False,
  "execution_equivalence_to_mt5":False,
  "slippage":"SIMULATED_NOT_LIVE_BROKER_FILLS"}
 out["cost_model"]={"spread":"RAW_BIDASK_NATIVE","commission_per_lot_side":12.0,"slippage":"SIMULATED_FILL_MINUS_TRIGGER_TOUCH","swap":"0_ONLY_WHEN_NO_EXNESS_STANDARD_ROLLOVER;OTHERWISE_BLOCK","rebates_in_performance":False}
 # Conservative proxy only: broker rollover schedule is not registered. Any UTC-date-spanning basket is blocked rather than assuming zero swap.
 rollover_events=set(event for trade in trades for event in crossed_metal_rollovers(trade["entry_time"],trade["exit_time"]))
 open_basket=getattr(strategy,"_basket",None)
 if open_basket is not None and open_basket.get("entries") and actual_last is not None:
  rollover_events.update(crossed_metal_rollovers(open_basket["entry_ts"],actual_last))
 rollover_events=sorted(rollover_events)
 crosses_rollover=bool(rollover_events)
 out["swap_gate"]={"ready":not crosses_rollover,"crosses_rollover":crosses_rollover,"standard_rollover_events":rollover_events,
                   "schedule_source":"https://get.exness.help/hc/en-us/articles/360014709151-About-swap",
                   "rate_source":"MISSING_IF_ROLLOVER","account_swap_free_status":"NOT_ASSUMED"}
 if crosses_rollover:out["status"]="BLOCKED_SWAP_SCHEDULE_REQUIRED"
 p=Path(a.result);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(out,indent=2));print(json.dumps({"status":out["status"],"raw_event_count":out["raw_event_count"],"trade_count":out["trade_count"]}),flush=True)
if __name__=="__main__":main()
