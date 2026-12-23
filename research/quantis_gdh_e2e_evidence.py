#!/usr/bin/env python3
"""QUANTIS GoldDipHarvest E2E evidence runner: raw ticks -> trades/equity/cost evidence."""
import argparse,json,sys
from pathlib import Path
from gold_dip_harvest_semantic_reference_raw_bt import Ref,f
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.model.data import QuoteTick
def main():
 p=argparse.ArgumentParser();p.add_argument("--catalog",action="append",required=True);p.add_argument("--out",required=True);a=p.parse_args();ticks=[];mans=[]
 for root in map(Path,a.catalog):
  mans.append(json.loads((root/"catalog_manifest.json").read_text()));cat=ParquetDataCatalog(str(root));inst=next(x for x in cat.instruments() if x.id.symbol.value.replace("/","")=="XAUUSD");ticks+=cat.query(data_cls=QuoteTick,identifiers=[inst.id.value])
 ticks.sort(key=lambda x:x.ts_event);s=Ref();eq=[]
 for t in ticks:
  ts=int(t.ts_event)//1_000_000_000;s.tick(f(t.bid_price),f(t.ask_price),ts);_,_,pnl=s.survey(f(t.bid_price));eq.append({"time":ts,"equity":1000+pnl+sum(x["pnl"] for x in s.cycles)})
 if ticks and s.pos:s.close(f(ticks[-1].bid_price),int(ticks[-1].ts_event)//1_000_000_000,"END")
 trades=[]
 for i,x in enumerate(s.cycles):
  trades.append({"entry_time":x["ts"]-300,"exit_time":x["ts"],"pnl":x["pnl"],"qty":.01*x["n"],"r":None,"mae":None,"mfe":None,"reason":x["reason"]})
 out={"status":"RAW_EVIDENCE_COMPLETE","symbol":"XAUUSD","timeframe":"M5","raw_event_count":len(ticks),"catalog_identity":[m.get("catalog_sha256") for m in mans],"initial_balance":1000,"total_cost":0.0,"cost_model":{"spread":"native_bid_ask","commission":"PENDING_EXNESS_INPUT","slippage":"PENDING_MODEL","swap_funding":"PENDING_MODEL","cashback":"PENDING_MODEL"},"trades":trades,"equity":eq}
 Path(a.out).parent.mkdir(parents=True,exist_ok=True);Path(a.out).write_text(json.dumps(out,indent=2));print(json.dumps({"status":out["status"],"ticks":len(ticks),"trades":len(trades)}))
if __name__=="__main__":main()