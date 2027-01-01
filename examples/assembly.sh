#!/usr/bin/env bash
# Synthetic writing and approvals only. No network calls or TeX execution.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/assembly-3.9.XXXXXXXX)
echo "Synthetic assembly in $run"
src=examples/paragraphs.md
python - "$run" "$src" <<'PY'
import sys
from pathlib import Path

from kgec.assembly import build
from kgec.compiler import approvals_for, compile_document
from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.subgraphs import build as snapshot
from kgec.technical import assess, decide
from kgec.util import load, save
from kgec.writing import Workspace

root, source = map(Path, sys.argv[1:])

def simulate_reviews(graph, src, plan):
    rows = []
    for patch, case in zip(plan["patches"], assess(graph, src, plan)["patches"], strict=True):
        sid = patch["span"]
        rows += approvals_for(plan, patch["writing"]["author_id"], "author", [sid])
        for claim in case["claims"]:
            assert claim["evidence"]
            rows = decide(graph, src, plan, rows, span=sid, claim=claim["obligation"]["id"],
                          reviewer="synthetic-specialist", decision="approve",
                          reason="Simulated check of the dry run measurement and scope.",
                          quote=patch["text"], evidence=[n["id"] for n in claim["evidence"]],
                          acknowledge=[f["code"] for f in claim["findings"]])
    return rows

def submit(graph, src, target, text, outline=None):
    snap = snapshot(graph, src, target, outline=outline)
    workspace = Workspace(graph, src, snap, "synthetic-author", outline=outline)
    draft = workspace.draft(workspace.start(), "Unfinished synthetic notes.")
    session = workspace.draft(draft, text)
    return snap, session, workspace.submit(session)

notes = extract(ingest(source))
outline = load("examples/outline.json")
examples = [
    ("b:01:01", "b:01:03", "Dry run token counts were 90 for Method A and 100 for Method B.",
     "Under dry conditions, Method A used 10% fewer tokens than Method B [7]."),
    ("b:01:02", "b:01:04", "Trial A elapsed time was 20 ms in the dry run.",
     "Under dry conditions, Trial A lasted 20 ms [8]."),
]
for sid, table, quote, _ in examples:
    notes["annotations"][sid]["claims"][0]["evidence"] = [{"span":table,"quote":quote}]
g = ingest(source, review_annotations(source, notes, "synthetic-fixture"))
save(root/"graph.json",g.raw)
drafts = []
for index,(sid,_,_,text) in enumerate(examples,1):
    item = submit(g,source,sid,text)
    for label,record in zip(["snapshot","session","plan"],item,strict=True):
        save(root/f"{index}-{label}.json",record)
    save(root/f"{index}-reviews.json", simulate_reviews(g,source,item[2]))
    drafts.append(submit(g,source,f"P{index}",text,outline))

for fmt in ("md","docx","tex","txt"):
    plan = build(g,source,drafts[::-1],outline=outline,fmt=fmt)
    rows = simulate_reviews(g,source,plan)
    result = compile_document(g,source,plan,root/f"outline.{fmt}",rows)
    save(root/f"outline-{fmt}-plan.json",plan)
    save(root/f"outline-{fmt}-reviews.json",rows)
    save(root/f"outline-{fmt}-report.json",result)
    assert result["structure_verified"] and result["new_paragraphs"] == 2

tex = Path("examples/paper.tex")
inventory = ingest(tex)
table = next(n for n in inventory.spans if n["kind"]=="table")
notes = extract(inventory)
sid, = notes["annotations"]
notes["annotations"][sid]["claims"][0]["evidence"]=[{"span":table["id"],"quote":"A & 20 ms"}]
g=ingest(tex,review_annotations(tex,notes,"synthetic-fixture"))
new = "Under dry conditions, Trial A lasted 20 ms. Details follow."
plan=build(g,tex,[submit(g,tex,sid,new)])
rows=simulate_reviews(g,tex,plan)
report=compile_document(g,tex,plan,root/"reconstructed.tex",rows)
save(root/"tex-report.json",report)
assert (root/"reconstructed.tex").read_bytes()==tex.read_bytes().replace(g.nodes[sid]["text"].encode(),new.encode())
PY
python -m kgec assembly build "$src" "$run/graph.json" "$run/assembly.json" \
    --item "$run/2-snapshot.json" "$run/2-session.json" "$run/2-plan.json" \
    --item "$run/1-snapshot.json" "$run/1-session.json" "$run/1-plan.json"
context=("$src" "$run/graph.json" "$run/assembly.json")
reviews=(--reviews "$run/1-reviews.json" --reviews "$run/2-reviews.json")
python -m kgec assembly inspect "${context[@]}" "${reviews[@]}" --report "$run/audit.json"
python -m kgec compile "${context[@]}" "$run/reconstructed.md" "${reviews[@]}" --report "$run/report.json"
python - "$run" "$src" <<'PY'
from pathlib import Path
import sys
from kgec.util import digest,load
root,src=map(Path,sys.argv[1:])
data=load(root/"audit.json")
report=load(root/"report.json")
assert data==report["assembly"] and data["status"]=="READY_TO_COMPILE"
assert [p["span"] for p in data["paragraphs"]]==["b:01:01","b:01:02"]
assert report["sha256"]==digest((root/"reconstructed.md").read_bytes())
assert (root/"reconstructed.md").read_text().split("Table 1.")[1]==src.read_text().split("Table 1.")[1]
assert "Unfinished" not in (root/"assembly.json").read_text()
PY
