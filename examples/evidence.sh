#!/usr/bin/env bash
# Offline retrieval benchmark. The expected spans belong to the synthetic fixture.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/evidence-3.13.XXXXXXXX)
echo "Synthetic evidence in $run"
python -m kgec evidence examples/paragraphs.md "$run/report.json"
python -m kgec verify-evidence examples/paragraphs.md "$run/report.json"
python - "$run/report.json" <<'PY'
from sys import argv
from kgec.util import load
report=load(argv[1])
assert report["status"]=="ADVISORY"
rows=report["claims"]
assert [r["candidates"][0]["span"] for r in rows]==["b:01:03","b:01:04"]
assert all(len(r["candidates"])==1 and not r["linked"] for r in rows)
PY
