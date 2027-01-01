# KGEC 3.14 handoff

Phase 14 builds on 3.13 commit `182b50c`. Read AGENTS.md and README.md first. Create a new feature branch for subsequent development. Keep private manuscripts, author corpora, graphs, credentials and run artifacts out of Git.

## Reproduce offline

Install Nimbus Roman via `fonts-urw-base35` or set `KGEC_FONT_DIR`. From a fresh checkout run the following.

```sh
uv sync --locked
. .venv/bin/activate
python -m unittest discover -s tests -v
python -m kgec mutations runs/mutations.json
python -m kgec.schemas runs/schemas
python -m kgec pilot examples/paragraphs.md runs/pilot.json
bash examples/replay.sh
bash examples/research.sh
bash examples/paragraphs.sh
bash examples/ingestion.sh
bash examples/voice.sh
bash examples/writing.sh
bash examples/technical.sh
bash examples/pangram.sh
bash examples/assembly.sh
bash examples/evidence.sh
bash examples/grounding.sh
```

Use new filenames for subsequent runs. The replay creates its own fresh directory. CI runs the offline workflow on Python 3.11 and 3.12. Live model and Pangram APIs remain unverified. Keep uploads opt-in and classifier measurements isolated from generation and acceptance.

## Integrity boundaries

- `schemas.py` defines strict Pydantic contracts and exports JSON Schema. `config.py` validates local limits. The CLI uses `transactions.py` for exclusive publication. Register any new command's outputs there.
- `review-annotations` records explicit source-bound approval of a checked mapping or corrected suggestion envelope. Rebuild pre-3.4 artifacts after checking all source anchors. Graph construction checks reviewed claims, policies, relationships and structural metadata. Source verification re-extracts the manuscript before planning and compilation.
- Context includes the connected dependency set, excluding document membership and reading order from traversal. Shared concepts and evidence passages are leaves, so reuse does not pull in unrelated claims. A patch depends on this context. Disconnected graph changes can preserve approvals.
- Review and feedback history use new files with `--previous`. Preserve all past rejections. Standalone CLI reviewer labels remain self-attested. Local file hashes cannot authenticate a reviewer or prevent omission of history.
- The compiler renders verified bytes. CLI publication links the report before the document, with rollback on handled errors. Hard links are required. Crash recovery and durable multi-file transactions remain open.

## Typed graph

- `science.py` handles the offline measurement grammar and citation keys. `research.py` derives source mentions and relations, groups potential conflicts and exposes query and Cytoscape data. The existing indexed adjacency lists support traversal without another runtime dependency.
- `extract` produces unreviewed suggestions only. `Graph` rebuilds the typed graph on load. `editing_context` rejects connected conflicts before generation and again at commit. `check_candidate` protects referenced evidence and reviewed tags. The same scientific guards run on replay and model candidates.
- Keep the original 13 mutation outcomes separate from the additional 20 scientific scenarios. Extend the grammar alongside positive and negative test pairs. Basic sentence splitting, exact name matching and limited unit syntax leave many research claims outside its scope.

## Paragraph subgraphs

- `kgec/subgraphs.py` builds deterministic manuscript or outline snapshots. `Graph.closure` is shared with the compiler. Preserve complete evidence closure, protected source policies and context limits. `kgec/paragraph_cli.py` registers build, inspect, validate, impact and brief.
- Use 3.4 graphs and paragraph snapshots. The 3.3 outline schema remains supported after checking claim IDs. Manual objectives and preferences are local inputs. Outlines reference reviewed claim IDs from one source. They supply no new scientific facts.
- Inspect checks local hashes only. Revalidate against the current inputs before use. Impact detects stale dependencies on demand. Store revisions separately. Missing claim-level evidence and connected conflicts prevent writing briefs. Readiness grants no patch approval.
- See README.md for runnable commands and examples/paragraphs.sh for a two-revision synthetic workflow. Keep author drafts and evidence local.

## Document ingestion

- `kgec/ingestion/` implements TXT, Markdown, LaTeX, BibTeX, DOCX and PDF adapters. The same inventory drives approval binding, graph reconstruction, source verification and output checks. Keep structure metadata in the block schema and graph fingerprint.
- LaTeX is parsed offline. Do not execute untrusted manuscripts or follow include commands. Known inline syntax becomes `locked` ranges on an editable block. `ingestion/locks.py` holds the shared helpers, and `safe_candidate` reparses each draft and requires identical locked text in order. Unknown macros, comments, groups and unknown environments still protect the whole block. Extend the list of known syntax only with tests for changed, dropped and reordered expressions. The separate bibliography command accepts an explicit BibTeX path.
- Word edits are limited to plain text runs. Formatted phrases are locked and must be unambiguous, because the writer finds them again by text. Column detection is heuristic. PDF replacement uses Nimbus Roman and can fail conservatively. See README.md for limitations and TEST_RESULTS.md for observed checks.

