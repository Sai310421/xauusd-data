"""VI-only XAUUSD Raw Bid/Ask baseline for NautilusTrader.

This runner is intentionally a baseline, not the final basket AI. It uses only:
high-volatility hanging candles, RSI(10), ATR(14), body-only Volume Imbalance,
and raw QuoteTick fills. No OHLC fill fallback is allowed.
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from dataclasses import asdict, dataclass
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

from research.nautilus_catalog_compat import (
    query_quote_ticks_compat,
    select_instrument_compat,
    validate_raw_quote_ticks,
)

SIM = Venue("SIM")
NATIVE_QTY = Decimal("1")
NS_PER_MINUTE = 60_000_000_000


@dataclass
class Candle:
    minute: int
    open: float
    high: float
    low: float
    close: float


@dataclass
class SignalEvent:
    minute: int
    direction: str
    rsi10: float
    atr14: float
    vi_direction: str | None


class BaselineConfig(StrategyConfig, frozen=True):
    instrument_id: object
    quantity: Decimal
    max_hold_minutes: int = 12


def _rsi(closes: list[float], period: int = 10) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = 0.0, 0.0
    for prev, cur in zip(closes[-period - 1:-1], closes[-period:]):
        delta = cur - prev
        gains += max(delta, 0.0)
        losses += max(-delta, 0.0)
    if losses == 0:
        return 100.0 if gains else 50.0
    rs = (gains / period) / (losses / period)
    return 100.0 - 100.0 / (1.0 + rs)


def _atr(candles: list[Candle], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    true_ranges = []
    for prev, cur in zip(candles[-period - 1:-1], candles[-period:]):
        true_ranges.append(max(cur.high - cur.low, abs(cur.high - prev.close), abs(cur.low - prev.close)))
    return sum(true_ranges) / period


def _body_vi(previous: Candle, current: Candle) -> str | None:
    prev_lo, prev_hi = sorted((previous.open, previous.close))
    cur_lo, cur_hi = sorted((current.open, current.close))
    if cur_lo > prev_hi:
        return "UP"
    if cur_hi < prev_lo:
        return "DOWN"
    return None


class VIBaseline(Strategy):
    def __init__(self, config: BaselineConfig):
        super().__init__(config)
        self.current: Candle | None = None
        self.candles: deque[Candle] = deque(maxlen=64)
        self.opened_minute: int | None = None
        self.events: list[SignalEvent] = []
        self.orders_submitted = 0

    def on_start(self):
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_quote_tick(self, tick: QuoteTick):
        mid = (tick.bid_price.as_double() + tick.ask_price.as_double()) / 2.0
        minute = int(tick.ts_event) // NS_PER_MINUTE
        if self.current is None:
            self.current = Candle(minute, mid, mid, mid, mid)
            return
        if minute == self.current.minute:
            self.current.high = max(self.current.high, mid)
            self.current.low = min(self.current.low, mid)
            self.current.close = mid
            return

        finished = self.current
        self.candles.append(finished)
        self.current = Candle(minute, mid, mid, mid, mid)
        self._on_completed_candle(finished)

    def _on_completed_candle(self, finished: Candle):
        if self.opened_minute is not None and finished.minute - self.opened_minute >= self.config.max_hold_minutes:
            self.close_all_positions(self.config.instrument_id)
            self.opened_minute = None

        candles = list(self.candles)
        rsi10 = _rsi([x.close for x in candles])
        atr14 = _atr(candles)
        if rsi10 is None or atr14 is None or atr14 <= 0 or len(candles) < 2 or self.opened_minute is not None:
            return

        body = abs(finished.close - finished.open)
        lower_wick = min(finished.open, finished.close) - finished.low
        upper_wick = finished.high - max(finished.open, finished.close)
        high_volatility = (finished.high - finished.low) >= atr14
        vi_direction = _body_vi(candles[-2], finished)

        direction: OrderSide | None = None
        if high_volatility and lower_wick >= max(body * 1.5, atr14 * 0.10) and upper_wick <= max(body, atr14 * 0.25) and rsi10 <= 35:
            direction = OrderSide.BUY
        elif high_volatility and upper_wick >= max(body * 1.5, atr14 * 0.10) and lower_wick <= max(body, atr14 * 0.25) and rsi10 >= 65:
            direction = OrderSide.SELL

        if direction is not None:
            inst = self.cache.instrument(self.config.instrument_id)
            self.submit_order(self.order_factory.market(
                instrument_id=self.config.instrument_id,
                order_side=direction,
                quantity=inst.make_qty(self.config.quantity),
            ))
            self.opened_minute = finished.minute
            self.orders_submitted += 1
            self.events.append(SignalEvent(
                minute=finished.minute,
                direction="BUY" if direction == OrderSide.BUY else "SELL",
                rsi10=rsi10,
                atr14=atr14,
                vi_direction=vi_direction,
            ))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--symbol", default="XAUUSD")
    parser.add_argument("--output-root", default="results/volatility-basket-vi")
    args = parser.parse_args()

    catalog = ParquetDataCatalog(args.catalog)
    raw = validate_raw_quote_ticks(catalog, symbol=args.symbol, min_ticks=10)
    instrument = select_instrument_compat(catalog, args.symbol)
    ticks = query_quote_ticks_compat(catalog, identifiers=[instrument.id.value])

    engine = BacktestEngine(config=BacktestEngineConfig(
        logging=LoggingConfig(log_level="ERROR"),
        risk_engine=RiskEngineConfig(bypass=True),
    ))
    engine.add_venue(
        venue=SIM, oms_type=OmsType.HEDGING, account_type=AccountType.MARGIN,
        base_currency=USD, starting_balances=[Money(1000, USD)],
        default_leverage=Decimal("2000"),
    )
    engine.add_instrument(instrument)
    engine.add_data(ticks)
    strategy = VIBaseline(BaselineConfig(instrument_id=instrument.id, quantity=NATIVE_QTY))
    engine.add_strategy(strategy)
    engine.run()

    output = Path(args.output_root) / args.experiment_id
    output.mkdir(parents=True, exist_ok=True)
    orders = engine.trader.generate_orders_report()
    positions = engine.trader.generate_positions_report()
    orders.to_csv(output / "orders.csv", index=False)
    positions.to_csv(output / "positions.csv", index=False)
    (output / "signals.json").write_text(json.dumps([asdict(x) for x in strategy.events], indent=2), encoding="utf-8")
    result = {
        "status": "COMPLETED",
        "verification_level": "RAW_BIDASK_NAUTILUS_BASELINE",
        "scope": "VI-only baseline; not basket AI or Exness parity",
        "nautilus_version": getattr(nautilus_trader, "__version__", "unknown"),
        "raw_quote_ticks": raw,
        "ticks_replayed": len(ticks),
        "signals": len(strategy.events),
        "orders_submitted": strategy.orders_submitted,
        "orders_report_rows": len(orders),
        "positions_report_rows": len(positions),
        "native_quantity": str(NATIVE_QTY),
        "ohlc_fill_fallback_used": False,
    }
    (output / "backtest_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    engine.dispose()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
