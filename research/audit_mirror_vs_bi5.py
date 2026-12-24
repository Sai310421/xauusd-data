"""Compare EVERY tick in selected mirror hours against direct Dukascopy BI5 byte records."""
from __future__ import annotations
import argparse,csv,datetime as dt,gzip,hashlib,json,lzma,struct,time,urllib.request,urllib.error
from pathlib import Path
import pandas as pd
REC=struct.Struct(">3i2f")
SRC="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2026/"
PIN="8d99af2b29bb6ad45a7f71501ef873fd38830b04"
def fetch_bi5(hour):
    day=dt.datetime.fromisoformat(hour)
    file=f"XAUUSD/{day.year}/{day.month-1:02d}/{day.day:02d}/{day.hour:02d}h_ticks.bi5"
    last=None
    for attempt in range(4):
        for endpoint in ["https://www.dukascopy.com/datafeed/","https://datafeed.dukascopy.com/datafeed/"]:
            try:
                req=urllib.request.Request(endpoint+file,headers={"User-Agent":"Mozilla/5.0","Connection":"close"})
                with urllib.request.urlopen(req,timeout=25) as r:b=r.read()
                if not b:raise RuntimeError("EMPTY_PROVIDER_BI5")
                dec=lzma.decompress(b)
                if len(dec)%REC.size:raise ValueError("CORRUPTED_BI5")
                rows=[]
                for i in range(0,len(dec),REC.size):
                    ms,ask,bid,av,bv=REC.unpack_from(dec,i)
                    t=day+dt.timedelta(milliseconds=ms)
                    rows.append((t.strftime("%Y-%m-%d %H:%M:%S.")+f"{t.microsecond//1000:03d}",ask/1000.0,bid/1000.0,float(av),float(bv)))
                return rows,hashlib.sha256(b).hexdigest(),endpoint
            except Exception as e:last=str(e)
        time.sleep(3*(attempt+1))
    raise RuntimeError("DIRECT_PROVIDER_UNAVAILABLE:"+str(last))
def fetch_mirror(hour):
    date=dt.date.fromisoformat(hour[:10]);week=(date-dt.date(2026,1,1)).days//7+1
    url=SRC+PIN+f"/data/tick/XAUUSD_2026_w{week:02d}.csv.gz"
    req=urllib.request.Request(url,headers={"User-Agent":"QUANTIS-parity/1"})
    with urllib.request.urlopen(req,timeout=60) as response:
        data=response.read()
    import io
    rows=[]
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as src:
        for rec in csv.DictReader(io.TextIOWrapper(src,encoding="utf-8",newline="")):
            if rec["timestamp"][:13]==hour.replace("T"," ")[:13]:
                rows.append((rec["timestamp"],float(rec["ask"]),float(rec["bid"]),float(rec["ask_volume"]),float(rec["bid_volume"])))
    return rows,hashlib.sha256(data).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument("--hour",action="append",required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    evidence=[]
    for hour in a.hour:
        original,rawsha,endpoint=fetch_bi5(hour)
        archived,archivesha=fetch_mirror(hour)
        if len(original)==0 or len(original)!=len(archived):
            raise RuntimeError("RAW_COUNT_DIVERGENCE:"+hour+":"+str(len(original))+":"+str(len(archived)))
        for i,(direct,mirror) in enumerate(zip(original,archived)):
            if direct[:3]!=mirror[:3]:
                raise RuntimeError("RAW_TIMESTAMP_OR_PRICE_MISMATCH:"+hour+":"+str(i)+":"+str(direct[:3])+":"+str(mirror[:3]))
            if abs(direct[3]-mirror[3])>1e-5 or abs(direct[4]-mirror[4])>1e-5:
                raise RuntimeError("RAW_VOLUME_MISMATCH:"+hour+":"+str(i))
        print("BI5_MIRROR_ALL_QUOTES_MATCH",hour,len(original),flush=True)
        evidence.append({"hour":hour,"count":len(original),"raw_bi5_sha256":rawsha,
                         "mirror_weekly_sha256":archivesha,"source_endpoint":endpoint,
                         "verified":"ALL_ROWS_TIMESTAMP_PRICE_VOLUME"})
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps({"mirror_source_commit":PIN,"hour_evidence":evidence},indent=2))
if __name__=="__main__":main()
