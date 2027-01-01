#!/usr/bin/env bash
# Offline synthetic writing session. Attribution, consent and reviews are simulated.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/writing-3.6.XXXXXXXX)
echo "Synthetic writing run in $run"
src=examples/paragraphs.md
graph="$run/graph.json"
python - "$run" "$src" <<'PY'
import sys
from pathlib import Path

from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.util import atomic_write, save
from kgec.voice import build_profile

root, source = map(Path, sys.argv[1:])
notes = extract(ingest(source))
notes["annotations"]["b:01:01"]["claims"][0]["evidence"] = [
    {"span":"b:01:03","quote":"Dry run token counts were 90 for Method A and 100 for Method B."}
]
approval = review_annotations(source, notes, "synthetic-fixture")
save(root/"graph.json", ingest(source, approval).raw)
save(root/"profile.json", build_profile([
    dict(author_id="synthetic-author", document_id="fixture", role="results",
         consent=True, provenance="author_verified", split="train",
         text="We compared token counts in the pilot study.")
], rules={"author_id":"synthetic-author","roles":{"results":{"preferred":{"tokens":["token count"]}}}}))
atomic_write(root/"first.txt", "Under dry conditions, Method A used 11% fewer tokens than Method B [8].\n")
atomic_write(root/"second.txt", "Under dry conditions, Method A used 10% fewer tokens than Method B [7].\n")
PY
python -m kgec subgraph build "$src" "$graph" --paragraph b:01:01 --objective "Compare token use under the tested conditions." --output "$run/snapshot.json"
write_step() {
    local action=$1
    shift
    python -m kgec write "$action" "$src" "$graph" "$run/snapshot.json" --author synthetic-author --profile "$run/profile.json" "$@"
}
write_step start --output "$run/start.json" --brief "$run/brief.md"
write_step draft "$run/start.json" --text "$run/first.txt" --output "$run/v1.json"
write_step feedback "$run/v1.json" --output "$run/feedback.md"
if write_step submit "$run/v1.json" --output "$run/blocked.json" 2>"$run/blocked.log"; then
    echo "Invalid revision escaped review checks" >&2
    exit 1
fi
write_step draft "$run/v1.json" --text "$run/second.txt" --output "$run/v2.json"
write_step export "$run/v2.json" --revision 1 --output "$run/prior.txt"
write_step feedback "$run/v2.json" --output "$run/revised.md"
write_step submit "$run/v2.json" --output "$run/plan.json"
python -m kgec compile "$src" "$graph" "$run/plan.json" "$run/preview.md" --preview --report "$run/report.json"
python - "$run" "$src" <<'PY'
import sys
from pathlib import Path
from kgec.util import load

root, source = map(Path, sys.argv[1:])
assert not (root/"blocked.json").exists()
assert "Resolve draft checks" in (root/"blocked.log").read_text()
assert "Source citations · [7]" in (root/"feedback.md").read_text()
assert "We compared token counts" in (root/"brief.md").read_text()
assert (root/"prior.txt").read_text() == (root/"first.txt").read_text().strip()
plan = load(root/"plan.json")
assert plan["decisions"][0]["decision"] == "PENDING_REVIEW"
assert plan["patches"][0]["writing"]["number"] == 2
assert load(root/"report.json")["status"] == "UNAPPROVED_PREVIEW"
assert (root/"preview.md").read_text() == source.read_text().replace(
    "Method A used 10% fewer tokens than Method B under dry conditions [7].",
    (root/"second.txt").read_text().strip())
PY
