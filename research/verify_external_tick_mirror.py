"""Independent audit of third-party Dukascopy tick mirror, never trust README claims."""
from __future__ import annotations
import argparse,collections,csv,gzip,hashlib,json,urllib.request
from pathlib import Path
BASE="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2026/"
PIN="8d99af2b29bb6ad45a7f71501ef873fd38830b04"
def download(url,path):
    h=hashlib.sha256();n=0
    req=urllib.request.Request(url,headers={"User-Agent":"QUANTIS-mirror-independent-audit/1"})
    with urllib.request.urlopen(req,timeout=90) as r,path.open("wb") as f:
        while True:
            b=r.read(1<<20)
            if not b:break
            h.update(b);f.write(b);n+=len(b)
    return h.hexdigest(),n
def audit(weeks,out,pin=PIN):
    out.mkdir(parents=True,exist_ok=True);results=[]
    for week in weeks:
        prefix=f"XAUUSD_2026_w{week:02d}"
        root=BASE+pin+"/data/tick/"+prefix
        zipped=out/(prefix+".csv.gz");sidecar=out/(prefix+".meta.json")
        zh,compressed_bytes=download(root+".csv.gz",zipped)
        mh,_=download(root+".meta.json",sidecar)
        meta=json.loads(sidecar.read_text())
        assert meta["file"]==zipped.name and meta["week_index"]==week
        expected=meta["rows"];by_day=collections.Counter();by_hour=collections.Counter()
        prev=None;bad=0;rows=0;same_timestamp=0;first=None;last=None
        with gzip.open(zipped,"rt",newline="") as src:
            reader=csv.DictReader(src)
            assert reader.fieldnames==["timestamp","ask","bid","ask_volume","bid_volume"],reader.fieldnames
            for rec in reader:
                ts=rec["timestamp"];ask=float(rec["ask"]);bid=float(rec["bid"])
                if not (1000<=bid<=10000 and 1000<=ask<=10000 and ask>=bid):
                    bad+=1
                    if bad<=5:print("INVALID_PRICE",week,ts,bid,ask,flush=True)
                if prev is not None:
                    if ts<prev:raise RuntimeError("NON_MONOTONIC:"+ts)
                    same_timestamp+=int(ts==prev)
                prev=ts;first=first or ts;last=ts;rows+=1
                by_day[ts[:10]]+=1;by_hour[ts[:13]]+=1
                if float(rec["ask_volume"])<0 or float(rec["bid_volume"])<0:raise RuntimeError("NEGATIVE_VOLUME")
        if bad or rows!=expected or compressed_bytes!=meta["compressed_bytes"]:
            raise RuntimeError(f"QUALITY_FAIL week={week} bad={bad} rows={rows} expected={expected} compressed={compressed_bytes} expected_size={meta['compressed_bytes']}")
        for day in meta["days"]:
            if by_day[day["date"]]!=day["ticks"]:
                raise RuntimeError(f"DAY_COUNT_MISMATCH {day['date']}: {by_day[day['date']]}!={day['ticks']}")
        results.append({"week":week,"source_commit":pin,"rows":rows,"sha256":zh,"meta_sha256":mh,"first":first,"last":last,"same_timestamp_count":same_timestamp,"hourly":dict(by_hour)})
        print("MIRROR_WEEK_PASS",week,rows,"same_ts",same_timestamp,"sha256",zh,flush=True)
    (out/"mirror_audit.json").write_text(json.dumps({"source":BASE,"pinned_commit":pin,"weeks":results},indent=2))
    return results
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--week",nargs="+",type=int,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    audit(a.week,a.out)