## Author voice

- Use `voice_models.py` for the 3.5 contracts, `voice.py` for profile revisions, evaluation and explicit preference learning, and `retrieval.py` for local concept and TF-IDF retrieval. Rebuild older profiles and preference files. The 3.2 plan accepts optional voice identity and profile hash fields.
- Keep training, evaluation and external measurements separate. Only verified and consented training passages can appear in a brief. Model sharing requires both upload flags and per-example permission. Terms and explicit preferences accompany opted-in voice requests.
- Briefs can contain private examples. Store them separately from graph snapshots. Forgetting produces a revision, while confirmed deletion removes a single profile file. See README.md for cleanup boundaries.

## Author-led writing

- `writing.py` validates paragraph and profile dependencies, links revision hashes, renders feedback and submits one exact author draft. `writing_cli.py` supports prompt and file input, export and fresh transactional outputs. Run `python -m kgec write --help`.
- The 3.6 session holds all local revisions. The 3.2 plan accepts an optional writing reference inside each patch hash. Approval and compilation check the author label. The independent technical approval is still required. Hashes are unsigned, and an earlier file can be used to fork a session.
- An outline draft carries direct claim IDs and a revision reference. It has no target span and requires assembly before compilation. Numeric and literal checks leave coverage and scientific interpretation to reviewers.
- Keep writing local. No provider or classifier participates. See examples/writing.sh for the failed submission, corrected revision and unapproved preview.

## Independent technical review

- Use `technical inspect` or `technical brief` on an exact plan. `technical decide` appends one claim decision to the review list. Preserve the full latest list via `--previous`. Legacy technical approvals must be redone. Author approvals retain their existing format.
- `technical.py` generates local screening questions and replays the per-patch history. Each approval needs a unique candidate quote, a rationale, all linked evidence IDs and every applicable finding code. Missing direct evidence requires explicit source-only acknowledgment. The same independent specialist resolves open questions. Any rejection blocks the patch.
- `compile_document` revalidates the plan and review history. Technical status covers the claim decisions. Final rendering still requires separate author approval. A preview confers no approval. Local files and self-attested labels cannot guarantee identity or history completeness.
- `examples/technical.sh` demonstrates a blocked compile, an evidence-based resolution and a synthetic final compile. The engine operates on manuscript patches. Outline drafts still require assembly before patch review.

## External evaluation

- Rebuild older locks. `write lock` validates one saved session and selects only its latest paragraph. `lock --span` selects whole source blocks from a validated plan. Omitting the selector includes all nonempty blocks.
- `external.py` binds locks, reports and comparisons. `pangram.py` handles fixed-host REST and conservative text matching. Use `external.measure` for the full consent, budget and saved-task policy. `pangram_mcp.py` is KGEC's local stdio bridge. Launch it for one lock, with no upload capability by default.
- `pangram-check`, `pangram-import`, `pangram-brief` and `compare` are offline. The synthetic demonstration uses imported fixtures. Live use needs a key, explicit consent, the exact lock hash and sufficient credit. Never retry ambiguous submissions automatically. Retain the reservation and task receipt even on report rollback.
- Classifier outputs are isolated from the editor and acceptance gates. No authorship claims. Keep locks, raw responses, receipts and reports private.

## Manuscript assembly

- `assembly.build` verifies submitted revisions against the supplied writing sessions and snapshots. Keep those inputs for independent replay. The plan records revision hashes and selected text without the earlier drafts or private reference corpus.
- `compiler.validate_plan` rechecks the source, context and order. Existing manuscript patches keep their hashes. Outline review slots use page zero and bind the output format and prerequisite patches. They never modify the evidence graph.
- `assembly inspect` replays review histories. Final compilation requires author and independent technical approval for each patch. Existing documents use the source renderers. `reconstruct.py` verifies the structure of newly generated Markdown, TXT, TeX and DOCX. The CLI never runs TeX.
- `examples/assembly.sh` exercises both paths with synthetic decisions. Reviewer names remain self-attested. Inspect final layout and scientific meaning manually.

## Integrated author workspace

Start `bash examples/workspace.sh` for an interactive synthetic run. See README.md for the optional headless browser replay. The CLI starts a loopback server with a fresh capability URL. Keep the server and project files private.

