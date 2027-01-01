# KGEC 3.14 verification

A fresh locked CPython 3.12.14 environment with Nimbus Roman fonts ran the following checks.

| Check | Observed result |
| --- | --- |
| Phase 1 baseline | 66 tests passed |
| Phase 2 suite | 92 passed, zero failures or skips |
| Phase 3 suite | 117 passed, zero failures or skips |
| Phase 4 suite | 137 passed, zero failures or skips |
| Phase 5 suite | 156 passed, zero failures or skips |
| Phase 6 suite | 174 passed, zero failures or skips |
| Phase 7 suite | 198 passed, zero failures or skips |
| Phase 8 suite | 230 passed, zero failures or skips |
| Phase 9 suite | 254 passed, zero failures or skips |
| Phase 10 suite | 271 passed, zero failures or skips |
| Phase 11 suite | 282 passed, zero failures or skips |
| Phase 12 suite | 298 passed, zero failures or skips |
| Phase 13 suite | 317 passed, zero failures or skips |
| Phase 14 suite | 335 passed, zero failures or skips |
| Original literal benchmark | 13/13 expected decisions |
| Scientific benchmark | 20/20 expected decisions, four valid and sixteen corrupted |
| Existing replay | Preview digest, separate blind key and both measurement locks verified |
| Typed research example | 34 nodes, 45 edges, one pending patch, one rejected unit change |
| Synthetic PDF preview | One edited block, zero outside-region pixel differences |
| Schema export | Three 3.2, one 3.3, three 3.4, four 3.5, two 3.6, two 3.7, two 3.8 and one 3.9 schema |

### Phase 14

The default locked environment ran the suite without ONNX Runtime or model files. The offline example exercised exact BibTeX mapping, an unreviewed abstract candidate, an unmapped key and deterministic replay. Chromium passed both demo and authenticated workflows. The author and specialist both saw the synthetic title and the evidence field stayed empty until manual selection.

In a separate neural environment, a fresh download passed both digest checks. Local MiniLM retrieved both synthetic paraphrases with no shared indexed terms. The lexical baseline retrieved neither. The synthetic grounding example passed with the model enabled.

