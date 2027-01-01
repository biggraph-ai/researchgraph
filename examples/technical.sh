#!/usr/bin/env bash
# Synthetic fixture only. All labels, technical judgments and approvals are simulated.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/technical-3.7.XXXXXXXX)
echo "Synthetic technical review in $run"
src=examples/paragraphs.md
python - "$run" "$src" <<'PY'
from pathlib import Path
import sys

from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.subgraphs import build
from kgec.util import save
from kgec.writing import Workspace

root, src = map(Path, sys.argv[1:])
notes = extract(ingest(src))
notes["annotations"]["b:01:01"]["claims"][0]["evidence"] = [
    {"span":"b:01:03","quote":"Dry run token counts were 90 for Method A and 100 for Method B."}
]
graph = ingest(src, review_annotations(src, notes, "synthetic-fixture"))
save(root/"graph.json", graph.raw)
w = Workspace(graph, src, build(graph, src, "b:01:01"), "synthetic-author")
session = w.draft(w.start(), "Under dry conditions, Method A used 10% fewer tokens than Method B [7].")
save(root/"plan.json", w.submit(session))
PY
context=("$src" "$run/graph.json" "$run/plan.json")
claim=(--span b:01:01 --claim claim:b:01:01:0 --reviewer synthetic-specialist)
python -m kgec review "$run/plan.json" "$run/author.json" --span b:01:01 --role author --reviewer synthetic-author
python -m kgec technical inspect "${context[@]}" "$run/initial.json" --previous "$run/author.json"
python -m kgec technical decide "${context[@]}" "$run/open.json" "${claim[@]}" \
    --previous "$run/author.json" --decision uncertain \
    --reason "Confirm which method supplies the denominator for the percentage."
python -m kgec technical brief "${context[@]}" "$run/open.md" --previous "$run/open.json"
if python -m kgec compile "${context[@]}" "$run/blocked.md" --reviews "$run/open.json" --report "$run/blocked.json" 2>"$run/blocked.log"; then
    echo "An unresolved technical question reached final output" >&2
    exit 1
fi
python -m kgec technical decide "${context[@]}" "$run/resolved.json" "${claim[@]}" \
    --previous "$run/open.json" --decision approve --evidence evidence:b:01:03:9:72 \
    --quote "Under dry conditions, Method A used 10% fewer tokens than Method B [7]." \
    --reason "Table 1 gives 90 tokens for A and 100 for B. The decrease is 10 divided by the B baseline of 100. The dry condition and citation remain intact."
python -m kgec technical brief "${context[@]}" "$run/resolved.md" --previous "$run/resolved.json"
python -m kgec compile "${context[@]}" "$run/synthetic.md" --reviews "$run/resolved.json" --report "$run/report.json"
python - "$run" <<'PY'
from pathlib import Path
import sys
from kgec.util import fingerprint, load
root = Path(sys.argv[1])
assert not (root/"blocked.md").exists() and not (root/"blocked.json").exists()
assert "technical approval" in (root/"blocked.log").read_text()
assert load(root/"initial.json")["status"] == "PENDING"
assert "UNCERTAIN" in (root/"open.md").read_text()
brief = (root/"resolved.md").read_text()
assert "UNCERTAIN" in brief and "APPROVED" in brief
rows = load(root/"resolved.json")
assert rows[-1]["previous_hash"] == rows[-2]["record_hash"]
report = load(root/"report.json")
assert report["status"] == "REVIEW_APPROVED"
assert report["technical_review"]["reviews_hash"] == fingerprint(rows)
assert rows[-1]["quote"] in (root/"synthetic.md").read_text()
PY
