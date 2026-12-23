#!/usr/bin/env python3
"""GoldDipHarvest semantic reference runner on Nautilus Raw Bid/Ask QuoteTicks.
Faithful reference for Phase-5 compiler parity; this is NOT the generic compiler output.
It preserves the MQL basket semantics so generated strategy can be diff-tested against it.
"""
from __future__ import annotations
import argparse,json,math
from pathlib import Path
from collections import deque
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.model.data import QuoteTick

def f(x): return float(x.as_double()) if hasattr(x,"as_double") else float(x)
def rsi_wilder(c,p):
    if len(c)<p+2:return None
    d=[c[i]-c[i-1] for i in range(1,len(c))]
    u=[max(x,0.0) for x in d]; dn=[max(-x,0.0) for x in d]
    au=sum(u[:p])/p; ad=sum(dn[:p])/p
    for x,y in zip(u[p:],dn[p:]): au=(au*(p-1)+x)/p; ad=(ad*(p-1)+y)/p
    return 100.0 if ad==0 else 100-100/(1+au/ad)
def atr_wilder(h,l,c,p):
    if len(c)<p+1:return None
    tr=[max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(1,len(c))]
    if len(tr)<p:return None
    a=sum(tr[:p])/p
    for x in tr[p:]:a=(a*(p-1)+x)/p
    return a
class Ref:
    def __init__(self):
        self.rp=5;self.rl=24.;self.ap=108;self.am=2.5;self.maxp=200;self.growth=1.15;self.ma=288
        self.lot=.01;self.contract=100.;self.pos=[];self.bars=[];self.cur=None;self.cycles=[];self.max_pos=0
    def survey(self,bid):
        return (len(self.pos),min((x for x in self.pos),default=0.0),sum((bid-x)*self.contract*self.lot for x in self.pos))
    def close(self,bid,ts,why):
        n,lo,p=self.survey(bid)
        if n:self.cycles.append({"ts":ts,"n":n,"pnl":p,"reason":why})
        self.pos.clear()
    def closed_bar(self,bid,ask,ts):
        c=[x[3] for x in self.bars];h=[x[1] for x in self.bars];l=[x[2] for x in self.bars]
        n,lowest,profit=self.survey(bid)
        if n and profit>0:self.close(bid,ts,"TOTAL_POSITIVE");return
        if n>=self.maxp or len(c)<self.ma+3:return
        r1=rsi_wilder(c[:-1],self.rp);r0=rsi_wilder(c[:-2],self.rp)
        if r1 is None or r0 is None:return
        crossed=r1<self.rl and r0>=self.rl
        if n==0:
            if not crossed:return
            sma=sum(c[-self.ma-1:-1])/self.ma
            if bid<sma:return
        elif r1>=self.rl:return
        if n:
            a=atr_wilder(h[:-1],l[:-1],c[:-1],self.ap)
            if not a or a<=0:return
            need=a*self.am*(self.growth**(n-1) if self.growth>1 else 1)
            if lowest-ask<need:return
        self.pos.append(ask);self.max_pos=max(self.max_pos,len(self.pos))
    def tick(self,bid,ask,ts):
        bucket=(ts//300)*300
        if self.cur is None:self.cur=[bucket,bid,bid,bid]
        elif bucket!=self.cur[0]:
            self.bars.append(tuple(self.cur));self.bars=self.bars[-800:]
            self.closed_bar(bid,ask,ts);self.cur=[bucket,bid,bid,bid]
        else:self.cur[1]=max(self.cur[1],bid);self.cur[2]=min(self.cur[2],bid);self.cur[3]=bid
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--catalog",action="append",required=True);ap.add_argument("--experiment-id",required=True);a=ap.parse_args()
    ticks=[];mans=[]
    for root in map(Path,a.catalog):
        mans.append(json.loads((root/"catalog_manifest.json").read_text()));cat=ParquetDataCatalog(str(root));inst=next(x for x in cat.instruments() if x.id.symbol.value.replace("/","")=="XAUUSD");ticks+=cat.query(data_cls=QuoteTick,identifiers=[inst.id.value])
    ticks.sort(key=lambda x:x.ts_event);s=Ref()
    for t in ticks:s.tick(f(t.bid_price),f(t.ask_price),int(t.ts_event)//1_000_000_000)
    if ticks and s.pos:s.close(f(ticks[-1].bid_price),int(ticks[-1].ts_event)//1_000_000_000,"END")
    p=[x["pnl"] for x in s.cycles];w=sum(x for x in p if x>0);loss=-sum(x for x in p if x<0)
    out={"status":"COMPLETE","verification":"GOLD_DIP_HARVEST_SEMANTIC_REFERENCE_RAW_BIDASK","raw_ticks":len(ticks),"cycles":len(p),"net_usd":sum(p),"wr_pct":100*sum(x>0 for x in p)/len(p) if p else 0,"pf":w/loss if loss else None,"max_positions":s.max_pos,"catalogs":[m.get("catalog_sha256") for m in mans],"limitations":["Reference parity oracle; generic compiler output must match this before promotion.","Swap, commission and margin-stop gate not modeled in this parity oracle."]}
    path=Path("results/quantis-gdh")/a.experiment_id/"summary.json";path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2))
if __name__=="__main__":main()
