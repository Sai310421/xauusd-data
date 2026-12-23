from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import lzma
import shutil
import struct
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import CurrencyPair
from nautilus_trader.model.objects import Currency, Price, Quantity
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.persistence.wranglers import QuoteTickDataWrangler

REC = struct.Struct('>3i2f')
HEADERS = {'User-Agent': 'raw6x3-nautilus/1.2', 'Accept': '*/*', 'Connection': 'close'}
SIM = Venue('SIM')

SYMBOLS = {
    'XAUUSD': {'pair': 'XAU/USD', 'scale': 1000.0, 'price_precision': 3},
    'EURUSD': {'pair': 'EUR/USD', 'scale': 100000.0, 'price_precision': 5},
    'GBPUSD': {'pair': 'GBP/USD', 'scale': 100000.0, 'price_precision': 5},
    'USDJPY': {'pair': 'USD/JPY', 'scale': 1000.0, 'price_precision': 3},
    'AUDUSD': {'pair': 'AUD/USD', 'scale': 100000.0, 'price_precision': 5},
    'USDCHF': {'pair': 'USD/CHF', 'scale': 100000.0, 'price_precision': 5},
}


def make_instrument(symbol: str, meta: dict) -> CurrencyPair:
    base, quote = meta['pair'].split('/')
    precision = int(meta['price_precision'])
    price_increment = '0.' + ('0' * (precision - 1)) + '1'
    return CurrencyPair(
        instrument_id=InstrumentId(Symbol(symbol), SIM),
        raw_symbol=Symbol(symbol),
        base_currency=Currency.from_str(base),
        quote_currency=Currency.from_str(quote),
        price_precision=precision,
        size_precision=0,
        price_increment=Price.from_str(price_increment),
        size_increment=Quantity.from_int(1),
        ts_event=0,
        ts_init=0,
    )


def iter_days(start: dt.datetime, days: int):
    for i in range(days):
        yield start + dt.timedelta(days=i)


def scheduled_closed_xau(t: dt.datetime) -> bool:
    """Dukascopy XAU: Sun 18:00 to Fri 17:00 America/New_York;
    Mon-Thu daily break 17:00-18:00, DST handled by IANA zoneinfo.
    This is a session rule, not an HTTP 503=missing-data heuristic.
    """
    local=t.astimezone(ZoneInfo("America/New_York"))
    wd=local.weekday()
    return wd==5 or (wd==6 and local.hour<18) or (wd==4 and local.hour>=17) or (wd in (0,1,2,3) and local.hour==17)

def fetch_hour(symbol: str, scale: float, t: dt.datetime):
    if symbol=="XAUUSD" and scheduled_closed_xau(t):
        return [], "SCHEDULED_CLOSED"
    urls = [
        f'https://www.dukascopy.com/datafeed/{symbol}/{t.year}/{t.month-1:02d}/{t.day:02d}/{t.hour:02d}h_ticks.bi5',
        f'https://datafeed.dukascopy.com/datafeed/{symbol}/{t.year}/{t.month-1:02d}/{t.day:02d}/{t.hour:02d}h_ticks.bi5',
    ]
    last = None
    for attempt, delay in enumerate((0.0, 2.0, 6.0, 14.0)):
        if delay:
            time.sleep(delay)
        for url in urls:
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=25) as r:
                    raw = r.read()
                if not raw:
                    last = 204
                    continue
                dec = lzma.decompress(raw)
                if len(dec)%REC.size:raise ValueError("TRUNCATED_BI5_RECORD")
                rows = []
                for i in range(0, len(dec) - REC.size + 1, REC.size):
                    ms, ask_i, bid_i, ask_v, bid_v = REC.unpack_from(dec, i)
                    ts = t + dt.timedelta(milliseconds=ms)
                    ask = ask_i / scale
                    bid = bid_i / scale
                    if ask <= 0 or bid <= 0 or ask < bid:
                        raise ValueError("INVALID_BIDASK_QUOTE")
                    rows.append((ts, bid, ask, float(bid_v), float(ask_v)))
                return rows, 200
            except urllib.error.HTTPError as e:
                last = e.code
                if e.code == 404:
                    return [], 404
                if e.code not in (429, 500, 502, 503, 504):
                    break
            except Exception:
                last = -1
    return [], last


