"""Incremental, no-overwrite XAUUSD Raw BidAsk catalog plan.

Only produces a deterministic plan until every new pinned source archive has
passed independent per-row verification. Never mutate an existing Master.
"""
from __future__ import annotations
import argparse,datetime as dt,hashlib,json,urllib.request
from pathlib import Path
PIN="8d99af2b29bb6ad45a7f71501ef873fd38830b04"
SRC="https://raw.githubusercontent.com/Touhid-HZ/xauusd-tick-data-2026/"
def plan(index:dict,status:dict,source_pin=PIN,days_per_chunk=32):
    if index.get("status")!="RESEARCH_NOT_CERTIFIED":raise ValueError("MASTER_SNAPSHOT_STATUS_UNKNOWN")
    if index.get("source_git_commit")!=source_pin:raise ValueError("SOURCE_PIN_CHANGED_EXTERNAL_REVIEW_REQUIRED")
    dates=[]
    for key,item in index.get("chunks",{}).items():
        start=dt.date.fromisoformat(item["first_date"])
        dates.append((start,start+dt.timedelta(days=int(item["calendar_days"])),key))
    if not dates or len(dates)!=4:raise ValueError("FOUR_BASE_PARTITIONS_REQUIRED")
    dates.sort()
    for a,b in zip(dates,dates[1:]):
        if a[1]!=b[0]:raise ValueError("CURRENT_MASTER_HAS_GAP_OR_OVERLAP")
    last=dates[-1][1]
    src_end=dt.date.fromisoformat(status["coverage"]["to_exclusive"])
    if src_end<=last:raise ValueError("NO_NEW_SOURCE_DATES")
    if src_end.year!=2026:raise ValueError("DELTA_CROSSES_SOURCE_YEAR")
    source_weeks=status.get("files") or []
    if not source_weeks:raise ValueError("NO_VERIFIABLE_WEEKLY_SOURCE_FILES")
    covered=sorted((dt.date.fromisoformat(x["date_from"]),dt.date.fromisoformat(x["date_to_exclusive"]),x) for x in source_weeks)
    cursor=last
    chunks=[]
    while cursor<src_end:
        end=min(cursor+dt.timedelta(days=days_per_chunk),src_end)
        overlapping=[x for x in covered if x[0]<end and x[1]>cursor]
        coverage=cursor
        for begin,finish,_ in overlapping:
            if finish<=coverage:continue
            if begin>coverage:raise ValueError("ARCHIVE_INTERNAL_HOLE:"+str(coverage))
            coverage=max(coverage,finish)
        if not overlapping or coverage<end:
            raise ValueError("MISSING_ARCHIVE_COVERAGE")
        key=f"delta-{cursor:%Y%m%d}"
        chunks.append({"name":key,"start":cursor.isoformat(),"days":(end-cursor).days,
                       "end_exclusive":end.isoformat(),
                       "archive_weeks":[x[2]["file"] for x in overlapping],
                       "action":"VERIFY_PINNED_ARCHIVES_THEN_BUILD_NEW_PARTITION_ONLY"})
        cursor=end
    return {"status":"PLAN_NEEDS_ARCHIVE_VERIFICATION",
            "source_commit":source_pin,
            "previous_master_end_exclusive":last.isoformat(),
            "new_end_exclusive":src_end.isoformat(),
            "partition_count":len(chunks),"partitions":chunks,
            "overwrite_existing":False,"live_order_submission":False}
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--index",type=Path,default=Path("research/master_catalog_index_v4.json"))
    p.add_argument("--pin",default=PIN);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--days-per-chunk",type=int,default=32)
    a=p.parse_args()
    if a.days_per_chunk<1 or a.days_per_chunk>32:raise SystemExit("INVALID_INCREMENT_RANGE")
    uri=SRC+a.pin+"/DATA_STATUS.json"
    req=urllib.request.Request(uri,headers={"User-Agent":"QUANTIS-DeltaPlanner/1"})
    with urllib.request.urlopen(req,timeout=30) as r:blob=r.read()
    status=json.loads(blob)
    out=plan(json.loads(a.index.read_text()),status,a.pin,a.days_per_chunk)
    out["source_status_sha256"]=hashlib.sha256(blob).hexdigest()
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(out,indent=2))
    print(json.dumps({"status":out["status"],"partition_count":out["partition_count"],
        "new_end_exclusive":out["new_end_exclusive"],"source_status_sha256":out["source_status_sha256"]},indent=2))
