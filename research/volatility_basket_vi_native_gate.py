"""Raw Bid/Ask Nautilus native-fill gate for the Volatility Basket VI lane.

This is deliberately an execution-environment contract, not a profitability
backtest. It proves that a real Nautilus simulated market order is filled from
QuoteTicks before the VI-only basket policy is permitted to report a KPI.

The imported Dukascopy catalog instrument is configured in whole native units.
This probe therefore uses one native unit; it does not claim Exness 0.01-lot
contract or margin parity. That broker-specific adapter is a later gate.
"""
from __future__ import annotations
import argparse, json
from decimal import Decimal
from pathlib import Path
import nautilus_trader
from nautilus_trader.backtest.config import BacktestEngineConfig
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import LoggingConfig, RiskEngineConfig
from nautilus_trader.model import Money, Venue
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy
from research.nautilus_catalog_compat import query_quote_ticks_compat, select_instrument_compat, validate_raw_quote_ticks

SIM = Venue("SIM")
PROBE_NATIVE_UNITS = Decimal("1")

class ProbeConfig(StrategyConfig, frozen=True):
    instrument_id: object
    quantity: Decimal

class NativeFillProbe(Strategy):
    def __init__(self, config: ProbeConfig):
        super().__init__(config)
        self.ticks = 0
        self.submitted = False
        self.close_sent = False

    def on_start(self):
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_quote_tick(self, tick: QuoteTick):
        self.ticks += 1
        if not self.submitted:
            inst = self.cache.instrument(self.config.instrument_id)
            self.submit_order(self.order_factory.market(
                instrument_id=self.config.instrument_id,
                order_side=OrderSide.BUY,
                quantity=inst.make_qty(self.config.quantity),
            ))
            self.submitted = True
        elif self.ticks >= 10 and not self.close_sent:
            self.close_all_positions(self.config.instrument_id)
            self.close_sent = True

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--experiment-id", required=True)
    p.add_argument("--symbol", default="XAUUSD")
    p.add_argument("--output-root", default="results/volatility-basket-vi")
    a=p.parse_args()
    catalog=ParquetDataCatalog(a.catalog)
    raw=validate_raw_quote_ticks(catalog, symbol=a.symbol, min_ticks=10)
    inst=select_instrument_compat(catalog, a.symbol)
    ticks=query_quote_ticks_compat(catalog, identifiers=[inst.id.value])
    engine=BacktestEngine(config=BacktestEngineConfig(
        logging=LoggingConfig(log_level="ERROR"),
        risk_engine=RiskEngineConfig(bypass=True),
    ))
    engine.add_venue(venue=SIM, oms_type=OmsType.HEDGING, account_type=AccountType.MARGIN,
        base_currency=USD, starting_balances=[Money(1000, USD)], default_leverage=Decimal("2000"))
    engine.add_instrument(inst)
    engine.add_data(ticks)
    probe=NativeFillProbe(ProbeConfig(instrument_id=inst.id, quantity=PROBE_NATIVE_UNITS))
    engine.add_strategy(probe)
    engine.run()
    orders=engine.trader.generate_orders_report()
    positions=engine.trader.generate_positions_report()
    out=Path(a.output_root)/a.experiment_id
    out.mkdir(parents=True, exist_ok=True)
    orders.to_csv(out/"orders.csv", index=False)
    positions.to_csv(out/"positions.csv", index=False)
    result={"verification_level":"NAUTILUS_NATIVE_FILL_CONTRACT","strategy":"execution probe only; no VI/Basket KPI",
      "nautilus_version":getattr(nautilus_trader,"__version__","unknown"),"raw_quote_ticks":raw,
      "ticks_replayed":len(ticks),"ticks_seen_by_probe":probe.ticks,"orders_report_rows":len(orders),
      "positions_report_rows":len(positions),"submitted":probe.submitted,"close_sent":probe.close_sent,
      "probe_quantity_native_units":str(PROBE_NATIVE_UNITS),
      "exness_0_01_lot_parity_verified":False,
      "pass":bool(probe.submitted and probe.close_sent and len(orders)>0)}
    (out/"native_fill_contract.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    engine.dispose()
    if not result["pass"]: raise SystemExit("NATIVE_FILL_CONTRACT_FAILED")
    print(json.dumps(result,indent=2))

if __name__=="__main__": main()
