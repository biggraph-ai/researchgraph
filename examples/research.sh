#!/usr/bin/env bash
# Synthetic fixtures only. Human review is required for actual documents.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/research-3.2.XXXXXXXX)
echo "Synthetic research graph in $run"
src=examples/research.md
python -m kgec extract "$src" "$run/draft.json"
python - "$run" <<'PY'
from pathlib import Path
import sys
from kgec.util import load, save
root = Path(sys.argv[1])
draft = load(root/"draft.json")
assert set(draft["annotations"]) == {"b:01:01", "b:01:02"}
claim = draft["annotations"]["b:01:01"]["claims"][0]
assert claim["fact"]["comparator"] == "Method B"
claim["evidence"] = [{"span":"b:01:03","quote":"The token counts were recorded under dry conditions."}]
save(root/"fixture.json", draft)
save(root/"candidates.json", {"candidates":{
    "b:01:01":{"html":"Under dry conditions, Method A used 10% fewer tokens than Method B [7]. Details follow."},
    "b:01:02":{"html":"Trial A lasted 20 s under dry conditions [8]."}
}})
PY
python -m kgec review-annotations "$src" "$run/fixture.json" "$run/review.json" --reviewer synthetic-fixture
python -m kgec ingest "$src" "$run/graph.json" --annotations "$run/review.json"
python -m kgec query "$src" "$run/graph.json" "$run/neighbors.json" --start claim:b:01:01:0 --depth 2
python -m kgec conflicts "$src" "$run/graph.json" "$run/conflicts.json"
python -m kgec visualize "$src" "$run/graph.json" "$run/cytoscape.json"
python -m kgec plan "$src" "$run/graph.json" "$run/plan.json" --replay "$run/candidates.json"
python -m kgec compile "$src" "$run/graph.json" "$run/plan.json" "$run/preview.md" --preview --report "$run/report.json"
python - "$run" <<'PY'
from pathlib import Path
import sys
from kgec.util import load
root = Path(sys.argv[1])
plan = load(root/"plan.json")
assert [p["span"] for p in plan["patches"]] == ["b:01:01"]
assert any(d["decision"]=="REJECT" and not d["guards"]["quantity_units"] for d in plan["decisions"])
assert not load(root/"conflicts.json")["conflicts"]
assert "20 ms" in (root/"preview.md").read_text()
assert any(n["type"]=="evidence" for n in load(root/"neighbors.json")["nodes"])
elements = load(root/"cytoscape.json")["elements"]
ids = {n["data"]["id"] for n in elements["nodes"]}
assert all({e["data"]["source"],e["data"]["target"]} <= ids for e in elements["edges"])
print(len(ids), "nodes and",len(elements["edges"]), "edges")
PY