def write_checkpoint(path: Path, record: dict) -> None:
    """Atomically commit a finished day marker; never interpret a torn JSON file as completed."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record,sort_keys=True),encoding="utf-8")
    temporary.replace(path)


def sha256_tree(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if not p.is_file() or p.name == 'catalog_manifest.json':
            continue
        h.update(str(p.relative_to(root)).encode())
        with p.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
    return h.hexdigest()


def drop_symbol_parquet(catalog_path: Path, symbol: str) -> None:
    needle = f'{symbol}.SIM'.lower()
    for p in catalog_path.rglob('*'):
        if p.is_dir() and p.name.lower() == needle:
            shutil.rmtree(p, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2026-07-27')
    ap.add_argument('--days', type=int, default=30)
    ap.add_argument('--catalog', default='catalog/raw_bidask')
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--symbols', nargs='+', default=list(SYMBOLS))
    ap.add_argument('--fresh', action='store_true')
    args = ap.parse_args()

    selected = []
    for s in args.symbols:
        s = s.upper()
        if s not in SYMBOLS:
            raise SystemExit(f'unsupported symbol: {s}')
        if s not in selected:
            selected.append(s)

    start = dt.datetime.fromisoformat(args.start).replace(tzinfo=dt.timezone.utc)
    catalog_path = Path(args.catalog)
    manifest_path = catalog_path / 'catalog_manifest.json'

    if args.fresh and catalog_path.exists():
        shutil.rmtree(catalog_path)
    catalog_path.mkdir(parents=True, exist_ok=True)

    if manifest_path.exists() and not args.fresh:
        m = json.loads(manifest_path.read_text(encoding='utf-8'))
        if (
            m.get('status') == 'COMPLETE'
            and m.get('start') == args.start
            and m.get('days') == args.days
            and set(m.get('symbols', [])) == set(selected)
        ):
            print(json.dumps({'status': 'CATALOG_CACHE_HIT', 'manifest': m}, indent=2))
            return

    catalog = ParquetDataCatalog(str(catalog_path.resolve()))
    instruments = {symbol: make_instrument(symbol, SYMBOLS[symbol]) for symbol in selected}
    if not catalog.instruments():
        catalog.write_data(list(instruments.values()))

    stats = {}
    for symbol in selected:
        meta = SYMBOLS[symbol]
        instrument = instruments[symbol]
        wrangler = QuoteTickDataWrangler(instrument=instrument)
        total_ticks = 0
        status_counts = {}
        hourly_coverage = []
        written_days = 0
        empty_days = 0

        for day in iter_days(start, args.days):
            checkpoint_dir = catalog_path / ".checkpoint" / symbol
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            checkpoint_path = checkpoint_dir / (day.date().isoformat() + ".json")
            if checkpoint_path.exists():
                checkpoint = json.loads(checkpoint_path.read_text())
                if checkpoint.get("status") == "COMPLETE":
                    total_ticks += int(checkpoint["ticks"])
                    written_days += int(checkpoint["ticks"] > 0)
                    empty_days += int(checkpoint["ticks"] == 0)
                    hourly_coverage.extend(checkpoint["hours"])
                    for hour in checkpoint["hours"]:
                        key=str(hour["status"])
                        status_counts[key]=status_counts.get(key,0)+1
                    print("DAY_RESUMED", symbol, day.date(), checkpoint["ticks"],flush=True)
                    continue
                if checkpoint.get("status") == "WRITING":
                    raise RuntimeError("AMBIGUOUS_PARTIAL_PARQUET_WRITE:" + str(checkpoint_path))
            write_checkpoint(checkpoint_path,{"status":"FETCHING","day":str(day.date())})
            hours = [day.replace(hour=h) for h in range(24)]
            rows = []
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
                futs = {ex.submit(fetch_hour, symbol, meta['scale'], h): h for h in hours}
                for fut in as_completed(futs):
                    r, status = fut.result()
                    print(f"HEARTBEAT {symbol} {futs[fut].isoformat()} status={status} ticks={len(r)}", flush=True)
                    if status == 200 and len(r)==0:
                        raise RuntimeError(f"OPEN_HOUR_ZERO_QUOTES:{symbol}:{futs[fut]}")
                    if status not in (200, "SCHEDULED_CLOSED"):
                        raise RuntimeError(f"UNRESOLVED_HOUR {symbol} {futs[fut]} status={status}")
                    hourly_coverage.append({"hour":futs[fut].isoformat(),"status":status,"ticks":len(r)})
                    rows.extend(r)
                    status_counts[str(status)] = status_counts.get(str(status), 0) + 1
            day_hours=sorted([x for x in hourly_coverage if x["hour"].startswith(day.date().isoformat())],key=lambda x:x["hour"])
            if len(day_hours)!=24:raise RuntimeError("HOURLY_COUNT_INCOMPLETE:"+str(day.date()))
            if not rows:
                empty_days += 1
                write_checkpoint(checkpoint_path,{"status":"COMPLETE","ticks":0,"hours":day_hours})
                print("DAY_COMPLETE",symbol,day.date(),"ticks=0",flush=True)
                continue
            rows.sort(key=lambda x: x[0])
            df = pd.DataFrame(rows, columns=['datetime', 'bid_price', 'ask_price', 'bid_size', 'ask_size'])
            df = df.set_index('datetime')
            ticks = wrangler.process(df)
            day_count=len(ticks) if ticks is not None else 0
            if day_count!=len(rows):raise RuntimeError("QUOTE_TICK_LOSS_DURING_WRANGLING:"+str(day.date())+":"+str(len(rows))+":"+str(day_count))
            if day_count:
                write_checkpoint(checkpoint_path,{"status":"WRITING","day":str(day.date())})
                catalog.write_data(ticks)
                total_ticks += day_count
                written_days += 1
            else:
                empty_days += 1
            write_checkpoint(checkpoint_path,{"status":"COMPLETE","ticks":day_count,"hours":day_hours})
            print("DAY_COMPLETE",symbol,day.date(),"ticks=",day_count,"total=",total_ticks,flush=True)

        stats[symbol] = {
            'instrument_id': instrument.id.value,
            'ticks': total_ticks,
            'written_days': written_days,
            'empty_days': empty_days,
            'http_status_counts': status_counts,
            'hourly_coverage': sorted(hourly_coverage,key=lambda x:x['hour']),
        }

    missing = [s for s, v in stats.items() if v['ticks'] <= 0]
    manifest = {
        'status': 'COMPLETE' if not missing else 'INCOMPLETE',
        'data_kind': 'RAW_BIDASK',
        'source': 'Dukascopy BI5 QuoteTick Bid/Ask',
        'venue': 'SIM',
        'symbols': selected,
        'timeframes': ['M1', 'M5', 'M15'],
        'start': args.start,
        'days': args.days,
        'end_exclusive': (start + dt.timedelta(days=args.days)).date().isoformat(),
        'ohlc_resample_used': False,
        'bar_policy': 'Nautilus INTERNAL bars built directly from raw QuoteTick stream; execution remains QuoteTick based',
        'instrument_provider': 'public-model CurrencyPair constructor; no nautilus_trader.testkit dependency',
        'catalog_write_api': 'ParquetDataCatalog.write_data',
        'fetch_policy': 'Dukascopy XAU NY 18:00-17:00 session; scheduled closed skipped; open-hour 404/429/5xx fail after bounded retry',
        'stats': stats,
        'missing_symbols': missing,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    manifest['catalog_sha256'] = sha256_tree(catalog_path)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    if missing:
        raise SystemExit('RAW CATALOG INCOMPLETE: ' + ','.join(missing))


if __name__ == '__main__':
    main()
