"""Build research-grade Nautilus Raw Bid/Ask from pinned, independently checked Dukascopy mirror.
The mirror is a secondary redistributor, NEVER silently relabeled as the primary provider.
No OHLC reconstruction, interpolation, deduplication, or synthetic quotes are permitted.
"""
from __future__ import annotations
import argparse, collections, datetime as dt, json, tempfile, re
from pathlib import Path
import pandas as pd
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.persistence.wranglers import QuoteTickDataWrangler
from build_raw_bidask_catalog_duka import make_instrument,SYMBOLS,sha256_tree,scheduled_closed_xau
from verify_external_tick_mirror import audit, PIN

BASE_DATE=dt.date(2026,1,1)
def week_for(day:dt.date)->int:
    if day.year!=2026:raise ValueError("UNSUPPORTED_MIRROR_YEAR")
    return ((day-BASE_DATE).days//7)+1

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--start",required=True)
    ap.add_argument("--days",type=int,required=True)
    ap.add_argument("--catalog",type=Path,required=True)
    ap.add_argument("--chunk",required=True)
    a=ap.parse_args()
    if re.fullmatch(r"[a-z][a-z0-9_-]{0,31}",a.chunk) is None:raise SystemExit("INVALID_CHUNK_IDENTIFIER")
    start=dt.date.fromisoformat(a.start);end=start+dt.timedelta(days=a.days)
    assert a.days>0 and end.year==2026
    root=a.catalog;root.mkdir(parents=True,exist_ok=True)
    man=root/"catalog_manifest.json"
    if man.exists():raise SystemExit("REFUSE_REBUILD_ON_EXISTING_CATALOG")
    weeks=list(range(week_for(start),week_for(end-dt.timedelta(days=1))+1))
    instrument=make_instrument("XAUUSD",SYMBOLS["XAUUSD"])
    catalog=ParquetDataCatalog(str(root.resolve()))
    if not catalog.instruments():catalog.write_data([instrument])
    wrangler=QuoteTickDataWrangler(instrument=instrument)
    event_count=0;actual_first=None;actual_last=None
    day_counts=collections.Counter();hour_counts=collections.Counter()
    archive_manifest=[]
    for week in weeks:
        with tempfile.TemporaryDirectory() as temp:
            temp_path=Path(temp)
            checked=audit([week],temp_path,PIN)[0]
            archive_manifest.append({k:checked[k] for k in ("week","source_commit","rows","sha256","meta_sha256","first","last")})
            zipped=temp_path/f"XAUUSD_2026_w{week:02d}.csv.gz"
            for frame in pd.read_csv(zipped,chunksize=150_000, dtype={"timestamp":"string","ask":"float64","bid":"float64","ask_volume":"float64","bid_volume":"float64"}):
                timestamps=pd.to_datetime(frame["timestamp"],utc=True,format="%Y-%m-%d %H:%M:%S.%f",errors="raise")
                keep=(timestamps>=pd.Timestamp(start,tz="UTC"))&(timestamps<pd.Timestamp(end,tz="UTC"))
                if not keep.any():continue
                frame=frame.loc[keep].copy();timestamps=timestamps.loc[keep]
                if (frame["ask"]<frame["bid"]).any():raise RuntimeError("CROSSED_SPREAD")
                if (frame["ask"]<=0).any() or (frame["bid"]<=0).any():raise RuntimeError("NONPOSITIVE_PRICE")
                df=pd.DataFrame({"bid_price":frame["bid"].values,"ask_price":frame["ask"].values,
                       "bid_size":(frame["bid_volume"]*1_000_000).values,
                       "ask_size":(frame["ask_volume"]*1_000_000).values},
                      index=pd.DatetimeIndex(timestamps))
                if df.index.hasnans:raise RuntimeError("NULL_TIME")
                ticks=wrangler.process(df)
                if len(ticks)!=len(df):raise RuntimeError("TICK_LOSS_DURING_WRANGLING")
                if not ticks:continue
                first=int(ticks[0].ts_event);last=int(ticks[-1].ts_event)
                if actual_last is not None and first<actual_last:raise RuntimeError("ARCHIVE_OUT_OF_ORDER")
                actual_first=first if actual_first is None else min(actual_first,first)
                actual_last=last;event_count+=len(ticks)
                for d,n in timestamps.dt.strftime("%Y-%m-%d").value_counts().items():day_counts[d]+=int(n)
                for h,n in timestamps.dt.strftime("%Y-%m-%dT%H").value_counts().items():hour_counts[h]+=int(n)
                catalog.write_data(ticks)
            print(f"MIRROR_CATALOG_WEEK_COMPLETE chunk={a.chunk} week={week} cum_ticks={event_count}",flush=True)
    if event_count==0:raise RuntimeError("EMPTY_MIRROR_CATALOG")
    hourly=[]
    t=dt.datetime.combine(start,dt.time(),tzinfo=dt.timezone.utc)
    for _ in range(a.days*24):
        stamp=t.strftime("%Y-%m-%dT%H")
        count=hour_counts.get(stamp,0)
        state="MIRROR_QUOTE" if count else ("SCHEDULED_CLOSED" if scheduled_closed_xau(t) else "UNVERIFIED_OPEN_HOUR_EMPTY")
        hourly.append({"hour":t.isoformat(),"status":state,"ticks":int(count)})
        t+=dt.timedelta(hours=1)
    unresolved=[x["hour"] for x in hourly if x["status"]=="UNVERIFIED_OPEN_HOUR_EMPTY"]
    m={"status":"COMPLETE","quality_grade":"RESEARCH_NEEDS_HOLIDAY_COVERAGE_RECONCILIATION" if unresolved else "ARCHIVE_VERIFIED",
       "data_kind":"RAW_BIDASK","source":"Dukascopy BI5 via independent third-party 2026 weekly CSV.gz mirror",
       "source_repo":"Touhid-HZ/xauusd-tick-data-2026","source_commit":PIN,
       "ohlc_resample_used":False,"deduplicate_used":False,"fill_missing_used":False,
       "start":a.start,"days":a.days,"end_exclusive":end.isoformat(),
       "chunk":a.chunk,"instrument_id":instrument.id.value,"symbols":["XAUUSD"],
       "ticks":event_count,"utc_trading_days_present":len(day_counts),
       "first_ts_ns":actual_first,"last_ts_ns":actual_last,
       "stats":{"XAUUSD":{"ticks":event_count,"hourly_coverage":hourly}},
       "unverified_open_hours":unresolved,"archive_sha256":archive_manifest,
       "bidask_size_policy":"indicative source volumes in millions converted to nominal units; not exchange traded volume"}
    man.write_text(json.dumps(m,indent=2))
    m["catalog_sha256"]=sha256_tree(root)
    man.write_text(json.dumps(m,indent=2))
    print(json.dumps({"status":m["status"],"quality_grade":m["quality_grade"],"ticks":event_count,
       "unverified_open_hours":len(unresolved),"catalog_sha256":m["catalog_sha256"]},indent=2),flush=True)
if __name__=="__main__":main()
