"""Graph indexes, source binding and bounded mandatory context retrieval."""
from __future__ import annotations
from collections import defaultdict
from pathlib import Path
from .util import KGECError, digest, fingerprint, load, normalize
import re

MANDATORY = {"SUPPORTED_BY","QUALIFIED_BY","QUALIFIES","TESTS_HYPOTHESIS","EXEMPLIFIED_BY","DEPENDS_ON","DEFINES"}
ALLOWED_ANNOTATION = MANDATORY | {"CONCERNS","USES_MOVE"}

class Graph:
    def __init__(self, raw):
        self.raw=raw
        if not isinstance(raw.get("nodes"),list) or not isinstance(raw.get("edges"),list):
            raise KGECError("Invalid graph schema")
        self.nodes={n["id"]:n for n in raw["nodes"]}
        if len(self.nodes)!=len(raw["nodes"]): raise KGECError("Duplicate node ID")
        self.out=defaultdict(list); self.inc=defaultdict(list)
        for edge in raw["edges"]:
            a,b=edge["from"],edge["to"]
            if a not in self.nodes or b not in self.nodes: raise KGECError("Dangling graph edge")
            self.out[a].append(edge); self.inc[b].append(edge)
        for n in self.spans:
            if digest(n["text"])!=n["sha256"]: raise KGECError(f"Span hash mismatch: {n['id']}")
        self.hash=fingerprint(raw)
    @classmethod
    def read(cls,path):return cls(load(path))
    @property
    def spans(self):
        return sorted((n for n in self.nodes.values() if n["type"]=="source_block"),key=lambda n:(n.get("page",0),n.get("block",0)))
    @property
    def eligible(self):return [n for n in self.spans if n.get("policy")=="EDIT_CANDIDATE" and not n.get("protected",False)]
    def obligations(self,s):
        return sorted([self.nodes[e["from"]] for e in self.inc[s] if e["type"]=="EXTRACTED_FROM" and self.nodes[e["from"]]["type"]=="claim_obligation"],key=lambda n:n["id"])
    def context(self,s,max_chars=140000):
        if s not in self.nodes:raise KGECError("Unknown span")
        selected={s}
        # Only required evidence and condition links, typed concepts and their source anchors.
        for e in self.out[s]+self.inc[s]:
            r=e["type"]; other=e["to"] if e["from"]==s else e["from"]
            if r in MANDATORY or r in {"CONCERNS","USES_MOVE"}:
                selected.add(other)
            if e["from"]==s and r in {"CONCERNS","USES_MOVE"}:
                selected.update(x["to"] for x in self.out[other] if x["type"] in {"GROUNDED_IN","OBSERVED_IN"})
        selected.update(n["id"] for n in self.obligations(s))
        # Include additional exact anchors explicitly recorded by an imported graph, not proposed prose.
        for e in self.inc[s]:
            if e["type"]=="REVISES":
                selected.update(x["to"] for x in self.out[e["from"]] if x["type"]=="CONTEXT_FROM")
        ns=[self.nodes[k] for k in sorted(selected)]
        relations=sorted([e for e in self.raw["edges"] if e["from"] in selected and e["to"] in selected],key=fingerprint)
        ctx={"span":s,"source_version":self.raw["source_sha256"],"nodes":ns,"edges":relations}
        if len(str(ctx))>max_chars:raise KGECError("Required graph context exceeds budget; no silent truncation")
        ctx["fingerprint"]=fingerprint(ctx)
        return ctx

def source_spans(path):
    p=Path(path); data=p.read_bytes(); h=digest(data); items=[]
    if p.suffix.lower()==".pdf":
        import fitz
        with fitz.open(p) as doc:
            for page in doc:
                for j,b in enumerate(page.get_text("blocks")):
                    if b[6]!=0:continue
                    items.append({"id":f"b:{page.number+1:02d}:{j:02d}","page":page.number+1,"block":j,"bbox":list(b[:4]),"text":b[4]})
    elif p.suffix.lower() in {".txt",".md"}:
        t=data.decode("utf-8")
        for j,m in enumerate(re.finditer(r"\S[\s\S]*?(?=\n\s*\n|\Z)",t)):
            items.append({"id":f"b:01:{j:02d}","page":1,"block":j,"start":m.start(),"end":m.end(),"text":m.group()})
    else: raise KGECError("Only PDF, UTF-8 TXT and Markdown are supported")
    return h,items

def verify_source(g, path):
    h,items=source_spans(path)
    if h!=g.raw["source_sha256"]:raise KGECError("Source version mismatch")
    actual={n["id"]:n for n in items}
    if set(actual)!={n["id"] for n in g.spans}:raise KGECError("Source block inventory mismatch")
    for n in g.spans:
        a=actual[n["id"]]
        if a["text"]!=n["text"] or a.get("bbox")!=n.get("bbox") or any(a.get(k)!=n.get(k) for k in ("start","end")):raise KGECError("Source span mismatch: "+n["id"])
    return actual

def is_formal(text):
    s=text.strip()
    return bool(re.match(r"(?i)(references\b|acknowledg[e]?ments\b|table\s+\d|fig(?:ure)?[.]?\s+\d|listing\s+\d|theorem\s+\d|proposition\s+\d|proof\b|[WA]\d\b|#|\x60\x60\x60)",s) or re.search(r"[∑∫∀∃≤≥]|\\begin\{|\\end\{|\\cite\{|\x60\x60\x60",s))

def ingest(path, annotations=None):
    h,items=source_spans(path)
    if not items:raise KGECError("No selectable text found")
    nodes=[{"id":"doc:original","type":"document","sha256":h}];edges=[]
    annotations=annotations or {}
    byid={i["id"]:i for i in items}
    if set(annotations)-set(byid):raise KGECError("Annotation references unknown span")
    prev=None; refs=False
    for i in items:
        nid=i["id"]; text=i["text"]
        if re.match(r"(?i)^references\s*$",text.strip()):refs=True
        formal=refs or is_formal(text)
        a=annotations.get(nid,{})
        if a and formal:raise KGECError("Cannot annotate structurally protected span: "+nid)
        claims=a.get("claims",[])
        if a and not claims:raise KGECError("Editable span must have explicit claim obligations")
        n={**i,"type":"source_block","sha256":digest(text),"policy":"EDIT_CANDIDATE" if a else "KEEP","protected":formal or not a,"role":a.get("role","unknown")}
        nodes.append(n);edges.append({"from":nid,"to":"doc:original","type":"PART_OF"})
        if prev:edges.append({"from":prev,"to":nid,"type":"PRECEDES"})
        prev=nid
        for j,c in enumerate(claims):
            c={"assertion":c} if isinstance(c,str) else c
            if not c.get("assertion"):raise KGECError("Empty claim")
            if c.get("quote") and c["quote"] not in text:raise KGECError("Claim quote is not in source")
            cid=f"claim:{nid}:{j}"
            nodes.append({**c,"id":cid,"type":"claim_obligation","annotation_status":"author review required"});edges.append({"from":cid,"to":nid,"type":"EXTRACTED_FROM"})
        for link in a.get("links",[]):
            if link["type"] not in MANDATORY or link["to"] not in byid:raise KGECError("Invalid annotation evidence link")
            edges.append({"from":nid,"to":link["to"],"type":link["type"]})
    return Graph({"schema":"KGEC-3.0","source_sha256":h,"nodes":nodes,"edges":edges})
