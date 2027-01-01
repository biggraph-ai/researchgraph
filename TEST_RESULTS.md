# KGEC 3.1 offline verification

Local environment used CPython 3.12.14, locked application dependencies and Nimbus Roman fonts.

| Check | Observed result |
| --- | --- |
| Baseline before changes | 40 tests passed |
| Phase 1 regression suite | 66 passed, zero failures or skips |
| Fixed synthetic mutations | 13/13 expected decisions, including 11 rejected corruptions and two accepted valid examples |
| Synthetic text replay | One pending patch, preview digest verified, blind pair and separate key, distinct source and candidate locks |
| Synthetic PDF preview | One edited block and zero changed pixels outside the allowed region |
| Schema export | Six versioned JSON Schema documents |

The original 40 test cases remain. Their fixtures now use explicit annotation approval. The suggestion test checks rejection before approval and eligibility after approval. The 26 added tests cover malformed inputs, source binding, policy tampering, dependency cycles, stale multi-hop context, review chains, CLI paths, staging errors, competing writers and rollback.

The benchmark exercises a single synthetic statement with supplied literal constraints. Semantic equivalence, real author voice and complex PDF layouts need separate evaluation. Network adapters use mocked or offline inputs. No real manuscript was approved. GitHub Actions was configured and has not been run remotely.
