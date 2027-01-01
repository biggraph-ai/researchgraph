# KGEC 3.3 handoff

Phase 3 builds on 3.2 commit `6cabbeb`. Read AGENTS.md and README.md first. Create a new feature branch for subsequent development. Keep private manuscripts, author corpora, graphs, credentials and run artifacts out of Git.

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
bash examples/paragraphs.sh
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

## Paragraph subgraphs

- `kgec/subgraphs.py` builds deterministic manuscript or outline snapshots. `Graph.closure` is shared with the compiler. Preserve complete evidence closure, protected source policies and context limits. `kgec/paragraph_cli.py` registers build, inspect, validate, impact and brief.
- Reuse 3.2 graphs. The new 3.3 contracts are exported alongside the six unchanged contracts. Manual objectives and preferences are local inputs. Outlines reference reviewed claim IDs from one source. They supply no new scientific facts.
- Inspect checks local hashes only. Revalidate against the current inputs before use. Impact detects stale dependencies on demand. Store revisions separately. Missing claim-level evidence and connected conflicts prevent writing briefs. Readiness grants no patch approval.
- See README.md for runnable commands and examples/paragraphs.sh for a two-revision synthetic workflow. Keep author drafts and evidence local.

## Next phase

Extend document ingestion and structure extraction. Preserve block and paragraph provenance across parsing, especially around TeX syntax, equations, tables and multi-column PDFs. Current paragraph anchors follow extracted blocks. New parser versions must invalidate affected snapshots or migrate them with explicit checks. Later work includes personalized writing sessions, independent review, authenticated identities and controlled multi-author studies.
