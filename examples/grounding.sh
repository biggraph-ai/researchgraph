#!/usr/bin/env bash
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/grounding-3.14.XXXXXXXX)
echo "Synthetic citation review in $run"
python -m kgec reference-map examples/paragraphs.md examples/grounding.bib "$run/map.json"
for command in evidence verify-evidence; do
  python -m kgec "$command" examples/paragraphs.md "$run/report.json" \
    --library examples/grounding.json --references "$run/map.json" "$@"
done
python - "$run/report.json" <<'PY'
from sys import argv
from kgec.util import load
a,b=load(argv[1])["claims"]
assert a["citations"][0]["passage"]["status"]=="UNREVIEWED"
assert not a["linked"] and not a["discovery"]
assert b["citations"][0]["status"]=="UNMAPPED"
PY
