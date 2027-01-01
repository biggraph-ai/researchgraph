#!/usr/bin/env bash
# Synthetic test only. All consent, verification and approval records are simulated.
set -euo pipefail
mkdir -p runs
run=$(mktemp -d runs/voice-3.5.XXXXXXXX)
echo "Synthetic voice run in $run"
python - "$run" <<'PY'
from pathlib import Path
import sys
from kgec.util import save, atomic_write
root=Path(sys.argv[1])
rows=[]
for i,text in enumerate([
    "We measured token use under dry conditions.",
    "Token counts fell during the trial.",
    "The baseline used more tokens.",
    "Held-out passage about token use.",
    "Unverified sample about tokens.",
]):
    rows.append(dict(author_id="synthetic-author",document_id=f"fixture-{i}",role="results",
                     split="heldout" if i==3 else "train",consent=True,text=text,
                     provenance="unverified" if i==4 else "author_verified"))
save(root/"corpus.json",rows)
save(root/"rules.json",dict(author_id="synthetic-author",roles={"results":{
    "preferred":{"token use":["token consumption"]},"avoid":["obviously"]}}))
atomic_write(root/"before.txt","Obviously, token consumption varied.")
atomic_write(root/"after.txt","Token use varied under dry conditions.")
PY
kgec_demo() { python -m kgec "$@"; }
profile="$run/profile.json"
kgec_demo profile "$run/corpus.json" "$profile" --rules "$run/rules.json"
kgec_demo voice retrieve "$profile" "$run/before.txt" "$run/examples.json" --role results
kgec_demo voice compare "$profile" "$run/before.txt" "$run/after.txt" "$run/comparison.json" --role results
kgec_demo voice evaluate "$profile" "$run/evaluation.json"
kgec_demo voice forget "$profile" "$run/revised.json" --document fixture-0
src=examples/source.txt
kgec_demo review-annotations "$src" examples/annotations.json "$run/approved.json" --reviewer synthetic-fixture
kgec_demo ingest "$src" "$run/graph.json" --annotations "$run/approved.json"
kgec_demo plan "$src" "$run/graph.json" "$run/plan.json" --profile "$profile" --replay examples/candidates.json
kgec_demo review "$run/plan.json" "$run/review.json" --reviewer synthetic-author --role author --span b:01:00 --preference "Keep dry conditions explicit."
kgec_demo learn "$run/plan.json" "$run/review.json" "$run/memory.json"
src=examples/paragraphs.md
kgec_demo extract "$src" "$run/draft.json"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load,save
root=Path(sys.argv[1])
draft=load(root/"draft.json")
draft["annotations"]["b:01:01"]["claims"][0]["evidence"]=[
    {"span":"b:01:03","quote":"Dry run token counts were 90 for Method A and 100 for Method B."}]
save(root/"checked.json",draft)
PY
kgec_demo review-annotations "$src" "$run/checked.json" "$run/checked-approved.json" --reviewer synthetic-fixture
kgec_demo ingest "$src" "$run/paragraph-graph.json" --annotations "$run/checked-approved.json"
kgec_demo subgraph build "$src" "$run/paragraph-graph.json" --paragraph b:01:01 --objective "Compare token use under dry conditions." --output "$run/snapshot.json"
kgec_demo brief "$src" "$run/paragraph-graph.json" "$run/snapshot.json" --profile "$profile" --memory "$run/memory.json" --output "$run/brief.md"
python - "$run" <<'PY'
import sys
from pathlib import Path
from kgec.util import load
root=Path(sys.argv[1])
brief=(root/"brief.md").read_text()
assert "Keep dry conditions explicit." in brief and "We measured token use" in brief
assert "Keep dry conditions explicit." not in (root/"snapshot.json").read_text()
assert "Held-out passage" not in (root/"profile.json").read_text()
assert "Unverified sample" not in brief
assert load(root/"evaluation.json")["roles"]["results"]["measured_documents"]==1
assert load(root/"examples.json")["examples"][0]["document_id"]=="fixture-0"
assert load(root/"comparison.json")["source_terms"]["alternatives"]=={"token consumption":"token use"}
assert load(root/"revised.json")["profiles"]["results"]["status"]=="provisional"
PY
