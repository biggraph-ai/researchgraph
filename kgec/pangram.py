"""Pangram external measurement: locked texts -> report -> independent review queue.
Never used by the composer or as a rewrite reward. API reference:
https://docs.pangram.com/quickstart-rest (retrieved 2027-01-01).
"""
from __future__ import annotations
import math, os, time, urllib.parse
from .providers import http_json
from .util import KGECError, digest, fingerprint, now, load, save
BASE="https://text.external-api.pangram.com"
class Pangram:
    def __init__(self,api_key=None,*,allowed=False,model="default",request=http_json,timeout=180,clock=time.monotonic,sleep=time.sleep):
        if not allowed:raise KGECError("Explicit Pangram upload consent is required")
        self.key=api_key or os.environ.get("PANGRAM_API_KEY")
        if not self.key:raise KGECError("Set PANGRAM_API_KEY (do not place it in files)")
        self.model=model;self.request=request;self.timeout=timeout;self.clock=clock;self.sleep=sleep
    def analyze(self,text):
        headers={"x-api-key":self.key}
        models=self.request(BASE+"/models","GET",headers)
        if self.model not in models.get("models",[]):raise KGECError("Requested Pangram model unavailable")
        task=self.request(BASE+"/task","POST",headers,{"text":text,"model":self.model,"public_dashboard_link":False})
        tid=task.get("task_id")
        if not isinstance(tid,str) or not tid:raise KGECError("Pangram returned no task ID")
        deadline=self.clock()+self.timeout
        while self.clock()<deadline:
            r=self.request(BASE+"/task/"+urllib.parse.quote(tid,safe=""),"GET",headers)
            if r.get("stage")=="STAGE_SUCCESS":return validate(r,text,tid,self.model)
            if r.get("stage")=="STAGE_FAILED":raise KGECError("Pangram task failed")
            self.sleep(1)
        raise KGECError("Pangram timed out; task "+tid+" was not resubmitted")
def validate(r,text,tid,model):
    if r.get("stage")!="STAGE_SUCCESS":raise KGECError("Incomplete detector result")
    if r.get("text")!=text:raise KGECError("Detector returned mismatched text")
    for k in ("fraction_ai","fraction_ai_assisted","fraction_human"):
        v=r.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1:raise KGECError("Invalid detector fractions")
    if abs(sum(r[k] for k in ("fraction_ai","fraction_ai_assisted","fraction_human"))-1)>0.03:raise KGECError("Inconsistent detector breakdown")
    windows=[]
    for w in r.get("windows",[]):
        a,b=w.get("start_index"),w.get("end_index")
        exact=isinstance(a,int) and isinstance(b,int) and 0<=a<=b<=len(text) and text[a:b]==w.get("text")
        windows.append({"start":a,"end":b,"label":w.get("label"),"confidence":w.get("confidence"),"offset_verified":exact})
    return {"status":"measured","task_id":tid,"model":model,"version":r.get("version"),"text_sha256":digest(text),"headline":r.get("headline"),"fraction_ai":r["fraction_ai"],"fraction_ai_assisted":r["fraction_ai_assisted"],"fraction_human":r["fraction_human"],"windows":windows,"timestamp":now()}
def lock_text(spans):
    pieces=[];offsets=[];pos=0
    for sid,t in spans:
        if pieces:pieces.append("\n\n");pos+=2
        offsets.append({"span":sid,"start":pos,"end":pos+len(t)});pieces.append(t);pos+=len(t)
    text="".join(pieces)
    return {"text":text,"text_sha256":digest(text),"offsets":offsets}
def review_queue(report,locked):
    if report["text_sha256"]!=locked["text_sha256"] or digest(locked["text"])!=locked["text_sha256"]:raise KGECError("Mismatched locked detector input")
    result=[]
    for w in report["windows"]:
        if not w["offset_verified"]:continue
        ids=[s["span"] for s in locked["offsets"] if s["start"]<w["end"] and s["end"]>w["start"]]
        if ids:result.append({"spans":ids,"label":w["label"],"confidence":w["confidence"],"action":"independent review; no automatic rewrite or authorship inference"})
    return result
