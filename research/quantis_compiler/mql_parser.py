"""Conservative MQL4/5 semantic front-end for QUANTIS.
Phase 1 scope: parse structure required to build Strategy IR. It does not execute MQL.
Unsupported/high-risk constructs are surfaced, never silently approximated.
"""
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional, Any
import re

@dataclass
class InputDecl:
    type: str; name: str; default: Optional[str]=None; group: Optional[str]=None
@dataclass
class EnumDecl:
    name: str; members: list[str]=field(default_factory=list)
@dataclass
class IndicatorCall:
    api: str; args: list[str]=field(default_factory=list); assigned_to: Optional[str]=None
@dataclass
class OrderCall:
    api: str; args: list[str]=field(default_factory=list); receiver: Optional[str]=None
@dataclass
class FunctionDecl:
    return_type: str; name: str; params: str
    param_modes: list[str]=field(default_factory=list)
@dataclass
class VariableDecl:
    scope: str; type: str; name: str; initializer: Optional[str]=None; is_array: bool=False
@dataclass
class MQLParseResult:
    source_type: str
    inputs: list[InputDecl]=field(default_factory=list)
    enums: list[EnumDecl]=field(default_factory=list)
    indicators: list[IndicatorCall]=field(default_factory=list)
    orders: list[OrderCall]=field(default_factory=list)
    functions: list[FunctionDecl]=field(default_factory=list)
    variables: list[VariableDecl]=field(default_factory=list)
    copy_buffer_calls: list[list[str]]=field(default_factory=list)
    control_constructs: dict[str,int]=field(default_factory=dict)
    events: list[str]=field(default_factory=list)
    symbols: list[str]=field(default_factory=list)
    timeframes: list[str]=field(default_factory=list)
    includes: list[str]=field(default_factory=list)
    position_apis: list[str]=field(default_factory=list)
    order_management_apis: list[str]=field(default_factory=list)
    runtime_apis: list[str]=field(default_factory=list)
    external_dependencies: list[str]=field(default_factory=list)
    unsupported: list[str]=field(default_factory=list)
    warnings: list[str]=field(default_factory=list)
    def dict(self): return asdict(self)

def strip_comments(s:str)->str:
    # Preserve strings while removing // and /* */ comments.
    out=[]; i=0; quote=None
    while i<len(s):
        if quote:
            out.append(s[i])
            if s[i]=="\\" and i+1<len(s): out.append(s[i+1]); i+=2; continue
            if s[i]==quote: quote=None
            i+=1; continue
        if s[i] in ("'",'"'): quote=s[i]; out.append(s[i]); i+=1; continue
        if s.startswith("//",i):
            j=s.find("\n",i); i=len(s) if j<0 else j; continue
        if s.startswith("/*",i):
            j=s.find("*/",i+2); i=len(s) if j<0 else j+2; continue
        out.append(s[i]); i+=1
    return "".join(out)

def split_args(s:str)->list[str]:
    args=[]; start=0; depth=0; quote=None
    for i,ch in enumerate(s):
        if quote:
            if ch==quote and (i==0 or s[i-1]!="\\"): quote=None
        elif ch in ("'",'"'): quote=ch
        elif ch in "([{": depth+=1
        elif ch in ")]}": depth=max(0,depth-1)
        elif ch=="," and depth==0: args.append(s[start:i].strip()); start=i+1
    tail=s[start:].strip()
    if tail or s.strip(): args.append(tail)
    return args

def _calls(text:str, names:set[str]):
    pat=re.compile(r"(?:(?P<recv>\b[A-Za-z_]\w*)\s*\.\s*)?(?P<api>\b[A-Za-z_]\w*)\s*\(")
    out=[]
    for m in pat.finditer(text):
        api=m.group("api")
        if api not in names: continue
        i=m.end(); depth=1; quote=None
        while i<len(text) and depth:
            ch=text[i]
            if quote:
                if ch==quote and text[i-1]!="\\": quote=None
            elif ch in ("'",'"'): quote=ch
            elif ch=="(": depth+=1
            elif ch==")": depth-=1
            i+=1
        if depth==0: out.append((m.group("recv"),api,split_args(text[m.end():i-1]),m.start()))
    return out

