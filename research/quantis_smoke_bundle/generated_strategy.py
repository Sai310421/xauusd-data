# Phase-5 E2E smoke strategy fixture.
from nautilus_trader.trading.strategy import Strategy
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.objects import Quantity

class GeneratedConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId

class GeneratedStrategy(Strategy):
    def __init__(self,config):
        super().__init__(config);self.instrument=None;self.fired=False
    def on_start(self):
        self.instrument=self.cache.instrument(self.config.instrument_id)
        if self.instrument is None:raise RuntimeError("instrument_not_found")
        self.subscribe_quote_ticks(self.config.instrument_id)
    def on_quote_tick(self,tick):
        if self.fired:return
        self.fired=True
        self.submit_order(self.order_factory.market(instrument_id=self.config.instrument_id,order_side=OrderSide.BUY,quantity=self.instrument.make_qty(0.01)))
