#!/usr/bin/env bash
# Local source processing only. No TeX commands or external resources are executed.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/ingestion-3.4.XXXXXXXX)
echo "Synthetic ingestion in $run"
src=examples/paper.tex
python -m kgec ingest examples/fixture.bib "$run/bib.json"
python -m kgec ingest "$src" "$run/inventory.json"
python -m kgec extract "$src" "$run/draft.json"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load,save
root=Path(sys.argv[1])
g=load(root/"inventory.json")
table=next(n for n in g["nodes"] if n["type"]=="source_block" and n["kind"]=="table")
draft=load(root/"draft.json")
sid,=draft["annotations"]
draft["annotations"][sid]["claims"][0]["evidence"]=[{"span":table["id"],"quote":"A & 20 ms"}]
save(root/"checked.json",draft)
save(root/"replay.json",{"candidates":{sid:{"html":"Under dry conditions, Trial A lasted 20 ms. Details follow."}}})
PY
python -m kgec review-annotations "$src" "$run/checked.json" "$run/approval.json" --reviewer synthetic-fixture
python -m kgec ingest "$src" "$run/graph.json" --annotations "$run/approval.json"
python -m kgec bibliography "$src" "$run/graph.json" examples/fixture.bib "$run/citations.json"
python -m kgec plan "$src" "$run/graph.json" "$run/plan.json" --replay "$run/replay.json"
python -m kgec compile "$src" "$run/graph.json" "$run/plan.json" "$run/preview.tex" --preview --report "$run/report.json"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load
root=Path(sys.argv[1])
report=load(root/"report.json")
g=load(root/"graph.json")
assert report["structure_verified"] and report["edited_spans"]==1
assert len([e for e in g["edges"] if e["type"]=="REFERS_TO"])==3
assert len([e for e in g["edges"] if e["type"]=="CAPTION_OF"])==2
refs=load(root/"citations.json")
assert len(refs["links"])==1 and not refs["missing"]
assert (root/"preview.tex").read_bytes()==Path("examples/paper.tex").read_bytes().replace(
    b"Trial A lasted 20 ms under dry conditions. Further details follow.",
    b"Under dry conditions, Trial A lasted 20 ms. Details follow.")
PY