INDICATORS={"iMA","iATR","iRSI","iMACD","iBands","iADX","iCCI","iStochastic","iCustom"}
ORDERS={"Buy","Sell","BuyLimit","SellLimit","BuyStop","SellStop","BuyStopLimit","SellStopLimit","OrderSend"}
POSITION_APIS={"PositionsTotal","PositionSelect","PositionSelectByTicket","PositionGetDouble","PositionGetInteger","PositionGetString","PositionClose","PositionModify"}
ORDER_MGMT={"OrdersTotal","OrderSelect","OrderGetDouble","OrderGetInteger","OrderGetString","OrderDelete","OrderModify"}
RUNTIME_APIS={"AccountInfoDouble","AccountInfoInteger","SymbolInfoDouble","SymbolInfoInteger","SymbolInfoString","SymbolInfoTick","iTime","iBarShift","Bars","MathMin","MathMax","MathPow","MathAbs","MathFloor","MathCeil","NormalizeDouble","PositionGetTicket","SetExpertMagicNumber","CopyBuffer","CopyRates","CopyTime","CopyOpen","CopyHigh","CopyLow","CopyClose"}
EVENTS={"OnInit","OnDeinit","OnTick","OnTimer","OnTrade","OnTradeTransaction","OnBookEvent","OnChartEvent","OnTester"}
RISKY={"WebRequest":"external_http","SocketCreate":"socket","SocketConnect":"socket","#import":"native_import","ResourceCreate":"resource","EventSetMillisecondTimer":"subsecond_timer"}

