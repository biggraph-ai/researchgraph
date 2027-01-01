# KGEC 3.2 offline verification

A fresh locked CPython 3.12.14 environment with Nimbus Roman fonts ran the following checks.

| Check | Observed result |
| --- | --- |
| Phase 1 baseline | 66 tests passed |
| Phase 2 suite | 92 passed, zero failures or skips |
| Original literal benchmark | 13/13 expected decisions |
| Scientific benchmark | 20/20 expected decisions, four valid and sixteen corrupted |
| Existing replay | Preview digest, separate blind key and both measurement locks verified |
| Typed research example | 34 nodes, 45 edges, one pending patch, one rejected unit change |
| Synthetic PDF preview | One edited block, zero outside-region pixel differences |
| Schema export | Six versioned 3.2 JSON Schema documents |

The 26 additional tests exercise exact anchors, unreviewed proposals, graph round trips, shared concepts, altered relationships, conditions, comparison direction, measurement bindings, conflict gating, evidence, structural protection, graph queries, visualization data and stale sources. Run the commands in CODEX_HANDOFF.md to reproduce.

These tests use synthetic examples. They do not establish semantic equivalence, scientific validity or authorship. Network providers were mocked or offline. No live API calls or real manuscript approvals were performed. The updated GitHub Actions workflow has not run remotely.
