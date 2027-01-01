#!/usr/bin/env bash
# Offline synthetic responses only. Never submits a manuscript or spends credits.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/pangram-3.8.XXXXXXXX)
echo "Synthetic external evaluation in $run"
src=examples/source.txt
python -m kgec review-annotations "$src" examples/annotations.json "$run/approved.json" --reviewer synthetic-fixture
python -m kgec ingest "$src" "$run/graph.json" --annotations "$run/approved.json"
python -m kgec plan "$src" "$run/graph.json" "$run/plan.json" --replay examples/candidates.json
for variant in source candidate; do
    lock="$run/$variant.json"
    python -m kgec lock "$src" "$run/graph.json" "$run/plan.json" "$lock" --variant "$variant"
    python -m kgec pangram-check "$lock"
    python - "$lock" "$run/$variant-raw.json" <<'PY'
import sys
from kgec.util import load, save
m = load(sys.argv[1])
text = m["text"]
a, b = m["offsets"]
def window(start,end,label):
    return {"start_index":start,"end_index":end,"text":text[start:end],
            "label":label,"confidence":"Low"}
save(sys.argv[2], {
    "stage":"STAGE_SUCCESS","version":"synthetic-fixture","text":text,
    "fraction_ai":0.2,"fraction_ai_assisted":0.3,"fraction_human":0.5,
    "windows":[window(0,a["end"],"AI-Assisted"),window(a["end"]-12,b["end"],"Human Written"),
               {"start_index":0,"end_index":5,"text":"wrong","label":"AI-Generated","confidence":"Low"}]
})
PY
    python -m kgec pangram-import "$lock" "$run/$variant-raw.json" "$run/$variant-report.json" --task-id "synthetic-$variant"
    python -m kgec pangram-brief "$lock" "$run/$variant-report.json" "$run/$variant.md"
done
python -m kgec compare "$run/source-report.json" "$run/candidate-report.json" "$run/source.json" "$run/candidate.json" "$run/comparison.json"
python -m kgec.pangram_mcp "$run/source.json" "$run/unused.json" >"$run/mcp.jsonl" <<'RPC'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"fixture","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"pangram_preflight","arguments":{}}}
RPC
python - "$run" <<'PY'
import json,sys
from pathlib import Path
from kgec.util import load
root=Path(sys.argv[1])
report=load(root/"source-report.json")
assert report["audit"]["submissions"]==0 and report["origin"]=="imported"
assert report["unmapped_windows"]==[2]
assert [p["windows"] for p in report["paragraphs"]]==[[0,1],[1]]
assert [p["changed"] for p in load(root/"comparison.json")["paragraphs"]]==[True,False]
messages=[json.loads(line)["result"] for line in (root/"mcp.jsonl").read_text().splitlines()]
assert [t["name"] for t in messages[1]["tools"]]==["pangram_preflight"]
assert json.loads(messages[2]["content"][0]["text"])["lock_hash"]==report["lock_hash"]
assert not (root/"unused.json").exists()
PY
