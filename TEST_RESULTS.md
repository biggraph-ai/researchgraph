# KGEC 3.6 offline verification

A fresh locked CPython 3.12.14 environment with Nimbus Roman fonts ran the following checks.

| Check | Observed result |
| --- | --- |
| Phase 1 baseline | 66 tests passed |
| Phase 2 suite | 92 passed, zero failures or skips |
| Phase 3 suite | 117 passed, zero failures or skips |
| Phase 4 suite | 137 passed, zero failures or skips |
| Phase 5 suite | 156 passed, zero failures or skips |
| Phase 6 suite | 174 passed, zero failures or skips |
| Original literal benchmark | 13/13 expected decisions |
| Scientific benchmark | 20/20 expected decisions, four valid and sixteen corrupted |
| Existing replay | Preview digest, separate blind key and both measurement locks verified |
| Typed research example | 34 nodes, 45 edges, one pending patch, one rejected unit change |
| Synthetic PDF preview | One edited block, zero outside-region pixel differences |
| Schema export | Four 3.2, one 3.3, three 3.4, four 3.5 and two 3.6 schemas |

All six offline examples passed. The writing replay saved a draft with a changed percentage and citation, blocked its submission, exported that revision and submitted the corrected text. The unapproved Markdown preview matched the expected document exactly. The README commands also passed with synthetic input supplied to the interactive prompt.

The 18 Phase 6 tests cover manuscript and outline workflows, incorrect scientific bindings, feedback, voice scope, tampering, stale contexts, private history, exact author and technical approvals, revision export and CLI output protection. The suite ran locally under CPython 3.12.14.

The synthetic voice replay checked a personalized brief, separate preference memory, held-out evaluation, terminology suggestions and reference changes after forgetting a document. The 19 Phase 5 tests cover author isolation, explicit consent, split leakage, balanced documents, retrieval, feature comparisons, feedback rejection, profile integrity, guarded deletion and minimized provider payloads.

The 20 ingestion tests cover protected LaTeX syntax, CRLF offsets, malformed input, label resolution, disclosure sections, bibliography matching, Markdown tables and citations, Word package preservation, two-column PDF reading order and edits, format-bound approvals and source-linked writing briefs.

The Phase 4 example retained 11 blocks and changed one. The generated source matched the expected bytes. During Phase 4, the synthetic preview was typeset with pdfLaTeX with shell escape disabled and BibTeX. The final one-page PDF contained the expected measurement, proof, table, equation and figure references and bibliography. Final logs had no unresolved references or warnings. The CI script checks the source preview without executing TeX.

The 25 Phase 3 tests cover selection, source and outline dependencies, conflicts, missing evidence, budget limits, version history, selective invalidation, tampering, Markdown escaping and CLI output protection. The paragraph replay produced manuscript and outline briefs. Updating the first outline objective invalidated the dependent second paragraph while preserving the separate manuscript snapshot. Revision 2 retained the first version hash.

The 26 Phase 2 tests exercise exact anchors, unreviewed proposals, graph round trips, shared concepts, altered relationships, conditions, comparison direction, measurement bindings, conflict gating, evidence, structural protection, graph queries, visualization data and stale sources. Run the commands in CODEX_HANDOFF.md to reproduce.

These tests use synthetic examples. They do not establish semantic equivalence, scientific validity or authorship. Network providers were mocked or offline. No live API calls or real manuscript approvals were performed. The updated GitHub Actions workflow has not run remotely.