def parse_mql_text(raw:str, source_type="mql5")->MQLParseResult:
    text=strip_comments(raw); r=MQLParseResult(source_type=source_type)
    r.includes=re.findall(r'(?m)^\s*#include\s*[<"]([^>"]+)[>"]',text)
    for m in re.finditer(r'(?ms)\benum\s+([A-Za-z_]\w*)\s*\{(.*?)\}\s*;',text):
        members=[]
        for x in split_args(m.group(2)):
            name=x.split("=",1)[0].strip()
            if re.match(r'^[A-Za-z_]\w*$',name): members.append(name)
        r.enums.append(EnumDecl(m.group(1),members))
    group=None
    for stmt in re.finditer(r'(?m)^\s*(input\s+group\s+"[^"]*"|input\s+[^;]+;)',text):
        s=stmt.group(1).strip()
        gm=re.match(r'input\s+group\s+"([^"]*)"',s)
        if gm: group=gm.group(1); continue
        im=re.match(r'input\s+([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)?)\s+([A-Za-z_]\w*)\s*(?:=\s*(.*?))?\s*;$',s)
        if im: r.inputs.append(InputDecl(im.group(1).replace(" ",""),im.group(2),(im.group(3) or "").strip() or None,group))
        else: r.warnings.append("unparsed_input:"+s[:120])
    for recv,api,args,pos in _calls(text,INDICATORS):
        prefix=text[max(0,pos-100):pos]
        am=re.search(r'([A-Za-z_]\w*)\s*=\s*$',prefix)
        r.indicators.append(IndicatorCall(api,args,am.group(1) if am else None))
    for recv,api,args,pos in _calls(text,ORDERS):
        r.orders.append(OrderCall(api,args,recv))
    r.position_apis=sorted({api for _,api,_,_ in _calls(text,POSITION_APIS)})
    r.order_management_apis=sorted({api for _,api,_,_ in _calls(text,ORDER_MGMT)})
    r.runtime_apis=sorted({api for _,api,_,_ in _calls(text,RUNTIME_APIS)})
    # Function declarations; excludes control statements through return-type requirement.
    fp=re.compile(r'(?<![A-Za-z0-9_])(void|bool|int|long|double|string|datetime|uint|ulong|[A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{')
    for m in fp.finditer(text):
        params=m.group(3).strip()
        modes=[]
        for p in split_args(params):
            modes.append("ref" if re.search(r'(^|\s)&\s*[A-Za-z_]\w*',p) else "value")
        r.functions.append(FunctionDecl(m.group(1),m.group(2),params,modes))
    r.events=sorted({f.name for f in r.functions if f.name in EVENTS})
    # Global declarations are semantic state. Function-local declarations are intentionally left to the AST/IR stage.
    masked=text
    spans=[]
    for m in fp.finditer(text):
        op=text.find("{",m.start()); depth=0; q=None; i=op
        while i>=0 and i<len(text):
            ch=text[i]
            if q:
                if ch==q and (i==0 or text[i-1]!="\\"): q=None
            elif ch in ("'",'"'): q=ch
            elif ch=="{": depth+=1
            elif ch=="}":
                depth-=1
                if depth==0: spans.append((m.start(),i+1)); break
            i+=1
    chars=list(masked)
    for a,b in spans:
        for i in range(a,b): chars[i]="\n" if chars[i]=="\n" else " "
    globals_text="".join(chars)
    vpat=re.compile(r'(?m)^\s*(?!input\b|enum\b|#)(const\s+)?([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)?)\s+([A-Za-z_]\w*)\s*(\[\s*\])?\s*(?:=\s*([^;]+))?;')
    for m in vpat.finditer(globals_text):
        r.variables.append(VariableDecl("global",m.group(2).replace(" ",""),m.group(3),(m.group(5) or "").strip() or None,bool(m.group(4))))
    r.copy_buffer_calls=[args for _,api,args,_ in _calls(text,{"CopyBuffer"})]
    r.control_constructs={k:len(re.findall(r'\b'+k+r'\s*\(',text)) for k in ("if","for","while","switch")}
    r.control_constructs["ternary"]=len(re.findall(r'\?[^:;{}]+:',text))
    r.timeframes=sorted(set(re.findall(r'\bPERIOD_(M1|M2|M3|M4|M5|M6|M10|M12|M15|M20|M30|H1|H2|H3|H4|H6|H8|H12|D1|W1|MN1)\b',text)))
    if re.search(r'\b(?:_Period|PERIOD_CURRENT)\b',text): r.timeframes.append("_Period")
    r.timeframes=sorted(set(r.timeframes))
    syms=set()
    for q in re.findall(r'"([^"\n]{2,40})"',text):
        if re.fullmatch(r'[A-Z0-9._/#-]{3,20}',q) and any(x in q.upper() for x in ("USD","XAU","XAG","BTC","ETH","NQ","GC")): syms.add(q)
    if re.search(r'\b_Symbol\b',text): syms.add("_Symbol")
    r.symbols=sorted(syms)
    for token,label in RISKY.items():
        if token in text: r.external_dependencies.append(label); r.unsupported.append(token)
    # Dynamic indicator construction via iCustom is parsed but requires plugin-specific semantics.
    if any(x.api=="iCustom" for x in r.indicators): r.unsupported.append("iCustom_semantics")
    if re.search(r'\b(CFile|FileOpen|FileRead|FileWrite)\b',text): r.external_dependencies.append("filesystem")
    r.external_dependencies=sorted(set(r.external_dependencies)); r.unsupported=sorted(set(r.unsupported))
    if "OnTick" not in r.events: r.warnings.append("no_OnTick_event")
    return r

def parse_mql_file(path:str)->MQLParseResult:
    p=Path(path)
    st="mql5" if p.suffix.lower()==".mq5" else "mql4" if p.suffix.lower()==".mq4" else "unknown"
    if st=="unknown": raise ValueError("MQL parser accepts .mq5/.mq4 only")
    return parse_mql_text(p.read_text(encoding="utf-8",errors="ignore"),st)
