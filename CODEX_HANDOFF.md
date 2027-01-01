# KGEC 3.1 handoff

Phase 1 builds on 3.0 commit `9e201db`. Read AGENTS.md and README.md first. Create a new feature branch for subsequent development. Keep private manuscripts, author corpora, graphs, credentials and run artifacts out of Git.

## Reproduce offline

Install Nimbus Roman via `fonts-urw-base35` or set `KGEC_FONT_DIR`. From a fresh checkout run the following.

```sh
uv sync --locked
. .venv/bin/activate
python -m unittest discover -s tests -v
python -m kgec mutations runs/mutations.json
python -m kgec.schemas runs/schemas
bash examples/replay.sh
```

Use new filenames for subsequent runs. The replay creates its own fresh directory. CI runs the offline workflow on Python 3.11 and 3.12. Live model and Pangram APIs remain unverified. Keep uploads opt-in and classifier measurements isolated from generation and acceptance.

## Integrity boundaries

- `schemas.py` defines strict Pydantic contracts and exports JSON Schema. `config.py` validates local limits. The CLI uses `transactions.py` for exclusive publication. Register any new command's outputs there.
- `review-annotations` records explicit source-bound approval of a checked mapping or corrected suggestion envelope. Rebuild 3.0 artifacts. Graph construction checks reviewed claims, policies, relationships and structural metadata. Source verification re-extracts the manuscript before planning and compilation.
- Context includes the full connected dependency set, excluding document membership and reading order from traversal. A patch depends on this context. Disconnected graph changes can preserve approvals.
- Review and feedback history use new files with `--previous`. Preserve all past rejections. Reviewer labels remain self-attested. Local file hashes cannot authenticate a reviewer or prevent omission of history.
- The compiler renders verified bytes. CLI publication links the report before the document, with rollback on handled errors. Hard links are required. Crash recovery and durable multi-file transactions remain open.

## Next phase

Start with typed, source-anchored quantities, units, comparators and conditions. Test changes to unit bindings and entity assignments even when all numbers remain identical. Current literal guards can miss those changes. Keep proposals pending independent author and technical review. Later work includes paragraph subgraphs, TeX parsing, font preservation, authenticated review, independent semantic review and controlled multi-author studies.
