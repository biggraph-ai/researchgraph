# KGEC Agent 3.1
**Knowledge-Graph-Grounded Editing Compiler** | Python 3.11+ | runnable reference implementation

KGEC treats academic editing as source-bound patch compilation. It keeps domain concepts, claim obligations, evidence/qualification relationships and author-voice preferences separate. No detector score is used to select or generate a rewrite. The result is review-gated, not a formal guarantee of semantic equivalence.

## Quick start

```sh
uv sync --locked
# Linux/macOS
. .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
python -m kgec --help
```

PDF compilation uses PyMuPDF, NumPy and Nimbus Roman fonts. On Debian/Ubuntu install `fonts-urw-base35`; elsewhere set `KGEC_FONT_DIR` to a folder containing the NimbusRoman Regular, Bold and Italic OTFs. Source PDF geometry and fonts are checked conservatively; complex layouts may abstain or halt. PDF selection requires a text layer, not scanned images. TXT and Markdown compilation are also supported. Reserve a new output filename for each compilation.

## Offline synthetic example

```sh
bash examples/replay.sh
```

[The replay script](examples/replay.sh) creates a fresh directory for each run, prints its path, and exercises annotation review, ingestion, profiling, planning, compilation, mutations, blind pairs and both measurement locks. It uses synthetic fixtures and does not transmit data.

The synthetic preview is not approved output. Private research fixtures and run artifacts must be kept local and out of Git.

## Migrating to 3.1

- Rebuild 3.0 graphs, plans and reviews from the original source. Bare annotation mappings and unreviewed suggestions are accepted only by `review-annotations`. Ingestion without annotations leaves every block protected.
- Give every output a fresh path. To extend review or preference history, supply `--previous OLD_FILE` to `review` or `learn` and write a new revision. Preserve the complete history including rejections.
- Export the six versioned JSON Schemas with `python -m kgec.schemas runs/schemas`. Runtime checks additionally validate source bytes, offsets, relationships, approval hashes and patch dependencies.
- Set `KGEC_MAX_SPANS` (default 1000, minimum 0), `KGEC_MAX_CHARS` (1–140000, default 140000) or `KGEC_FONT_DIR` in the environment. The plan flag `--max-spans` overrides the span default. Upload consent always requires a command flag.

The graph follows evidence, claim, concept and revision links in both directions until no new nodes remain. Document membership and reading order do not expand the selection. Oversized contexts produce an author question. An unrelated disconnected node does not invalidate a patch.

All CLI writes stage files beside their destinations and use exclusive hard links. Use a filesystem with hard-link support. Compilation publishes the report first and the document last. Handled publication errors roll back files from that operation. A process kill or power loss between links can leave a report without its document. Separate paths do not provide simultaneous visibility or crash recovery. Review labels are self-attested and hashes detect changes without authenticating the signer.

## A new document

1. Inventory the source with no edits authorized: `python -m kgec ingest source.pdf runs/inventory.json`.
2. Choose editable source block IDs; create an annotation JSON object mapping each to a role, claim obligations and typed evidence links. See `examples/annotations.json`. Cite exact source quotes where possible. Optional assistive extraction with a user-configured model can generate *unreviewed* suggestions:

```sh
# Supply via environment, not chat or source control.
# KGEC_CHAT_URL is your own OpenAI-compatible chat completions URL.
export KGEC_CHAT_URL=https://YOUR-VENDOR.example/v1/chat/completions
export KGEC_MODEL=YOUR_MODEL
export KGEC_MODEL_API_KEY=YOUR_KEY
python -m kgec suggest-annotations source.pdf runs/suggestions.json --span b:01:00 --allow-model-upload
```

Inspect the complete suggestion file. Correct the annotations, remove any spans you do not authorize and preserve the source hash and outer fields. Save as `runs/checked.json`. For manual review, use a plain mapping like `examples/annotations.json` as the input to the same command. Running `review-annotations` records your approval of every remaining entry. It checks source anchors, binds the result to the source bytes and records a reviewer label and timestamp. Re-review after any change. This step authorizes planning only. Compilation requires separate patch approvals.

```sh
python -m kgec review-annotations source.pdf runs/checked.json runs/approved.json --reviewer Author-ID
python -m kgec ingest source.pdf runs/graph.json --annotations runs/approved.json
python -m kgec profile corpus.json runs/profile.json
python -m kgec plan source.pdf runs/graph.json runs/plan.json --model --allow-model-upload --semantic-screen --profile runs/profile.json
```

The compatible-chat adapter expects a JSON chat response. It is provider-configurable, defaults to no network, and can use a trusted local endpoint. Only use an external endpoint if you have permission to transmit the source and corpus. Semantic model screening is preliminary, not an independent scientific review. You can use the replay provider with manually authored patches instead. For generic PDFs the compiler preserves source geometry; if an edit does not fit or unchanged content cannot be verified, it halts without emitting output.

