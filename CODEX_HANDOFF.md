# KGEC 3.2 handoff

Phase 2 builds on 3.1 commit `813b309`. Read AGENTS.md and README.md first. Create a new feature branch for subsequent development. Keep private manuscripts, author corpora, graphs, credentials and run artifacts out of Git.

## Reproduce offline

Install Nimbus Roman via `fonts-urw-base35` or set `KGEC_FONT_DIR`. From a fresh checkout run the following.

```sh
uv sync --locked
. .venv/bin/activate
python -m unittest discover -s tests -v
python -m kgec mutations runs/mutations.json
python -m kgec.schemas runs/schemas
bash examples/replay.sh
bash examples/research.sh
```

Use new filenames for subsequent runs. The replay creates its own fresh directory. CI runs the offline workflow on Python 3.11 and 3.12. Live model and Pangram APIs remain unverified. Keep uploads opt-in and classifier measurements isolated from generation and acceptance.

## Integrity boundaries

- `schemas.py` defines strict Pydantic contracts and exports JSON Schema. `config.py` validates local limits. The CLI uses `transactions.py` for exclusive publication. Register any new command's outputs there.
- `review-annotations` records explicit source-bound approval of a checked mapping or corrected suggestion envelope. Rebuild 3.0 and 3.1 artifacts. Graph construction checks reviewed claims, policies, relationships and structural metadata. Source verification re-extracts the manuscript before planning and compilation.
- Context includes the full connected dependency set, excluding document membership and reading order from traversal. A patch depends on this context. Disconnected graph changes can preserve approvals.
- Review and feedback history use new files with `--previous`. Preserve all past rejections. Reviewer labels remain self-attested. Local file hashes cannot authenticate a reviewer or prevent omission of history.
- The compiler renders verified bytes. CLI publication links the report before the document, with rollback on handled errors. Hard links are required. Crash recovery and durable multi-file transactions remain open.

## Typed graph

- `science.py` handles the offline measurement grammar and citation keys. `research.py` derives source mentions and relations, groups potential conflicts and exposes query and Cytoscape data. The existing indexed adjacency lists support traversal without another runtime dependency.
- `extract` produces unreviewed suggestions only. `Graph` rebuilds the typed graph on load. `editing_context` rejects connected conflicts before generation and again at commit. `check_candidate` protects referenced evidence and reviewed tags. The same scientific guards run on replay and model candidates.
- Keep the original 13 mutation outcomes separate from the additional 20 scientific scenarios. Extend the grammar alongside positive and negative test pairs. Basic sentence splitting, exact name matching and limited unit syntax leave many research claims outside its scope.

## Next phase

Build paragraph subgraphs and writing briefs using source block IDs and stable paragraph anchors. Keep exploratory query depth separate from required evidence closure. Preserve independent patch approvals. Later work includes TeX parsing, authenticated review, independent technical review and controlled multi-author studies.