- `studio.py` binds checkpoints to graph, author, profile, outline and format. Reopening validates sessions and rebuilds the active assembly. Writes use numbered exclusive files. A stale tab must reload. Use one process per project.
- `workspace.py` serves three packaged assets and serializes requests. The browser supplies actions and user input. The server derives review targets from the active assembly. Only previously registered, hash-checked documents can be downloaded.
- `workspace.js` renders untrusted prose as text. Drafting, review, assembly and optional evaluation use the existing Python engines. Keep external results out of the plan and release logic. Offline preflight and online consent are separate.
- Save and review on a trusted workstation. The URL token alone grants no project access in authenticated mode. Checkpoints contain private history. The prototype retains complete snapshots and can consume substantial disk space on large projects.

## Authenticated review and manuscript pilot

- `accounts-init` provisions one author and one specialist. The account file is the local trust root. Keep it outside the project and give only the trusted operator filesystem access. The browser receives a session token after login. Only a server-derived identity can enter a decision.
- `studio.py` authenticates checkpoint contents and sequence numbers against the account key and binds projects to their absolute path. Sessions live in memory. The role checks run on the server. The specialist response excludes saved drafts, feedback and output history.
- `verify-release` checks the protected release receipt and all four artifacts. Keep preview, demo, standalone CLI and authenticated outputs distinct. Regression tests exercise changed reviews after release and a forged checkpoint with a recomputed public hash.
- `pilot.py` performs a local unchanged preview with unreviewed proposals only. The real-paper result in TEST_RESULTS.md documents limited extraction coverage. Keep real sources and review outputs out of Git.
- `tests/workspace.cjs` exercises authenticated role switching by default. Pass `--demo-only` to run the earlier workflow. Both use synthetic data.

## Claim extraction and author validation

- `research.extract` retains quantitative facts and adds English qualitative cues. The optional claim category requires a unique verbatim sentence. Graph construction links the claim to the sentence and its numeric citations. Keep unsupported passages for manual inspection.
- `annotate` launches `annotation.Desk` using the local account server. Author selections bind exact evidence in another block. Specialist decisions require a reason. Export authenticates graph, summary and decisions. Open the bundle directory in the writing workspace for verification. Standalone CLI annotations still use self-attested identities.
- `validation.py` reads the authenticated latest checkpoint and summarizes only consented ratings for current revisions. The ratings remain outside the technical assessment, voice model and approval path. Withdrawal excludes responses from future summaries. Earlier checkpoints still contain private data.
- `tests/workspace.cjs` now covers the synthetic annotation and writing workflow. Keep test responses separate from human research. No participants have rated the FAIR paper. See TEST_RESULTS.md for coverage and limitations.

## Semantic evidence in 3.13

- `semantics.py` extracts rule-based sentence features and compares qualifications. Synonym groups affect ranking only. The existing science parser supplies exact numeric facts.
- `evidence.Index` indexes manuscript sentences. `analyze` uses extracted proposals by default or obligations from a supplied reviewed graph. `verify-evidence` recomputes the selected report. Keep all reports private. They can include manuscript text and related claims outside the selected span.
- `annotation.Desk` supplies candidates to authors and comparison flags for specialist review. The desk still verifies every selected quotation. Never insert a suggestion directly into the reviewed graph. `studio.py` adds a read-only neighborhood for the current claims. These features are separate from signed reviews and compiler inputs.
- The FAIR pilot measured retrieval coverage only. Independent relevance judgments and real-author participation remain pending.

## Neural retrieval and literature in 3.14

- `neural.py` verifies both pinned MiniLM files before creating the local ONNX session. The neural extra is optional. Review the README before running either network command.
- `literature.py` separates Europe PMC search from offline analysis. Use explicit key-to-DOI mappings bound to the current source. Preserve the distinction between an unresolved citation, an abstract candidate and a reviewed evidence edge.
- `evidence.Ranker` serves manuscript and abstract retrieval. Default reports retain the 3.13 format. Optional inputs activate 3.14 and bind desk checkpoints to the retrieval configuration. Reproduce with the same runtime and hardware when comparing floating point scores.
- The public FAIR pilot verified retrieval and replay. No author judgments were collected. Inspect relevance and missing citations before tuning thresholds. Include counterexamples where similar language reverses a finding.

## Next phase

Evaluate proposal precision and omissions on a separately annotated, authorized manuscript. Keep author participation optional and document retention and withdrawal before collecting responses.
