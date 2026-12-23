"""Generic QUANTIS bundle runner for xauusd-data.
Consumes a Phase-4 bundle and the repository-local Raw Bid/Ask catalog.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json
from pathlib import Path
from nautilus_trader.backtest.engine import BacktestEngine,BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.identifiers import Venue,InstrumentId
from nautilus_trader.model.objects import Money
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.enums import AccountType,OmsType
from nautilus_trader.persistence.catalog import ParquetDataCatalog

def sha256(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--bundle",required=True);ap.add_argument("--catalog",required=True);ap.add_argument("--result",required=True);a=ap.parse_args()
    b=Path(a.bundle);c=json.loads((b/"runtime_contract.json").read_text())
    if c.get("status")!="READY_FOR_RAW_BIDASK_RUNTIME" or c["data"].get("ohlc_fallback") is not False:raise SystemExit("CONTRACT_FAIL_CLOSED")
    sp=b/"generated_strategy.py"
    if sha256(sp)!=c["strategy_sha256"]:raise SystemExit("STRATEGY_SHA_MISMATCH")
    cat=ParquetDataCatalog(a.catalog)
    instruments=cat.instruments()
    matches=[x for x in instruments if c["symbol"] in str(x.id)]
    if not matches:raise SystemExit("INSTRUMENT_NOT_FOUND")
    inst=matches[0];ticks=cat.query(data_cls=QuoteTick,identifiers=[str(inst.id)])
    if not ticks:raise SystemExit("NO_RAW_QUOTE_TICKS")
    spec=importlib.util.spec_from_file_location("quantis_generated",sp);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    engine=BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="WARNING")))
    venue=inst.id.venue
    engine.add_venue(venue=venue,oms_type=OmsType.HEDGING,account_type=AccountType.MARGIN,base_currency=USD,starting_balances=[Money(1000,USD)])
    engine.add_instrument(inst);engine.add_data(ticks)
    cfg=m.GeneratedConfig(instrument_id=inst.id);strategy=m.GeneratedStrategy(cfg)
    engine.add_strategy(strategy);engine.run()
    out={"status":"NAUTILUS_RAW_BIDASK_EXECUTED","symbol":c["symbol"],"timeframe":c["timeframe"],"ticks":len(ticks),"strategy_sha256":c["strategy_sha256"]}
    p=Path(a.result);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2))
if __name__=="__main__":main()
