#!/usr/bin/env bash
# Run from the repository root with the project environment activated.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/demo-3.2.XXXXXXXX)
echo "Synthetic run in $run"
python -m kgec review-annotations examples/source.txt examples/annotations.json "$run/approved.json" --reviewer synthetic-fixture
python -m kgec ingest examples/source.txt "$run/graph.json" --annotations "$run/approved.json"
python -m kgec profile examples/corpus.json "$run/profile.json"
python -m kgec plan examples/source.txt "$run/graph.json" "$run/plan.json" --replay examples/candidates.json --profile "$run/profile.json"
python -m kgec compile examples/source.txt "$run/graph.json" "$run/plan.json" "$run/example_preview.txt" --preview --report "$run/validation.json"
python -m kgec mutations "$run/mutations.json"
python -m kgec blind "$run/graph.json" "$run/plan.json" "$run/blind_pairs.json" "$run/blind_key.json"
python -m kgec lock examples/source.txt "$run/graph.json" "$run/plan.json" "$run/source_locked.json" --variant source
python -m kgec lock examples/source.txt "$run/graph.json" "$run/plan.json" "$run/candidate_locked.json" --variant candidate
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import digest, load
root = Path(sys.argv[1])
report = load(root/"validation.json")
assert report["edited_spans"] == 1 and report["status"] == "UNAPPROVED_PREVIEW"
assert digest((root/"example_preview.txt").read_bytes()) == report["sha256"]
assert load(root/"source_locked.json")["text_sha256"] != load(root/"candidate_locked.json")["text_sha256"]
assert len(load(root/"blind_pairs.json")) == len(load(root/"blind_key.json")) == 1
PY
