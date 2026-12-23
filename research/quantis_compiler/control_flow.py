"""Conservative control-flow extractor for MQL Phase 3.
Captures lexical guard ancestry for trade/state calls. It is intentionally not a full C++ parser.
Ambiguous/unbraced complex control flow is flagged rather than guessed.
"""
from dataclasses import dataclass,field,asdict
import re
from mql_parser import strip_comments,split_args,ORDERS,POSITION_APIS,ORDER_MGMT

@dataclass
class ActionNode:
    kind:str; api:str; args:list[str]=field(default_factory=list); receiver:str|None=None
    guards:list[str]=field(default_factory=list); loop:str|None=None; event:str|None=None
@dataclass
class ControlFlow:
    actions:list[ActionNode]=field(default_factory=list)
    copy_buffers:list[dict]=field(default_factory=list)
    blockers:list[str]=field(default_factory=list)

CALLS=ORDERS|POSITION_APIS|ORDER_MGMT|{"CopyBuffer"}

def _match_brace(s,start):
    d=0;q=None
    for i in range(start,len(s)):
        c=s[i]
        if q:
            if c==q and s[i-1]!="\\":q=None
        elif c in "'\"":q=c
        elif c=="{":d+=1
        elif c=="}":
            d-=1
            if d==0:return i
    return -1

def _functions(text):
    pat=re.compile(r'\b(?:void|bool|int|double|long|uint|ulong|datetime|string)\s+([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{')
    for m in pat.finditer(text):
        op=text.find("{",m.start());cl=_match_brace(text,op)
        if cl>op:yield m.group(1),text[op+1:cl]

def _walk(block,event,guards=(),loop=None,out=None):
    out=out or ControlFlow();i=0
    ctrl=re.compile(r'\b(if|else\s+if|for|while)\s*\(')
    call=re.compile(r'(?:(\b[A-Za-z_]\w*)\s*\.\s*)?(\b[A-Za-z_]\w*)\s*\(')
    while i<len(block):
        cm=ctrl.search(block,i);am=call.search(block,i)
        candidates=[x for x in (cm,am) if x]
        if not candidates:break
        m=min(candidates,key=lambda x:x.start())
        if m.re is ctrl:
            typ=m.group(1);p=m.end();d=1;q=None
            while p<len(block) and d:
                c=block[p]
                if q:
                    if c==q and block[p-1]!="\\":q=None
                elif c in "'\"":q=c
                elif c=="(":d+=1
                elif c==")":d-=1
                p+=1
            cond=block[m.end():p-1].strip()
            # Calls in the condition execute before branch selection.
            _walk(cond+";",event,guards,loop,out)
            j=p
            while j<len(block) and block[j].isspace():j+=1
            if j>=len(block) or block[j]!="{":
                # A single unbraced statement is deterministic C/MQL syntax; preserve it.
                semi=block.find(";",j)
                if semi<0:
                    out.blockers.append("unresolved_unbraced_control_flow:"+typ); i=p; continue
                stmt=block[j:semi+1]
                if typ in ("if","else if"):
                    _walk(stmt,event,guards+(cond,),loop,out)
                else:
                    _walk(stmt,event,guards,typ+"("+cond+")",out)
                i=semi+1; continue
            k=_match_brace(block,j)
            if k<0:out.blockers.append("unclosed_control_flow:"+typ);break
            if typ in ("if","else if"):_walk(block[j+1:k],event,guards+(cond,),loop,out)
            else:_walk(block[j+1:k],event,guards,typ+"("+cond+")",out)
            i=k+1;continue
        recv,api=m.group(1),m.group(2)
        if api not in CALLS:i=m.end();continue
        p=m.end();d=1;q=None
        while p<len(block) and d:
            c=block[p]
            if q:
                if c==q and block[p-1]!="\\":q=None
            elif c in "'\"":q=c
            elif c=="(":d+=1
            elif c==")":d-=1
            p+=1
        args=split_args(block[m.end():p-1])
        if api=="CopyBuffer":
            out.copy_buffers.append({"args":args,"guards":list(guards),"event":event,
                                     "closed_bar":len(args)>2 and args[2].strip() not in ("0","")})
        else:
            kind="order" if api in ORDERS else "position" if api in POSITION_APIS else "order_management"
            out.actions.append(ActionNode(kind,api,args,recv,list(guards),loop,event))
        i=p
    return out

def extract_control_flow(raw):
    text=strip_comments(raw);out=ControlFlow()
    for name,body in _functions(text):
        before=len(out.actions)
        _walk(body,name,out=out)
        new_actions=out.actions[before:]
        if any(x.kind=="order" for x in new_actions) and re.search(r'\breturn\s*;',body):
            out.blockers.append("path_sensitive_early_return:"+name)
    return out
