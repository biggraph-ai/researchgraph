#!/usr/bin/env bash
# Synthetic evidence fixture only. Start without drafts or approval records.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/workspace-3.11.XXXXXXXX)
python - "$run/graph.json" <<'PY'
import sys
from kgec.graph import ingest,review_annotations
from kgec.research import extract
from kgec.util import save
src="examples/paragraphs.md"
notes=extract(ingest(src))
for sid,table,quote in [
    ("b:01:01","b:01:03","Dry run token counts were 90 for Method A and 100 for Method B."),
    ("b:01:02","b:01:04","Trial A elapsed time was 20 ms in the dry run.")]:
    notes["annotations"][sid]["claims"][0]["evidence"]=[dict(span=table,quote=quote)]
save(sys.argv[1],ingest(src,review_annotations(src,notes,"synthetic-fixture")).raw)
PY
echo "Project in $run"
if [[ " $* " != *" --accounts "* ]]; then set -- --demo-only "$@"; fi
exec python -m kgec workspace examples/paragraphs.md "$run/graph.json" "$run/project" --author Ada "$@"
