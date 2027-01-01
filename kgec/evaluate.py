"""Locked, paired evaluation and mutation benchmark (not a detector optimization loop)."""
from __future__ import annotations
import random
from .util import KGECError,digest,fingerprint
from .guards import test
from .voice import rating_summary,words

def compare_measurements(a,b,la,lb):
    for report,locked in ((a,la),(b,lb)):
        if report["text_sha256"]!=locked["text_sha256"] or digest(locked["text"])!=locked["text_sha256"]:raise KGECError("Wrong measurement lock")
    if la.get("source_sha256")!=lb.get("source_sha256") or la.get("variant")!="source" or lb.get("variant")!="candidate":raise KGECError("Comparison must use one source and candidate from the same original")
    if a["model"]!=b["model"] or a["version"]!=b["version"]:raise KGECError("Detector model/version changed; not comparable")
    counts=[len(words(la["text"])),len(words(lb["text"]))]
    return {"model":a["model"],"version":a["version"],"word_counts":counts,"source_fraction_ai":a["fraction_ai"],"candidate_fraction_ai":b["fraction_ai"],"difference_percentage_points":100*(b["fraction_ai"]-a["fraction_ai"]),"interpretation":"Classifier measurement, not evidence of authorship, technical fidelity or successful editing. Different text lengths and contexts may affect comparability."}
def blind_pairs(graph,plan_doc,seed=42):
    rng=random.Random(seed); pairs=[];key=[]
    for p in plan_doc["patches"]:
        source=graph.nodes[p["span"]]["text"];arr=[("source",source),("candidate",p["text"])]
        rng.shuffle(arr);i=fingerprint({"span":p["span"],"patch":p["patch_hash"]})[:16]
        pairs.append({"id":i,"A":arr[0][1],"B":arr[1][1],"instructions":"Rate each version's clarity, fidelity to known source evidence and authorial fit (1–5); identity withheld. Leave unknowns unresolved."})
        key.append({"id":i,"A":arr[0][0],"B":arr[1][0],"patch_hash":p["patch_hash"]})
    return pairs,key

def mutations():
    source="Method A used 10% fewer tokens than B under dry conditions [7]; comparable recovery was not established. Signed difference: −4.2."
    claims=[{"id":"c","must_contain":["10% fewer tokens","than B","dry conditions","not established"],"must_not_contain":["superior"]}]
    cases=[("valid_identity",source,True),("valid_copyedit",source.replace("Signed difference:","The signed difference was"),True),
        ("quantity",source.replace("10%","11%"),False),("sign",source.replace("−4.2","4.2"),False),
        ("unit",source.replace("tokens","calls"),False),("comparator",source.replace("than B","than C"),False),
        ("condition",source.replace("dry conditions","wet conditions"),False),("negation",source.replace("not established","established"),False),
        ("citation",source.replace("[7]","[8]"),False),("direction",source.replace("fewer","more"),False),
        ("percent",source.replace("10%","10"),False),("unsupported_superiority",source.replace("Method A","Method A superior"),False),
        ("signed_magnitude",source.replace("−4.2","−4.3"),False)]
    rows=[]
    for name,text,expected in cases:
        guards,_=test(source,"<p>"+text+"</p>",claims);actual=all(guards.values())
        rows.append({"case":name,"expected_accept":expected,"actual_accept":actual,"correct":actual==expected,"failed_guards":[k for k,v in guards.items() if not v]})
    bad=[r for r in rows if not r["expected_accept"]];good=[r for r in rows if r["expected_accept"]]
    return {"dataset":"synthetic fixed claim-literal benchmark; not general semantic accuracy","cases":rows,"correct":sum(r["correct"] for r in rows),"total":len(rows),"mutation_rejection_recall":sum(not r["actual_accept"] for r in bad)/len(bad),"valid_acceptance":sum(r["actual_accept"] for r in good)/len(good)}
