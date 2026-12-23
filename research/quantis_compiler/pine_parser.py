"""Conservative Pine Script v5/v6 migration parser for QUANTIS Phase 3.5.
Pine is an optional migration/reference input. Ambiguous execution semantics fail closed.
"""
from dataclasses import dataclass,field
import re

@dataclass
class PineParseResult:
    version:str|None=None
    source_type:str="pine"
    strategy:bool=False
    indicator:bool=False
    parameters:list[dict]=field(default_factory=list)
    security_calls:list[dict]=field(default_factory=list)
    orders:list[dict]=field(default_factory=list)
    timeframes:list[str]=field(default_factory=list)
    repaint_risks:list[str]=field(default_factory=list)
    blockers:list[str]=field(default_factory=list)
    warnings:list[str]=field(default_factory=list)
    bar_confirmation:bool=False
    raw_source:str=""

def _split_args(s):
    out=[]; start=0; depth=0; quote=None
    for i,ch in enumerate(s):
        if quote:
            if ch==quote and (i==0 or s[i-1]!="\\"): quote=None
        elif ch in "'\"": quote=ch
        elif ch in "([{": depth+=1
        elif ch in ")]}": depth=max(0,depth-1)
        elif ch=="," and depth==0: out.append(s[start:i].strip()); start=i+1
    tail=s[start:].strip()
    if tail: out.append(tail)
    return out

def _calls(text,name):
    pat=re.compile(r'\b'+re.escape(name)+r'\s*\('); out=[]
    for m in pat.finditer(text):
        i=m.end(); depth=1; quote=None
        while i<len(text) and depth:
            ch=text[i]
            if quote:
                if ch==quote and text[i-1]!="\\": quote=None
            elif ch in "'\"": quote=ch
            elif ch=="(": depth+=1
            elif ch==")": depth-=1
            i+=1
        if depth==0: out.append(_split_args(text[m.end():i-1]))
    return out

def parse_pine_text(raw):
    r=PineParseResult(raw_source=raw)
    vm=re.search(r'//@version\s*=\s*(\d+)',raw); r.version=vm.group(1) if vm else None
    r.strategy=bool(re.search(r'\bstrategy\s*\(',raw))
    r.indicator=bool(re.search(r'\bindicator\s*\(',raw))
    if not r.version: r.blockers.append("pine_version_missing")
    elif r.version not in {"5","6"}: r.blockers.append("pine_version_unsupported:"+r.version)
    for kind in ("input.int","input.float","input.bool","input.string","input.timeframe","input.source"):
        for args in _calls(raw,kind):
            r.parameters.append({"kind":kind,"args":args})
    for args in _calls(raw,"request.security"):
        named={a.split("=",1)[0].strip():a.split("=",1)[1].strip() for a in args if "=" in a}
        lookahead=named.get("lookahead")
        entry={"args":args,"lookahead":lookahead}
        r.security_calls.append(entry)
        if lookahead and "lookahead_on" in lookahead:
            r.repaint_risks.append("request.security:lookahead_on")
            r.blockers.append("pine_lookahead_on")
        if len(args)>1:
            tf=args[1].strip().strip('"\'')
            if tf: r.timeframes.append(tf)
    r.bar_confirmation="barstate.isconfirmed" in raw
    if "barstate.isrealtime" in raw or "barstate.islast" in raw:
        r.repaint_risks.append("realtime_or_last_bar_dependency")
    if re.search(r'\b(?:timenow|time_close)\b',raw):
        r.warnings.append("time_sensitive_semantics")
    for api in ("strategy.entry","strategy.order","strategy.exit","strategy.close","strategy.close_all"):
        for args in _calls(raw,api): r.orders.append({"api":api,"args":args})
    if r.orders and not r.strategy: r.blockers.append("orders_in_non_strategy_pine")
    if r.security_calls and not r.bar_confirmation:
        r.warnings.append("security_without_explicit_bar_confirmation")
    r.blockers=sorted(set(r.blockers)); r.repaint_risks=sorted(set(r.repaint_risks))
    r.timeframes=sorted(set(r.timeframes))
    return r