The public [FAIR paper](https://doi.org/10.1038/sdata.2016.18) used the same Markdown projection as Phase 13. A public DOI query to Europe PMC returned six records for eight mapped DOIs. Of ten citation keys, four had candidate passages, two had metadata alone, two mapped to missing records and two lacked a DOI mapping. All four cited and nine discovery passages matched their cached abstract offsets and hashes. Offline verification reproduced the report.

| Retrieval | Proposed claims with manuscript candidates | Manuscript passages |
| --- | --- | --- |
| Lexical | 27 of 31 | 59 |
| Hybrid | 30 of 31 | 84 |

Seventy hybrid manuscript pairs raised comparison flags. Coverage does not establish relevance, agreement or factual support. Independent judgments and real-author validation remain pending.

### Phase 13

The 19 additional tests cover sentence features, active and passive wording, qualifier differences, unit and direction changes, reversal of semantic roles, ranking, abstention, exact quotation offsets, reviewed links and conflicts, stale reports, output protection and advisory-only desk behavior. All ten offline examples passed. Both synthetic numeric claims retrieved their intended table as the sole candidate. Chromium exercised manual selection of a suggested passage, specialist review, graph export, the writing workspace and final download. The self-attested demo passed separately.

The read-only FAIR run used the Phase 11 source hash and all 31 Phase 12 proposals. At a limit of three passages per claim, 27 claims returned candidates and four had none. The 59 claim–passage pairs included 48 with at least one wording or measurement flag and 12 directed links to another proposed claim. All 90 quotation anchors matched the source and the report replayed exactly. No reviewed evidence was added, no external service received text and no human validation occurred. Counts describe retrieval coverage on a development example. Precision, recall and scientific support remain unmeasured.

### Phase 12

The 16 additional tests cover qualitative categories, quantitative compatibility, duplicate and protected text, ambiguous sentence fragments, exact evidence, review roles and corrections, stale checkpoints, authenticated graph export, self-assessment consent, revision changes and withdrawal. Chromium completed the authenticated annotation-to-release workflow with synthetic accounts and synthetic ratings. The earlier demo also passed.

The read-only rerun used the identical FAIR Markdown projection described under Phase 11. The quantitative-only run again produced zero suggestions. The expanded English cue rules produced 31 candidate sentences across 19 of 28 prose blocks. Each quotation occurred exactly once in its block. The unchanged preview matched the source byte for byte.

| Suggested category | Sentences |
| --- | ---: |
| Interpretation | 17 |
| Recommendation | 7 |
| Definition | 5 |
| Limitation | 2 |

Nine prose blocks had no suggestions, including attribution and license text. Inspection of this paper informed the resource definition rule. These counts describe coverage on the development example. No independent labels establish precision or recall. Human validation remains pending. No author responses, specialist decisions, edits or approvals were recorded for this paper.

### Phase 11

Eleven additional tests cover provisioning, role isolation, session invalidation, login throttling, HTTP authentication, checkpoint integrity, authenticated releases, preview exclusion, separation from demo projects and pilot reports. Chromium completed both the authenticated handoff and self-attested demo. The verification CLI accepted the authenticated synthetic release. After the test changed the reviews file, verification and download both failed.

The separate read-only pilot used Wilkinson et al., [The FAIR Guiding Principles for scientific data management and stewardship](https://doi.org/10.1038/sdata.2016.18), Scientific Data 3, 160018 (2016), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The local Markdown projection of [Europe PMC full text](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC4792175/fullTextXML) retained the abstract, body and references. It flattened inline markup, bracketed superscripts and omitted other front and back matter.

| Pilot measure | Observed result |
| --- | --- |
| Source and unchanged preview SHA-256 | `7025f7e25c963e30bd7ffef39f96533f8bab0f7dc5619245c834f7fd3a483b9d` |
| Inventory | 71 blocks including 10 headings, 28 prose and 33 protected |
| Graph | 534 nodes and 674 edges |
| Suggested claims | 0. The narrow numeric extractor left all 28 prose blocks for manual review. |
| Edits and approvals | 0. No human participants or release. |

The byte check applies to the Markdown projection. The original XML layout and publisher PDF were outside this test.

### Prior phases

The 17 new workspace tests cover persistence, stale tabs, altered checkpoints and source files, protected spans, draft checks, retaining originals, review independence, invalidation, outline previews, upload consent, mocked external results, HTTP access restrictions and verified downloads. The 3.10.0 wheel includes the HTML, CSS and JavaScript assets.

The optional Chromium test launched the synthetic workspace, checked a 375-pixel viewport for horizontal overflow, saved a revision, locked it offline, submitted it and built an assembly. Final compilation remained disabled before review. After simulated author and specialist decisions the downloaded Markdown contained the submitted passage. Reloading restored the revision. The browser test ran locally with Playwright Core 1.66.1. CI checks JavaScript syntax and runs the Python suite.

All nine offline examples passed. The 24 new assembly tests cover ordering, stale submissions, prerequisite changes, exact approvals, audit history, output protection and format checks. Synthetic reconstruction preserved TeX bytes outside the edit including CRLF endings, retained a DOCX table and produced zero PDF pixel differences outside the edit region.

The assembly example also generated a two-paragraph outline in four formats. A separate local pdfLaTeX check with shell escape disabled produced readable pages for both TeX outputs. BibTeX resolved the manuscript reference. Visual inspection confirmed the table, equation, proof, figure and bibliography remained visible.

The external evaluation example used two invented responses, retained a verified window spanning two blocks, omitted a mismatched window from both mappings and compared only the matched pair. The stdio handshake listed only offline preflight. A separate check used the installed MCP executable on a single locked writing revision and confirmed that preflight returned the expected hash without returning prose or creating a task.

The 32 new external evaluation tests cover consent and lock identity, exact scope, capability checks, credit thresholds, timeouts, ambiguous submissions, polling recovery, malformed responses, whitespace normalization and offset mapping, comparison provenance and MCP isolation. The writing CLI test also checks that a draft lock contains just the latest paragraph and its session binding. Live inference, account entitlements and provider billing remain unverified.

The technical review example blocked a synthetic final compile while the denominator was uncertain. It created neither a document nor a publication report on failure. The same specialist then cited the table and resolved the question. The successful compile recorded the review history digest. Both decisions remained visible in the Markdown brief.

The 24 Phase 7 tests exercise semantic cues, anchored evidence and candidate passages, reviewer independence, source-only review, incomplete claim and patch coverage, stale evidence and sources, rejection, uncertainty, reopened decisions, modified histories, preview status, Markdown safety and private file inputs. Existing compilation fixtures now supply claim-level technical decisions. The tests establish enforcement of the review protocol. Human judgment remains necessary for scientific validity.

The writing replay saved a draft with a changed percentage and citation, blocked its submission, exported that revision and submitted the corrected text. The unapproved Markdown preview matched the expected document exactly. During Phase 6 the README commands also passed with synthetic input supplied to the interactive prompt.

The 18 Phase 6 tests cover manuscript and outline workflows, incorrect scientific bindings, feedback, voice scope, tampering, stale contexts, private history, exact author and technical approvals, revision export and CLI output protection. The suite ran locally under CPython 3.12.14.

The synthetic voice replay checked a personalized brief, separate preference memory, held-out evaluation, terminology suggestions and reference changes after forgetting a document. The 19 Phase 5 tests cover author isolation, explicit consent, split leakage, balanced documents, retrieval, feature comparisons, feedback rejection, profile integrity, guarded deletion and minimized provider payloads.

The 20 ingestion tests cover protected LaTeX syntax, CRLF offsets, malformed input, label resolution, disclosure sections, bibliography matching, Markdown tables and citations, Word package preservation, two-column PDF reading order and edits, format-bound approvals and source-linked writing briefs.

The Phase 4 example retained 11 blocks and changed one. The generated source matched the expected bytes. During Phase 4, the synthetic preview was typeset with pdfLaTeX with shell escape disabled and BibTeX. The final one-page PDF contained the expected measurement, proof, table, equation and figure references and bibliography. Final logs had no unresolved references or warnings. The CI script checks the source preview without executing TeX.

The 25 Phase 3 tests cover selection, source and outline dependencies, conflicts, missing evidence, budget limits, version history, selective invalidation, tampering, Markdown escaping and CLI output protection. The paragraph replay produced manuscript and outline briefs. Updating the first outline objective invalidated the dependent second paragraph while preserving the separate manuscript snapshot. Revision 2 retained the first version hash.

The 26 Phase 2 tests exercise exact anchors, unreviewed proposals, graph round trips, shared concepts, altered relationships, conditions, comparison direction, measurement bindings, conflict gating, evidence, structural protection, graph queries, visualization data and stale sources. Run the commands in CODEX_HANDOFF.md to reproduce.

Automated tests use synthetic examples. They do not establish semantic equivalence, scientific validity or authorship. Network providers were mocked or offline. No live API calls or real manuscript approvals were performed. The updated GitHub Actions workflow has not run remotely.