## Review, commit, learn

Inspect `plan.json`. Each patch lists source, context and candidate hashes, deterministic guard results, obligation IDs and descriptive voice metrics. Choose specific spans for review. The command records a *self-attested* review, not cryptographic identity authentication; production should use trusted identity and signed approvals.

```sh
python -m kgec review runs/plan.json runs/author-review.json --role author --reviewer Author-ID --span b:01:00 --preference "Prefer explicit conditions beside the result."
python -m kgec review runs/plan.json runs/reviews.json --previous runs/author-review.json --role technical --reviewer Reviewer-ID --span b:01:00
python -m kgec compile source.pdf runs/graph.json runs/plan.json runs/final.pdf --reviews runs/reviews.json --report runs/report.json
python -m kgec learn runs/plan.json runs/reviews.json runs/author_memory.json
```

Use real author/reviewer identities only; two distinct reviewer labels are required and do not themselves authenticate the people. Review each candidate; every selected patch must be independently approved by both roles. Explicit author preferences can be included with `plan --memory runs/author_memory.json`. Generated prose is never silently added to an author-written training corpus. For a rejected patch, remove it from the plan only through regeneration/replanning with approved inputs; never tamper with patch hashes. A dependency change invalidates the affected patch. A plain unapproved preview requires a filename containing `preview` and explicit `--preview`.

## Pangram measurement and review feedback

Official REST API reference: https://docs.pangram.com/quickstart-rest and https://docs.pangram.com/api-reference/introduction (checked 2027-01-01). The adapter checks the model catalog, submits an asynchronous task, polls the exact task to completion, validates fractions and offsets, and never requests a public dashboard link. No credentials are bundled. Live integration requires an API key, network access, and sufficient credits.

```sh
# Use the directory printed by examples/replay.sh, which already created both locks.
run=runs/demo-3.1.REPLACE_ME
# Only after authorization to transmit unpublished text:
export PANGRAM_API_KEY=YOUR_KEY
python -m kgec pangram $run/source_locked.json $run/source_detector.json --allow-pangram-upload --model default
python -m kgec pangram $run/candidate_locked.json $run/candidate_detector.json --allow-pangram-upload --model default
python -m kgec compare $run/source_detector.json $run/candidate_detector.json $run/source_locked.json $run/candidate_locked.json $run/comparison.json
```

Each locked text has a hash and span offsets. Detector windows whose returned offsets cannot be verified against the submitted text are not mapped. Matched-version comparison reports classifier fractions and counts; differing texts and lengths may affect comparability. Neither a classifier classification nor a score difference establishes human authorship or fidelity. Reviewers may inspect the resulting queue against the actual author’s preferences and source evidence, then explicitly authorize edits through a fresh graph/plan cycle. The adapter never supplies detector labels or scores to the composer, rewriters, voice profiles or acceptance gates. API tasks are not blindly retried, and existing reports cannot be overwritten.

## Measured author voice and fidelity

* Corpus JSON is an array of examples with document ID, whole-document train/heldout split, rhetorical role, consent, provenance, and text. Use independently verified author-written material for real validation, not AI classifications. Exact training/heldout overlap and document overlap are rejected. Three distinct verified training documents per role is a minimal descriptive threshold, not a validated author-identification method.
* Feature distances (sentence and word lengths, selected function words, punctuation) are descriptive, not a target or proof. Human blinded assessments remain decisive. Generate randomized pairs and store the key separately. Record 1–5 voice and fidelity ratings from real reviewers using `ratings`; missing ratings stay null.
* The mutation harness tests fixed known changes to numbers, signs, units, qualifiers, citations, comparative direction and scope. It does not claim arbitrary factual drift can be detected. Literal obligations must be supplied for semantic conditions; exact numbers and citation strings alone cannot establish semantic equivalence.
* Approval checks bind the patch to source bytes, source span, graph context and candidate. The renderer compares original/edited text, page count, vector drawing count and pixels outside permitted edit regions. These validate preservation within the implemented scope, not scientific validity or proof replay.

## Architecture

```
ingest -> versioned graph -> required evidence retrieval -> bounded proposals
       -> deterministic checks -> optional model screen -> pending review
       -> author + technical approvals -> transactional compile + audit
locked source/candidate -> Pangram measurement -> separate review queue
explicit approved author preferences -> role-conditioned memory -> later plan
```

See `AGENTS.md`, `CODEX_HANDOFF.md`, and `TEST_RESULTS.md` for implementation boundaries and next engineering tasks. Private manuscript fixtures and their source-bound graphs are intentionally not included.
