# KGEC Agent 3.0
**Knowledge-Graph-Grounded Editing Compiler** | Python 3.11+ | runnable reference implementation

KGEC treats academic editing as source-bound patch compilation. It keeps domain concepts, claim obligations, evidence/qualification relationships and author-voice preferences separate. No detector score is used to select or generate a rewrite. The result is review-gated, not a formal guarantee of semantic equivalence.

## Quick start

```sh
python -m venv .venv
# Linux/macOS
. .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e .
python -m unittest discover -s tests -v
python -m kgec --help
```

PDF compilation uses PyMuPDF, NumPy and Nimbus Roman fonts. On Debian/Ubuntu install `fonts-urw-base35`; elsewhere set `KGEC_FONT_DIR` to a folder containing the NimbusRoman Regular, Bold and Italic OTFs. Source PDF geometry and fonts are checked conservatively; complex layouts may abstain or halt. PDF selection requires a text layer, not scanned images. TXT and Markdown compilation are also supported. Reserve a new output filename for each compilation.

## Offline synthetic example

```sh
mkdir -p runs/demo
python -m kgec ingest examples/source.txt runs/demo/graph.json --annotations examples/annotations.json
python -m kgec profile examples/corpus.json runs/demo/profile.json
python -m kgec plan examples/source.txt runs/demo/graph.json runs/demo/plan.json --replay examples/candidates.json --profile runs/demo/profile.json
python -m kgec compile examples/source.txt runs/demo/graph.json runs/demo/plan.json runs/demo/example_preview.txt --preview --report runs/demo/validation.json
python -m kgec mutations runs/demo/mutations.json
python -m kgec blind runs/demo/graph.json runs/demo/plan.json runs/demo/blind_pairs.json runs/demo/blind_key.json
```

The synthetic preview is not approved output. Private research fixtures and run artifacts must be kept local and out of Git.

## A new document

1. Inventory the source with no edits authorized: `python -m kgec ingest source.pdf runs/graph.json`.
2. Choose editable source block IDs; create an annotation JSON object mapping each to a role, claim obligations and typed evidence links. See `examples/annotations.json`. Cite exact source quotes where possible. Optional assistive extraction with a user-configured model can generate *unreviewed* suggestions:

```sh
# Supply via environment, not chat or source control.
# KGEC_CHAT_URL is your own OpenAI-compatible chat completions URL.
export KGEC_CHAT_URL=https://YOUR-VENDOR.example/v1/chat/completions
export KGEC_MODEL=YOUR_MODEL
export KGEC_MODEL_API_KEY=YOUR_KEY
python -m kgec suggest-annotations source.pdf runs/suggestions.json --span b:01:00 --allow-model-upload
```

Review and correct the suggestions; save only the inner `annotations` object, then explicitly authorize the selected edits with `ingest`. The source hash and quote anchors must match. Protected content and everything not explicitly authorized are KEEP. Model assistance is optional; manual annotation is supported.

```sh
python -m kgec ingest source.pdf runs/graph.json --annotations reviewed_annotations.json
python -m kgec profile corpus.json runs/profile.json
python -m kgec plan source.pdf runs/graph.json runs/plan.json --model --allow-model-upload --semantic-screen --profile runs/profile.json
```

The compatible-chat adapter expects a JSON chat response. It is provider-configurable, defaults to no network, and can use a trusted local endpoint. Only use an external endpoint if you have permission to transmit the source and corpus. Semantic model screening is preliminary, not an independent scientific review. You can use the replay provider with manually authored patches instead. For generic PDFs the compiler preserves source geometry; if an edit does not fit or unchanged content cannot be verified, it halts without emitting output.

## Review, commit, learn

Inspect `plan.json`. Each patch lists source, context and candidate hashes, deterministic guard results, obligation IDs and descriptive voice metrics. Choose specific spans for review. The command records a *self-attested* review, not cryptographic identity authentication; production should use trusted identity and signed approvals.

```sh
python -m kgec review runs/plan.json runs/reviews.json --role author --reviewer Author-ID --span b:01:00 --preference "Prefer explicit conditions beside the result."
python -m kgec review runs/plan.json runs/reviews.json --role technical --reviewer Reviewer-ID --span b:01:00
python -m kgec compile source.pdf runs/graph.json runs/plan.json runs/final.pdf --reviews runs/reviews.json --report runs/report.json
python -m kgec learn runs/plan.json runs/reviews.json runs/author_memory.json
```

Use real author/reviewer identities only; two distinct reviewer labels are required and do not themselves authenticate the people. Review each candidate; every selected patch must be independently approved by both roles. Explicit author preferences can be included with `plan --memory runs/author_memory.json`. Generated prose is never silently added to an author-written training corpus. For a rejected patch, remove it from the plan only through regeneration/replanning with approved inputs; never tamper with patch hashes. A dependency change invalidates the affected patch. A plain unapproved preview requires a filename containing `preview` and explicit `--preview`.

## Pangram measurement and review feedback

Official REST API reference: https://docs.pangram.com/quickstart-rest and https://docs.pangram.com/api-reference/introduction (checked 2027-01-01). The adapter checks the model catalog, submits an asynchronous task, polls the exact task to completion, validates fractions and offsets, and never requests a public dashboard link. No credentials are bundled. Live integration requires an API key, network access, and sufficient credits.

```sh
python -m kgec lock examples/source.txt runs/demo/graph.json runs/demo/plan.json runs/demo/source_locked.json --variant source
python -m kgec lock examples/source.txt runs/demo/graph.json runs/demo/plan.json runs/demo/candidate_locked.json --variant candidate
# Only after authorization to transmit unpublished text:
export PANGRAM_API_KEY=YOUR_KEY
python -m kgec pangram runs/demo/source_locked.json runs/demo/source_detector.json --allow-pangram-upload --model default
python -m kgec pangram runs/demo/candidate_locked.json runs/demo/candidate_detector.json --allow-pangram-upload --model default
python -m kgec compare runs/demo/source_detector.json runs/demo/candidate_detector.json runs/demo/source_locked.json runs/demo/candidate_locked.json runs/demo/comparison.json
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
