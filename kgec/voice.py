"""Descriptive, role-conditioned voice measures and an author feedback ledger."""
from __future__ import annotations
import re, math, statistics
from .util import KGECError, digest, fingerprint, now, load, save

FUNCTION_WORDS=("the","and","of","to","in","that","which","we","it","is","not","but","if","may","can","however")
def words(t): return re.findall(r"\b[\w]+(?:['’][\w]+)?\b",t.lower())
def features(t):
    w=words(t); n=max(1,len(w))
    sent=[len(words(x)) for x in re.split(r"(?<=[.!?])\s+",t.strip()) if words(x)]
    return {"mean_sentence_words":sum(sent)/max(len(sent),1),"sentence_sd":statistics.pstdev(sent) if sent else 0,
            "mean_word_length":sum(map(len,w))/n,"question_rate":t.count("?")*100/n,
            "semicolon_rate":t.count(";")*100/n,**{f"fw_{x}":w.count(x)*100/n for x in FUNCTION_WORDS}}
def centroid(rows):
    return {k:statistics.mean(r[k] for r in rows) for k in rows[0]} if rows else {}
def distance(a,b):
    if not a or not b: return None
    # Descriptive normalization, not identity or authorship probability.
    return math.sqrt(sum(((a[k]-b[k])/max(1.0,abs(b[k])))**2 for k in a)/len(a))
def build_profile(corpus):
    seen=set(); groups={}; held=[]
    for r in corpus:
        if not r.get("consent") or not r.get("document_id") or r.get("split") not in {"train","heldout"}:raise KGECError("Corpus requires consent, document ID and whole-document split")
        dh=digest(r["text"])
        # No document or exact text may be in both splits.
        for prior in seen:
            if (prior[0]==r["document_id"] or prior[1]==dh) and prior[2]!=r["split"]:raise KGECError("Training/held-out leakage")
        seen.add((r["document_id"],dh,r["split"]))
        if r["split"]=="train":groups.setdefault(r["role"],[]).append(r)
        else:held.append(r)
    profile={}
    for role,rs in groups.items():
        verified={r["document_id"] for r in rs if r.get("provenance")=="author_verified"}
        profile[role]={"centroid":centroid([features(r["text"]) for r in rs]),"samples":len(rs),"documents":len({r["document_id"] for r in rs}),"verified_documents":len(verified),"status":"documented" if len(verified)>=3 else "provisional","examples":[r["text"] for r in rs[:3]]}
    return {"profiles":profile,"heldout":[{"document_id":r["document_id"],"role":r["role"],"distance":distance(features(r["text"]),profile.get(r["role"],{}).get("centroid",{})),"provenance":r.get("provenance","unverified")} for r in held]}
def measure(before,after,role,profile):
    p=profile.get("profiles",{}).get(role)
    a,b=features(before),features(after)
    return {"role":role,"source_features":a,"candidate_features":b,"reference_status":p["status"] if p else "unavailable","source_distance":allfinite(distance(a,p["centroid"])) if p else None,"candidate_distance":allfinite(distance(b,p["centroid"])) if p else None,"interpretation":"Descriptive feature distance; no authorship or quality inference."}
def allfinite(x):return x if x is None or math.isfinite(x) else None
def record_feedback(path,entry):
    if entry.get("role") not in {"author","technical"} or entry.get("decision") not in {"approve","reject"} or not entry.get("reviewer") or not entry.get("patch_hash"):
        raise KGECError("Invalid review record")
    from pathlib import Path
    rows=load(path) if Path(path).exists() else []
    rows.append({**entry,"timestamp":now()})
    save(path,rows)
def rating_summary(ratings):
    if not ratings:return {"count":0,"mean_voice_rating":None,"mean_fidelity_rating":None,"note":"Awaiting actual blinded human ratings."}
    for x in ratings:
        if not all(isinstance(x[k],(int,float)) and 1<=x[k]<=5 for k in ("voice","fidelity")):raise KGECError("Ratings must lie in 1..5")
    return {"count":len(ratings),"mean_voice_rating":statistics.mean(x["voice"] for x in ratings),"mean_fidelity_rating":statistics.mean(x["fidelity"] for x in ratings)}

def learn_preferences(plan_doc,reviews,existing=None):
    """Only explicit, scoped author feedback; generated text never enters author-written corpus."""
    memory=list(existing or [])
    patches={p["patch_hash"]:p for p in plan_doc["patches"]}
    for r in reviews:
        if r.get("role")!="author" or r.get("decision")!="approve" or not r.get("preference"):continue
        p=patches.get(r.get("patch_hash"))
        if not p or r.get("span")!=p["span"]:raise KGECError("Feedback references stale patch")
        if any(x.get("patch_hash")==p["patch_hash"] and x.get("preference")==r["preference"] for x in memory):continue
        memory.append({"patch_hash":p["patch_hash"],"span":p["span"],"role":p["voice_measure"]["role"],"author":r["reviewer"],"preference":r["preference"],"provenance":"explicit author approval, not an author-written sample","timestamp":r["timestamp"]})
    return memory
def attach_preferences(profile,memory):
    import copy
    p=copy.deepcopy(profile)
    for x in memory:
        if x.get("provenance")!="explicit author approval, not an author-written sample":raise KGECError("Unverified preference")
        role=x["role"]
        p.setdefault("profiles",{}).setdefault(role,{"centroid":{},"status":"unavailable","examples":[]}).setdefault("approved_preferences",[]).append(x["preference"])
    return p
