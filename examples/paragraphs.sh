#!/usr/bin/env bash
# Offline, synthetic data only. Never automate human approval for real manuscripts.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/paragraphs-3.3.XXXXXXXX)
echo "Synthetic paragraph run in $run"
src=examples/paragraphs.md
outline=examples/outline.json
graph="$run/graph.json"
python -m kgec extract "$src" "$run/draft.json"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load, save
root = Path(sys.argv[1])
draft = load(root/"draft.json")
for sid, target, quote in [
    ("b:01:01","b:01:03","Dry run token counts were 90 for Method A and 100 for Method B."),
    ("b:01:02","b:01:04","Trial A elapsed time was 20 ms in the dry run.")
]:
    draft["annotations"][sid]["claims"][0]["evidence"] = [{"span":target,"quote":quote}]
save(root/"checked.json",draft)
outline = load("examples/outline.json")
outline["paragraphs"][0]["objective"] = "Present Method B as the baseline and retain the dry-run qualification."
save(root/"revised.json",outline)
PY
python -m kgec review-annotations "$src" "$run/checked.json" "$run/approved.json" --reviewer synthetic-fixture
python -m kgec ingest "$src" "$graph" --annotations "$run/approved.json"
python -m kgec subgraph build "$src" "$graph" --paragraph b:01:01 --objective "Compare token use under dry conditions." --output "$run/source.json"
python -m kgec brief "$src" "$graph" "$run/source.json" --output "$run/source.md"
python -m kgec subgraph build "$src" "$graph" --outline "$outline" --paragraph P2 --output "$run/p2.json"
python -m kgec subgraph inspect "$run/p2.json"
python -m kgec subgraph validate "$src" "$graph" "$run/p2.json" --outline "$outline"
python -m kgec subgraph impact "$src" "$graph" "$run/source.json" "$run/p2.json" --outline "$run/revised.json" --output "$run/impact.json"
python -m kgec subgraph build "$src" "$graph" --outline "$run/revised.json" --paragraph P2 --previous "$run/p2.json" --output "$run/p2-v2.json"
python -m kgec brief "$src" "$graph" "$run/p2-v2.json" --outline "$run/revised.json" --output "$run/brief.md"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load
root=Path(sys.argv[1])
assert [r["status"] for r in load(root/"impact.json")]==["READY_TO_DRAFT","INVALIDATED"]
assert load(root/"p2-v2.json")["history"]==[load(root/"p2.json")["version_hash"]]
text=(root/"brief.md").read_text()
assert all(term in text for term in ("Method B as the baseline","20 ms","90 for Method A","b:01:04"))
PY
