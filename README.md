# KGEC Agent 3.14
**Knowledge-Graph-Grounded Editing Compiler** | Python 3.11+ | runnable reference implementation

KGEC treats academic editing as source-bound patch compilation. It keeps domain concepts, claim obligations, evidence/qualification relationships and author-voice preferences separate. No detector score is used to select or generate a rewrite. The result is review-gated, not a formal guarantee of semantic equivalence.

See [Pangram integration and external evaluation](#pangram-integration-and-external-evaluation-in-38) for the offline walkthrough, paragraph locks, authorized REST requests and local MCP bridge.

## Quick start

```sh
uv sync --locked
# Linux/macOS
. .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
python -m kgec --help
```

PDF compilation uses PyMuPDF, NumPy and Nimbus Roman fonts. On Debian/Ubuntu install `fonts-urw-base35`; elsewhere set `KGEC_FONT_DIR` to a folder containing the NimbusRoman Regular, Bold and Italic OTFs. Review PDF layout and fonts before approval. Reserve a new output filename for each compilation.

## Local neural retrieval and citation grounding in 3.14

Run `bash examples/grounding.sh` offline. The example builds a reference map from synthetic BibTeX, finds an abstract passage for key 7, leaves key 8 unmapped and verifies the result.

### Optional local model

```sh
uv sync --locked --extra neural
. .venv/bin/activate
python -m kgec model-fetch runs/minilm --allow-download
bash examples/grounding.sh --model runs/minilm
```

The downloader retrieves a pinned quantized [MiniLM model](https://huggingface.co/Xenova/all-MiniLM-L6-v2/tree/751bff37182d3f1213fa05d7196b954e230abad9) and tokenizer from Hugging Face. Every load checks both SHA-256 digests. Embeddings run on CPU locally. Without `--model`, retrieval uses the existing lexical index. With the model, candidates qualify through lexical overlap or cosine similarity of at least 0.50. Ranking combines 60% cosine with 40% bounded BM25 for lexical matches. These are experimental ranking weights. Scores do not measure factual support.

### Build and use a literature snapshot

The only search input sent to Europe PMC is the query you type. Use public identifiers or approved terms. The command saves the query with the records. Keep snapshots and reports private. Choose unused output paths.

```sh
python -m kgec literature 'DOI:"10.1371/journal.pbio.1002295"' runs/library.json --allow-network --limit 5
python -m kgec reference-map paper.md references.bib runs/refs.json
for action in evidence verify-evidence; do
  python -m kgec "$action" paper.md runs/report.json --model runs/minilm \
    --library runs/library.json --references runs/refs.json
done
python -m kgec annotate paper.md runs/desk314 --accounts runs/accounts.json \
  --model runs/minilm --library runs/library.json --references runs/refs.json
```

Search reads one page of up to 100 results and retains records with DOIs. For an offline library, use the [example JSON](examples/grounding.json) with bare DOIs, titles and optional plain-text abstracts. The library accepts up to 200 distinct DOIs, 30,000 characters per abstract and one million total record characters. Abstract offsets are zero-based and end-exclusive in the saved text.

The map uses exact BibTeX keys and DOI fields. For numbered references, supply an independently checked JSON object such as `{"source_sha256":"<SHA-256 of the manuscript bytes>","keys":{"7":"10.1234/example"}}`. Numbering is never inferred from BibTeX order. Ranges remain literal. Only citations in analyzed claim quotes are considered. Protected blocks can remain outside claim extraction.

- **Cited works** show one candidate per resolved key. Missing mappings, absent records, metadata-only records and abstracts without a qualifying passage have separate statuses.
- **Discovery only** shows the best passage per other matching DOI, up to the candidate limit. Omit the map for discovery alone.
- **Review** remains manual. Read the original work and check context, qualifications and measurements. External matches cannot become reviewed manuscript evidence or insert citations. Restart a desk with the same model, library and map. Changes require a fresh desk. Verification recomputes the report offline with the same inputs and runtime. A matching digest checks consistency and cannot authenticate a publisher.

## Claim analysis and evidence retrieval in 3.13

Run `bash examples/evidence.sh` for the offline retrieval example. To inspect a manuscript before annotation, choose new output paths and run the following.

```sh
python -m kgec evidence source.md runs/evidence.json --limit 3
python -m kgec verify-evidence source.md runs/evidence.json
```

For a reviewed graph, pass the same graph JSON to both commands. The optional span filter focuses on one source block. Omit it to analyze the full reviewed graph.

```sh
python -m kgec evidence source.md runs/linked.json --graph runs/graph.json --span b:01:01
python -m kgec verify-evidence source.md runs/linked.json --graph runs/graph.json
```

The report contains private quotations. Verification recomputes the report against the source and graph. It checks reproducibility, not the truth of a claim or the reviewer's identity. For authenticated annotation provenance use the verified bundle workflow below.

- **Claim analysis** identifies English relation cues, possible subjects and objects, negation, modality, conditions, scope, quantities and citation keys. Unknown roles remain empty. Complex sentences, multiple clauses and abbreviations need manual inspection.
- **Related passages** ranks sentences from other manuscript blocks. Set a limit of 1–10 per claim. The default is three. The local search uses BM25 with a small vocabulary of related terms and bonuses for shared citation keys and exact measurements. It can return no results. Scores describe retrieval relevance. They are neither probabilities nor approval criteria.
- **Review flags** draw attention to differences such as changed units, reversed roles and shifts between causality and association. Inspect the original passages before drawing conclusions. A flagged passage may be useful counterevidence. An unflagged passage may be irrelevant.
- **Claim connections** shows shared evidence, numeric citations, typed concepts and graph-recorded contradictions. In the report, `RELATED_PASSAGE` means a retrieved sentence coincides with another claim. These links stay separate from reviewed graph edges. Claims without a unique source quote appear in `unanchored`.

In the annotation desk, select a claim and expand **Claim analysis**. Choose **Inspect** to read the surrounding source block. **Use passage** copies the exact quote into an editable evidence field. A specialist still reviews the selection. The writing workspace shows **Claim connections** in the research panel. Retrieval runs locally and does not use Pangram, author ratings or external search.

## Claim annotation and author validation in 3.12

Run the [account setup](#authenticated-local-review-in-311) once. Use the same account file for annotation and writing. These commands use local files and the loopback browser interface. Replace the example source with an authorized manuscript.

```sh
python -m kgec pilot source.md runs/pilot.json
python -m kgec extract source.md runs/suggestions.json
python -m kgec annotate source.md runs/annotations --accounts runs/accounts.json
```

The pilot and suggestion export are optional. The annotation desk derives its own candidates from the source. English cue rules propose definitions, limitations, hypotheses, methods, recommendations and interpretations. Numeric statements retain their typed facts. Use `extract --quantitative-only` for the earlier measurement-only behavior. No candidate authorizes editing.

1. **Author** — Sign in, read the whole paragraph and select each required sentence. Correct the category or select a manual sentence the rules missed. Inspect related passages or choose another source block and paste a unique verbatim evidence quote for each claim. Add further evidence as needed. Send the paragraph for review or keep the original.
2. **Specialist** — Sign in separately and compare each quotation, measurement and evidence passage against the full text. Enter a reason and accept the paragraph or return it for correction. A revised submission needs a new decision.
3. **Author** — Resolve all returned and pending submissions. Choose **Export reviewed graph**. At least one accepted paragraph is required. Unselected and skipped paragraphs stay unchanged. Stop the annotation server with Ctrl+C. Keep the graph, summary, decisions and authenticated receipt together.

Use the exported directory name shown in the browser. Passing the directory makes KGEC verify its receipt, all artifact hashes and the source before opening a writing project.

```sh
python -m kgec workspace source.md runs/annotations/graph-REPLACE_ME runs/writing --author Ada --accounts runs/accounts.json
```

The graph grants drafting eligibility. Each submitted edit still needs its own author and specialist approvals. The annotation desk accepts complete, unique source sentences. Keep ambiguous text unchanged. Language cues can mislabel descriptions, miss claims or split complex abbreviations. A citation or matching substring alone cannot establish support. The annotation project resumes with the same source, path, account file and suggestion set. Use a fresh project after changing those inputs.

### Optional author self-assessment

After saving a revision, the signed-in author can open **Optional author validation**, rate voice and fidelity from 1 to 5 and consent to local reporting. Each response covers one revision. A new revision or withdrawal excludes the prior response from future reports. Earlier checkpoints and previously exported summaries remain on disk. Protect them with the same access controls as the manuscript.

```sh
python -m kgec validation-report runs/accounts.json runs/writing runs/validation.json
```

The report contains a checkpoint number, a count of current rated paragraphs and two means. It omits text and account names. Zero responses produce `PENDING` and null means. These self-assessments have no effect on editing, technical review, release or external measurement. They do not establish authorship or factual correctness.

## Authenticated local review in 3.11

Use a trusted local workstation and a fresh project for real reviews. Create two accounts once. Each person should enter their own distinct passphrase of at least 15 characters at the hidden terminal prompts. Keep the account file outside the project, out of Git and inaccessible to the browser users. It contains salted scrypt verifiers and the secret that authenticates checkpoints and release receipts. Back it up securely.

```sh
python -m kgec accounts-init runs/accounts.json --author Ada --specialist Rae
bash examples/workspace.sh --accounts runs/accounts.json
```

The example prepares a synthetic graph for Ada. For a real manuscript, prepare a reviewed graph and use the project command below. Open the private link on the same machine. Sign in as the author, write, submit, assemble and approve each submitted paragraph. Sign out, then have the specialist sign in to review the claims. Return to the author account to compile. Only the author can draft, measure, compile or download. The specialist sees the source, research context, assembled candidates and decision history. Earlier drafts and voice feedback stay private.

A session ends after 30 minutes, on sign-out, server restart or another login to the same account. Save often. Five failed attempts in a rolling minute temporarily block logins for this server. Browser reload requires a fresh login. Allow about 128 MiB of working memory for each password check.

### Verify a release

Keep the complete output directory together. Substitute the actual directory printed in the Assembly tab.

```sh
python -m kgec verify-release runs/accounts.json runs/my-project/manuscript-REPLACE_ME
```

Verification checks the HMAC-SHA256 receipt and the exact bytes of the manuscript, plan, reviews and report. Check for successful verification before accepting a release. A preview, a demo and standalone CLI reviews cannot provide this receipt. CLI compilation retains its existing self-attested review workflow. Reviewers must repeat decisions in a new authenticated project to obtain an authenticated release.

The service trusts the operator and host. Anyone with the account file can generate receipts. These records use a shared local key. Verification requires the same trusted account file. File authentication cannot detect restoration of a complete older project. Keep protected backups, use disk encryption and restrict filesystem access. Use the original project path on restart. Existing 3.10 projects can reopen with `--demo-only` for self-attested work.

### Run a read-only manuscript pilot

```sh
python -m kgec pilot source.md runs/pilot.json
```

The pilot verifies source binding, inventories blocks, counts unreviewed extraction proposals and runs a temporary unchanged preview. The report contains hashes, counts and paragraph IDs without manuscript prose. Review every proposed claim and inspect uncovered prose manually. Zero suggestions means manual annotation is needed. A successful round trip says nothing about scientific validity. The pilot records no review decisions and makes no network requests.

## Integrated author workspace in 3.10

Start a fresh self-attested demo from the repository root after the quick start.

```sh
bash examples/workspace.sh
```

Open the private URL printed by KGEC on the same machine. The synthetic project uses the author ID `Ada` and includes two reviewed source paragraphs with linked table evidence. It starts with no drafts or approvals. The script prints a new run directory each time. To try an outline instead, run `bash examples/workspace.sh --outline examples/outline.json --format docx`.

### Work through a manuscript

1. **Write** a single paragraph. Check the source, claim and evidence in the research panel. Choose **Save revision** to retain the text and see feedback. The browser warns about unsaved changes. Choose **Submit** when ready for review. **Keep original** sets aside an existing manuscript draft without deleting its revisions.
2. **Assembly** builds the plan from submitted revisions. Untouched source passages remain in place. Every outline paragraph needs a submission. Choose **Create preview** to inspect the result before approval.
3. **Review** each submitted paragraph. The author checks the candidate and approves under their account. Demo mode prompts for reviewer IDs. A different specialist checks each claim, verifies evidence and findings, supplies a unique exact quote for approval and records a reason. The specialist can also mark a claim uncertain or reject the patch. Rejection requires a new revision.
4. Return to **Assembly** to inspect the audit and **Compile final**. Each new output folder contains the document, plan, reviews and report. Downloads verify the document hash. Revising a paragraph clears the active assembly. Submit and rebuild to see which approvals still apply.
5. **Pangram** is optional. Locking a saved revision runs local preflight. For an authorized live evaluation, configure `PANGRAM_API_KEY` in the server environment, start with `--allow-pangram`, inspect the text and paste the displayed lock hash before sending. The default model may incur charges. Resume a saved task with its original lock. Results stay separate from approval and assembly. The CLI and MCP workflows below remain available.

### Start or resume a private project

Prepare the source and reviewed graph using the ingestion and research steps below. Point the command at a new directory for the first launch. Repeat the same command to reopen the latest checkpoint.

```sh
python -m kgec workspace source.md runs/graph.json runs/my-project --author Ada --accounts runs/accounts.json
```

Add `--profile runs/profile.json` for an authorized author profile or `--outline runs/outline.json --format tex` for a new document. Changing author, graph, outline, format or profile requires a separate project. Use one server per project. If another tab saves first, copy your unsaved text before reloading. Stop with Ctrl+C.

The server accepts connections on IPv4 loopback only. Keep the full URL private. The URL token controls access to the service. Authenticated mode also requires an account. Use a trusted workstation. Saved checkpoints include earlier prose and are unencrypted. Protect the whole project directory and exclude it from version control. Graph annotation has its own browser session. Profile creation and external TeX typesetting remain separate steps.

### Browser smoke test

The Python suite covers the project and HTTP boundary. For the optional browser test, activate the virtual environment and install Chromium and Playwright Core in your test environment. On Linux with Node.js and npm, the following runs the synthetic workflow in a new project.

```sh
npm install --prefix runs/browser-tools --no-audit --no-fund playwright-core@1.66.1
NODE_PATH="$PWD/runs/browser-tools/node_modules" CHROMIUM_PATH=/usr/bin/chromium node tests/workspace.cjs
```

## Manuscript assembly and reconstruction in 3.9

Run `bash examples/assembly.sh` for an offline walkthrough with synthetic submissions and simulated approvals. It prints a fresh run directory. To repeat the manuscript steps, set `run` to that directory and choose unused filenames.

```sh
src=examples/paragraphs.md
python -m kgec assembly build "$src" "$run/graph.json" "$run/my-plan.json" \
  --item "$run/2-snapshot.json" "$run/2-session.json" "$run/2-plan.json" \
  --item "$run/1-snapshot.json" "$run/1-session.json" "$run/1-plan.json"
python -m kgec assembly inspect "$src" "$run/graph.json" "$run/my-plan.json" \
  --reviews "$run/1-reviews.json" --reviews "$run/2-reviews.json" --report "$run/my-audit.json"
python -m kgec compile "$src" "$run/graph.json" "$run/my-plan.json" "$run/my-final.md" \
  --reviews "$run/1-reviews.json" --reviews "$run/2-reviews.json" --report "$run/my-report.json"
```

**Existing manuscript.** Supply each ParaSubgraph snapshot, saved writing session and matching latest submission together. KGEC restores source order, edits only selected spans and keeps the original format (Markdown, text, LaTeX, DOCX or PDF). Unchanged patches retain their approval hashes. Pass each independent review history once. If a file already includes earlier decisions, use only the cumulative file.

**New document.** Build with `--outline examples/outline.json --format docx` and one outline snapshot, session and submitted outline draft per paragraph. Use the same outline that generated the snapshots. Prerequisites must appear first in the outline. Inspect without reviews to find the new review targets (`b:00:01`, `b:00:02`, …). Follow the author and technical review steps below with the assembly as the plan. Changes to a prerequisite invalidate dependent approvals. Choose Markdown (default), TXT, DOCX or TeX before review. Output includes section headings and submitted prose. It does not import figures, tables or bibliography files from the evidence source. Typeset TeX separately and check the layout.

**Before release.** Check the audit for `READY_TO_COMPILE`, paragraph revisions, claims, reviewers and retained spans. Final compilation checks both approvals again and embeds the audit in its report. Keep sessions, plans and reports private. For optional external evaluation of outline prose, use `write lock` on the individual session.

## Independent technical review in 3.7

Run `bash examples/technical.sh` to replay a synthetic review. In the printed directory, compare `open.md` and `resolved.md`. The specialist asks which method supplied the baseline. Compilation stops. The reviewer then verifies the table, records why the 10% decrease is correct and approves the claim. Only synthetic fixtures simulate these decisions.

**Migration.** Final compilation requires a 3.7 technical decision for every obligation on every patch. A blanket technical approval from an earlier version cannot satisfy this gate. Keep the original history for audit. Use the author-only review file for the exact current patches and obtain new technical decisions. A rejection still blocks that patch. Preserve the complete current review list with `--previous` on each subsequent decision, including author review if it happens later.

### Inspect the evidence

After creating a plan and recording the author review, run the following commands with your own filenames. For a specialist reviewing first, omit `--previous` on the initial inspection and first decision.

```sh
python -m kgec technical brief source.pdf runs/graph.json runs/plan.json runs/technical.md --previous runs/author-review.json
python -m kgec technical inspect source.pdf runs/graph.json runs/plan.json runs/technical.json --previous runs/author-review.json
```

Read the source, candidate, obligations, evidence anchors, citations and connected passages. The Markdown brief is for human review. The JSON report includes exact IDs, typed facts and linked decision history. Keep both private. These commands run locally without a model, classifier or author profile upload.

English lexical checks flag possible shifts in negation, modality, causality, scope, conditions, significance, comparison direction and sentence count. They also flag changed comparison signs, numbers written in words, opposites such as effective and ineffective, replaced or added content words, and shared words that appear in a new order. Most wording edits therefore raise at least one question to acknowledge. Moving a condition clause within its sentence does not. The questions apply to the whole patch and appear for each affected review. They cannot tell a harmless synonym from a change of meaning and can still miss unsupported paraphrases. Reviews recorded before these checks were added must be repeated for affected patches. The workspace reopens such a project with those claims pending. Rejections stay in force. Check every assertion yourself. Neither a clean report nor an optional model screen authorizes publication.

### Record a finding or resolve it

Use the span and claim IDs in the report. Choose a reviewer independent of the authors. The first technical decision assigns that reviewer to the patch. Record a reason for every decision. Use UTF-8 files to keep private text out of shell history. Inline `--reason` and `--quote` are also available.

```sh
python -m kgec technical decide source.pdf runs/graph.json runs/plan.json runs/open.json \
  --previous runs/author-review.json --reviewer Reviewer-ID --span b:01:00 \
  --claim claim:b:01:00:0 --decision uncertain --reason-file question.txt
```

After resolving the question, select a unique exact candidate passage and explain the evidence in your own words. The example assumes one linked evidence ID and no automatic flags. Substitute the IDs and findings from your report.

```sh
python -m kgec technical decide source.pdf runs/graph.json runs/plan.json runs/reviews.json \
  --previous runs/open.json --reviewer Reviewer-ID --span b:01:00 \
  --claim claim:b:01:00:0 --decision approve --quote-file passage.txt \
  --evidence evidence:b:01:03:9:72 --reason-file resolution.txt
```

- Repeat `--evidence` for every linked evidence ID and `--acknowledge` for each finding code. Explain why each issue is resolved. For a claim without direct evidence, `--acknowledge source_only` explicitly limits review to fidelity to the source. Use uncertainty if supporting evidence is required. This option cannot override missing evidence in a ParaSubgraph.
- A reviewer may approve directly after inspection or reopen a decision with `uncertain`. Only the latest decision for each claim counts. A rejection is terminal for that patch. Correct the inputs or wording and obtain fresh review for a changed patch.
- Supply the latest review list to `technical brief` to inspect the updated status. Technical approval and author approval are separate. Compilation rechecks the source and dependencies, rebuilds the findings and verifies the history before rendering. A preview remains unapproved.
- The review list holds private quotes and notes. Standalone CLI reviewer IDs are self-attested. Hashes detect inconsistent records but cannot authenticate people, prevent deliberate history omission or identify the latest file across forks.

## Author-led writing in 3.6

Run `bash examples/writing.sh` for a local walkthrough. Open `brief.md`, `feedback.md`, `revised.md` and `preview.md` in the printed directory. A synthetic first draft changes 10% to 11% and citation [7] to [8]. KGEC saves it, explains both discrepancies and blocks submission. The second draft restores the measurements and moves the condition to the beginning. Only the corrected text enters the pending plan.

### Try the interactive prompt

Set `run` to the directory printed by that walkthrough. The following Bash commands start a separate session on the same fixture. For your own writing, substitute a reviewed source, graph, ParaSubgraph snapshot and author ID. Omit the profile flag for a session without voice guidance.

```bash
context=(examples/paragraphs.md "$run/graph.json" "$run/snapshot.json"
         --author synthetic-author --profile "$run/profile.json")
python -m kgec write start "${context[@]}" --brief "$run/my-brief.md" --output "$run/my-start.json"
python -m kgec write draft "${context[@]}" "$run/my-start.json" --output "$run/my-v1.json"
python -m kgec write feedback "${context[@]}" "$run/my-v1.json" --output "$run/my-feedback.md"
```

The prompt displays the objective, neighbors, claims, evidence, citations, optional examples and latest draft. Type one paragraph on one line and press Enter. The author supplies every word. To continue in an editor, export a draft and write your revision in a separate UTF-8 file.

```bash
python -m kgec write export "${context[@]}" "$run/my-v1.json" --revision 1 --output "$run/first-draft.txt"
# Save your edited paragraph in "$run/revision.txt" before continuing.
python -m kgec write draft "${context[@]}" "$run/my-v1.json" --text "$run/revision.txt" --output "$run/my-v2.json"
python -m kgec write feedback "${context[@]}" "$run/my-v2.json" --output "$run/my-revised.md"
python -m kgec write submit "${context[@]}" "$run/my-v2.json" --output "$run/my-plan.json"
```

- **Drafts.** Each output session contains the full history with timestamps and linked hashes. One optional final file newline is removed. Leading or trailing spaces, multiple lines, empty drafts and consecutive duplicates are rejected. Use fresh output names. Export defaults to the latest revision and can recover unfinished work. Use the latest session as input when restoring earlier text as a new revision.
- **Context.** Repeat any `--profile`, `--memory`, `--exclude-document` and `--outline` options consistently. Every operation rechecks the current source, snapshot, dependencies, author and effective profile. After a context change, inspect the new brief and start a fresh session. Existing session files retain your prose. Hashes detect inconsistencies but provide no authentication or global record of the latest file.
- **Feedback.** The Markdown report compares revisions, flags failed checks against the original evidence and includes the brief. Style observations and terminology are optional. Submission reruns checks even if feedback was skipped. Human reviewers must assess claim coverage, meaning and unsupported additions.
- **Manuscript submission.** A changed, checked paragraph becomes a single pending patch with its revision, author and session hashes. Follow the review and compilation steps below with the session author ID and a separate technical reviewer. Saving, exporting and submitting grant no approvals. Previous drafts stay out of the plan.
- **Outline submission.** Use a snapshot built from a reviewed outline and pass the current outline each time. KGEC checks the draft against direct claim excerpts in order. Prerequisites remain context. Reordering or paraphrasing can trigger conservative checks. The output is a pending outline draft for human review. Use the 3.9 assembly workflow to combine these drafts for review.
- **Privacy.** These commands run locally without model or classifier calls. Session files, exported text, terminal output and reports can contain private writing. Keep them out of Git. Reviewer and author labels are self-attested.

## Author voice and preferences in 3.5

Run `bash examples/voice.sh` for an offline walkthrough. It simulates consent and review on synthetic data. Open the printed run directory and read `brief.md` beside `comparison.json`. The brief pairs graph obligations with optional examples from the same rhetorical role. The author writes the paragraph and decides which preferences apply.

### Build a private reference

Use a JSON array in a private directory. Each row represents one passage. Replace the illustrative values below with verified, authorized writing before use.

```json
[
  {"author_id":"Author-ID","document_id":"paper-a","role":"results","split":"train","consent":true,"provenance":"author_verified","share_with_model":false,"text":"We measured response time under load."},
  {"author_id":"Author-ID","document_id":"paper-b","role":"results","split":"heldout","consent":true,"provenance":"author_verified","text":"Latency varied across trials."}
]
```

Use a stable document ID across excerpts. Reserve whole documents for evaluation before building the profile. Each selected row requires explicit consent. Only `author_verified` rows contribute. The engine counts and excludes `unverified`, `provisional`, `generated` and `synthetic_example_not_author` rows. It rejects normalized duplicate passages and conflicting document splits within the selected author. It cannot detect paraphrases or authenticate provenance. Missing author IDs map to `local` for single-author legacy corpora. Specify `--author` for mixed files.

An optional `rules.json` groups preferred terms, equivalent expressions and discouraged phrases by role.

```json
{"author_id":"Author-ID","roles":{"results":{"preferred":{"latency":["response time","delay"]},"avoid":["obviously"]}}}
```

Use UTF-8 text files for queries and comparisons. Use new output paths on each run.

```sh
python -m kgec profile corpus.json runs/voice.json --author Author-ID --rules rules.json
python -m kgec voice retrieve runs/voice.json query.txt runs/examples.json --role results --limit 3 --exclude-document paper-current
python -m kgec voice compare runs/voice.json before.txt after.txt runs/style.json --role results
python -m kgec voice evaluate runs/voice.json runs/heldout.json
python -m kgec brief paper.tex runs/graph.json runs/snapshot.json --profile runs/voice.json --author Author-ID --output runs/private-brief.md
```

- Retrieval combines TF-IDF cosine similarity with shared concepts from the role dictionary. It returns up to one matching passage per document, excludes exact query matches and runs locally. Synonyms outside the dictionary may be missed. `--exclude-document` filters retrieved examples only. Leave the current manuscript out of training for independent comparison.
- The role reference averages passages within each document, then weights documents equally. With one or two verified training documents it is provisional. Three or more yield a documented reference. Missing references yield null distances. Held-out text stays in the original corpus. The profile retains its digest, document ID, role, features and distance.
- Compare reports show source, candidate, reference, changes and possible term substitutions. Distance is the root mean square of feature differences scaled by the larger of one and the absolute reference value. Sentence boundaries, subordination, transitions, hedges and citations use English-oriented heuristics. Review differences in context. A smaller distance carries no approval or authorship claim.

### Feedback and privacy

Use the profile author ID as the reviewer when adding a preference. The review and `learn` commands below bind explicit feedback to a patch and role. Supply the complete review history so rejections suppress corresponding preferences. Use `learn --previous` to carry memory forward. Add `--memory runs/author_memory.json` to `brief` or `plan` to use the selected memory. It replaces any embedded memory for that invocation. To withdraw a preference, rebuild memory from the retained approvals. The manuscript still requires separate author and technical approvals.

Model calls require explicit authorization. `plan --model --allow-model-upload` sends the manuscript context and keeps profile guidance local by default. Adding `--allow-voice-upload` also shares the selected role's terms and preferences and up to three retrieved examples of at most 2,000 characters each. Each shared example must individually set `share_with_model` to true. Review terms and feedback for sensitive details before enabling this option. Classifier measurements stay outside the engine.

Profiles contain training prose. Keep corpora, profiles, memory, retrieval results, plans and briefs private. Hashes detect changes but provide no identity verification or encryption. Rebuild pre-3.5 profiles from the authorized corpus and regenerate memory from reviewed records. A new revision uses a complete replacement corpus and inherits prior rules and memory unless replaced. For example, use one of these commands.

```sh
python -m kgec profile updated.json runs/v2.json --author Author-ID --previous runs/voice.json
python -m kgec voice forget runs/voice.json runs/reduced.json --document paper-a
```

Forgetting recomputes references and evaluation in a new file. Remove withdrawn rows from future corpora too. To unlink one validated profile, use `python -m kgec voice delete runs/voice.json --author Author-ID --confirm-hash FULL_PROFILE_HASH` with its exact `profile_hash`. Earlier revisions, original corpora, memory, exports, remote copies and backups require separate cleanup.

## Document ingestion and LaTeX

Run `bash examples/ingestion.sh` to process [a synthetic paper](examples/paper.tex) and [its BibTeX file](examples/fixture.bib). The script prints a fresh run directory. It checks the graph, resolves three internal references, links two captions, checks the citation key and verifies that the preview differs only at the intended prose edit. The fixture's automated annotation approval is for synthetic testing only.

### Inventory a manuscript

```sh
python -m kgec ingest paper.tex runs/inventory.json
python -m kgec query paper.tex runs/inventory.json runs/sections.json --kind section
python -m kgec query paper.tex runs/inventory.json runs/captions.json --relation CAPTION_OF
python -m kgec query paper.tex runs/inventory.json runs/refs.json --relation REFERS_TO
python -m kgec ingest references.bib runs/entries.json
python -m kgec bibliography paper.tex runs/inventory.json references.bib runs/citations.json
python -m kgec extract paper.tex runs/draft.json
```

Inspect the draft, source block IDs, quotations and protected regions. Supply separately reviewed evidence as described below. Use the existing review, planning, paragraph and compilation commands with the same source type. For a LaTeX preview use an output such as `runs/paper_preview.tex`. KGEC parses the syntax tree without executing TeX, expanding user macros, loading included files or fetching bibliography resources. Compilation writes revised source. Use a separate trusted TeX toolchain to typeset it.

| Input | Structural support and editing limits |
| --- | --- |
| UTF-8 LaTeX (.tex) | A pylatexenc syntax tree identifies the document body, nested headings, plain paragraphs, math, proof and code environments, floats, captions, labels, references and citation keys. Plain prose is eligible. Citations, references, inline math, escaped characters and common text formatting inside a paragraph are locked: the surrounding sentence can change, and every locked expression must return unchanged and in the same order. Paragraphs with comments, unknown macros, footnotes, groups or display math stay protected. Unsupported environments are retained as a unit. |
| UTF-8 BibTeX (.bib) | Read-only entry inventory with unique keys, source text and literal fields. Start each entry on a new line. String definitions, comments and preambles are excluded from the entry list. The bibliography report matches exact keys and lists missing and unused entries. It cannot verify that a paper supports a claim. |
| Markdown (.md) | CommonMark block maps and table support with heading hierarchy. Fences, tables and images are protected. Inside a paragraph, emphasis, code, links, math, footnote markers and author keys such as `[@alpha; @beta]` are locked under the same rule. Raw HTML and unrecognized markup protect the whole paragraph. |
| DOCX (.docx) | Main body paragraphs, built-in headings, tables, drawings, captions and Office math. Plain-text runs in body paragraphs are editable. Phrases whose formatting differs from the rest of the paragraph, such as italics or subscripts, are locked and keep their style. The writer updates the paragraph in the document XML and copies the remaining ZIP members. Tracked changes, hyperlinks, bookmarks, tabs, line breaks and fields, including citation manager fields, still protect the paragraph. So does a formatted phrase that also appears elsewhere in the paragraph. Headers and footers are outside the body inventory. Signed packages cannot be edited. The uncompressed package limit is 100 MB. |
| Selectable PDF (.pdf) | Geometric reading order for simple one- or two-column pages. Spanning blocks split column bands. Native indices and bounding boxes are retained for rendering. Heading detection uses size or weight and common heading names. Review ambiguous layouts manually. Scans require a text layer. |
| UTF-8 text (.txt) | Blank-line paragraphs with exact source offsets. |

Locked expressions are recorded in the inventory, so annotate and approve affected manuscripts again after upgrading from a version without them. To draft new paragraphs from an outline, use claims whose source passage has no inline syntax.

For text formats, block positions count Unicode characters in the original file. DOCX stores the body element index. PDF stores page, native block, column and bounding box. Sentence and syntax anchors use offsets relative to the block, with an exclusive end. Generated text and DOCX files are parsed again before publication. Changes to structure or retained content stop the operation. The PDF renderer continues to check retained text, drawing counts and pixels outside authorized regions. It uses Nimbus Roman for replacements, so exact font matching and arbitrary page layouts remain open.

## Offline synthetic example

```sh
bash examples/replay.sh
```

[The replay script](examples/replay.sh) creates a fresh directory for each run, prints its path, and exercises annotation review, ingestion, profiling, planning, compilation, mutations, blind pairs and both measurement locks. It uses synthetic fixtures and does not transmit data.

The synthetic preview is not approved output. Private research fixtures and run artifacts must be kept local and out of Git.

## ParaSubgraph Engine

Run `bash examples/paragraphs.sh` from the project root. The synthetic example builds a reviewed graph, prepares a manuscript brief and an outline snapshot, changes an upstream objective, checks which paragraphs need rebuilding and writes a new brief. All outputs stay in a fresh directory under `runs/`.

### Write from a reviewed manuscript

Set `run` to the directory printed by that example. Use fresh output names on each invocation.

```sh
src=examples/paragraphs.md
graph="$run/graph.json"
python -m kgec subgraph build "$src" "$graph" --paragraph b:01:01 \
  --objective "Summarize token usage relative to Method B." \
  --preference "State the conditions first." --output "$run/sample.json"
python -m kgec subgraph inspect "$run/sample.json"
python -m kgec subgraph validate "$src" "$graph" "$run/sample.json"
python -m kgec brief "$src" "$graph" "$run/sample.json" --output "$run/sample.md"
```

Select a reviewed, editable source block ID or its paragraph node ID. The brief includes its section, role, immediate neighboring blocks, obligations, exact evidence locations, citations, connected context and preservation checklist. Neighbors supply continuity only. Repeat `--preference` for explicit writing guidance. A preference cannot override a scientific constraint.

### Plan a new paragraph from an outline

Use [the example outline](examples/outline.json) as a template. Set `source_sha256` to the evidence graph's source hash. In document order, give each paragraph a unique ID, section, objective, role and reviewed claim IDs. Optional `depends_on` lists other outline paragraph IDs. Optional `preferences` lists author instructions. The outline requires a reviewed source graph even when the target manuscript has yet to be drafted.

```sh
python -m kgec subgraph build "$src" "$graph" --outline examples/outline.json \
  --paragraph P2 --output "$run/new.json"
python -m kgec subgraph impact "$src" "$graph" "$run/sample.json" "$run/new.json" \
  --outline "$run/revised.json" --output "$run/changes.json"
python -m kgec subgraph build "$src" "$graph" --outline "$run/revised.json" \
  --paragraph P2 --previous "$run/new.json" --output "$run/new-v2.json"
python -m kgec brief "$src" "$graph" "$run/new-v2.json" \
  --outline "$run/revised.json" --output "$run/new-v2.md"
```

### Evidence and revision rules

- Every required claim and transitive prerequisite needs a reviewed, uniquely anchored evidence quote. A citation or a block-level link alone is insufficient. See [the synthetic example](examples/paragraphs.sh) for the claim-level `evidence` field. A human must assess whether the quote supports the assertion.
- Required context follows the same graph links as the compiler. Reviewed claims on explicit `DEPENDS_ON` targets become prerequisites. Shared concepts and evidence passages are included, but the other claims that use them are not. Outline cycles are invalid. Source graph cycles are traversed once. The engine rejects contexts over `KGEC_MAX_CHARS` without truncating them.
- Build saves a diagnostic `REVIEW_REQUIRED` snapshot for missing evidence or connected conflicts. Inspect lists their IDs. Validate and brief refuse that snapshot. Fix the reviewed inputs and rebuild. `READY_TO_DRAFT` permits a brief and a writing session. Patch review and compilation remain separate.
- Inspect checks internal hashes offline. Validate and brief rebuild against the current source, graph and, for outline entries, the supplied current outline. Impact checks multiple snapshots and reports `INVALIDATED` for stale or unavailable dependencies. These checks run on demand. No background watcher edits saved files.
- The version hash covers the revision and ordered history of previous hashes. Keep past files for audit. Use `--previous` for the same paragraph and source. Manuscript objectives and preferences carry forward unless replaced. Changing source bytes requires new source review and a fresh history. A disconnected graph change can leave a snapshot valid.
- Snapshots and briefs contain manuscript text. Keep them private. Graphs, annotation approvals and paragraph snapshots use 3.4. Outlines keep the 3.3 format. Plans and author approvals retain the 3.2 format. Review lists support 3.7 technical decisions.

## Typed research graph

Run `bash examples/research.sh` for an offline demonstration with synthetic measurements, an evidence quote anchored to a protected table and two proposed changes. The example tests one valid copyedit and one invalid time-unit change. The script prints the location of the graph, neighborhood, conflict report, Cytoscape.js data, plan and unapproved Markdown preview.

### Local workflow

```sh
python -m kgec extract examples/research.md runs/draft.json
# Inspect the draft. Save approved selections and any corrections as runs/checked.json.
python -m kgec review-annotations examples/research.md runs/checked.json runs/approved.json --reviewer Author-ID
python -m kgec ingest examples/research.md runs/typed.json --annotations runs/approved.json
python -m kgec query examples/research.md runs/typed.json runs/measurements.json --kind quantity
python -m kgec query examples/research.md runs/typed.json runs/neighborhood.json --start claim:b:01:01:0 --depth 2
python -m kgec conflicts examples/research.md runs/typed.json runs/conflicts.json
python -m kgec visualize examples/research.md runs/typed.json runs/cytoscape.json
```

All four new commands run locally. Graph readers verify the supplied source. Query traversal follows both directions for up to ten hops, preserving edge direction in the output. Use `--relation HAS_QUANTITY` to restrict traversal. The optional `--kind` filter applies after traversal. A query result is an inspection view. Planning always retrieves the full mandatory context. The visualization export contains Cytoscape.js `elements.nodes` and `elements.edges` with manuscript excerpts. Keep these files private.

### What extraction recognizes

Alongside the qualitative categories above, `extract` proposes single-measurement English sentences such as “Sample A weighed 10 kg under dry conditions [7].” and “Method A used 10% fewer tokens than Method B under dry conditions [7].” The supported verbs, units and syntax are in [science.py](kgec/science.py). Each fact binds the subject, predicate, signed decimal string and unit to a unique complete sentence. Optional fields include condition, comparison direction, metric and comparator. Bracketed numeric citations retain their source text. Normalized keys remove spacing and standardize range dashes without inventing intermediate references.

The extractor skips unsupported sentences, repeated ambiguous quotes and protected blocks. Review the entire block before approving it. Use explicit legacy claim obligations and human review for unsupported statements. To correct a bad parse, remove the fact and supply suitable literal obligations, or omit the span. Arbitrary fact values that disagree with the source parser fail validation.

Add an `evidence` array to an individual claim, for example `[{"span":"b:01:03","quote":"The token counts were recorded under dry conditions."}]`. A quote must occur exactly once in the named block. Add optional `tags` to the block annotation, for example `[{"type":"limitation","quote":"Only dry conditions were tested."}]`. Supported tags cover concepts, definitions, hypotheses, experiments, limitations, author mentions, equations, tables and figures. Human review establishes whether a citation or evidence quote actually supports the claim.

### Graph semantics and limits

- Each source block has a paragraph representation and punctuation-based sentence anchors. Markdown headings group subsequent blocks. Table, figure and equation markers provide a basic inventory. Source offsets are zero-based Unicode character positions within a block with an exclusive end. PDF locations retain the original block box.
- Typed claim obligations connect to subject and comparator mentions, quantities, units, conditions, citations and evidence. Identical case-sensitive entity names share a concept. The graph rebuilds these nodes and edges from reviewed inputs on load. It does not infer aliases.
- Conflict checks compare reviewed facts with matching entities, predicate, metric, unit and condition. Opposing directions or differing values with the same baseline create a `CONTRADICTS` edge. These flags require investigation. Different experiments can legitimately disagree. Reverse comparisons use direction only because percentage baselines differ. No unit conversion or general entailment check is performed.
- A conflict pauses editing in its connected dependency context before generation and during compilation. Resolve it through corrected evidence, annotations or a new source version and regenerate the plan. Guards compare recognized facts and ordered quantity-unit pairs at planning and compilation. Sentences containing multiple recognized measurements must remain unchanged apart from whitespace. Unsupported paraphrases can be rejected, and unsupported scientific changes can escape detection.
- The mutation report retains the original 13 cases and adds 20 under `scientific`. Another 11 under `screening` check that changes the blocking guards accept still raise a reviewer question. These fixed fixtures do not estimate performance on real manuscripts.

## Migrating to 3.4

- Re-ingest original files from earlier releases. Review the new inventory and remap annotation, outline and evidence IDs before creating fresh approvals, graphs, snapshots, plans and reviews. The parser can split or reorder blocks. Approval hashes bind the original bytes and complete parsed inventory, including the format and geometry. Bare annotation mappings and unreviewed suggestions are accepted only by `review-annotations`. Ingestion without annotations leaves every block protected.
- Give every output a fresh path. To extend review or preference history, supply `--previous OLD_FILE` to `review` or `learn` and write a new revision. Preserve the complete history including rejections.
- Export the eight versioned JSON Schemas with `python -m kgec.schemas runs/schemas`. Runtime checks additionally validate source bytes, offsets, relationships, approval hashes and patch dependencies.
- Set `KGEC_MAX_SPANS` (default 1000, minimum 0), `KGEC_MAX_CHARS` (1–140000, default 140000) or `KGEC_FONT_DIR` in the environment. The plan flag `--max-spans` overrides the span default. Upload consent always requires a command flag.

The graph follows evidence, claim, concept and revision links until no new nodes remain. Most links are followed in both directions. A shared concept or evidence passage does not lead to the other claims that use it, unless the passage sits in the paragraph being edited. Explicit block links and direct contradictions are always followed. Document membership and reading order do not expand the selection. Oversized contexts produce an author question. In the workspace, only the oversized paragraph is blocked. Projects started before this rule may need a fresh workspace if their paragraph contexts change. An unrelated disconnected node does not invalidate a patch.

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
python -m kgec profile corpus.json runs/profile.json --author Author-ID
python -m kgec plan source.pdf runs/graph.json runs/plan.json --model --allow-model-upload --semantic-screen --profile runs/profile.json
```

The compatible-chat adapter expects a JSON chat response. It is provider-configurable, defaults to no network, and can use a trusted local endpoint. Only use an external endpoint if you have permission to transmit the source and corpus. Semantic model screening is preliminary, not an independent scientific review. You can use the replay provider with manually authored patches instead. For generic PDFs the compiler preserves source geometry; if an edit does not fit or unchanged content cannot be verified, it halts without emitting output.

## Review, commit, learn

Inspect `plan.json`. Each patch lists source, context and candidate hashes, deterministic guard results, obligation IDs and descriptive voice metrics. Choose specific spans for review. The command records a *self-attested* review, not cryptographic identity authentication; production should use trusted identity and signed approvals.

```sh
python -m kgec review runs/plan.json runs/author-review.json --role author --reviewer Author-ID --span b:01:00 --preference "Prefer explicit conditions beside the result."
```

Follow [Independent technical review](#independent-technical-review-in-37) for each claim. Pass the completed review list to compilation and learning.

```sh
python -m kgec compile source.pdf runs/graph.json runs/plan.json runs/final.pdf --reviews runs/reviews.json --report runs/report.json
python -m kgec learn runs/plan.json runs/reviews.json runs/author_memory.json
```

Use real author/reviewer identities only; two distinct reviewer labels are required and do not themselves authenticate the people. Review each candidate; every selected patch must be independently approved by both roles. Explicit author preferences can be included with `plan --memory runs/author_memory.json`. Generated prose is never silently added to an author-written training corpus. For a rejected patch, remove it from the plan only through regeneration/replanning with approved inputs; never tamper with patch hashes. A dependency change invalidates the affected patch. A plain unapproved preview requires a filename containing `preview` and explicit `--preview`.

## Pangram integration and external evaluation in 3.8

Run `bash examples/pangram.sh` to exercise two locks, local response imports, paragraph mapping, matched comparison and an MCP stdio handshake. This walkthrough uses invented responses and spends no credits. Read `source.md`, `candidate.md` and `comparison.json` in the printed directory. A window overlaps two spans and one mismatched window stays unmapped.

### Choose what can leave the computer

Recreate pre-3.8 locks from the original inputs. Each new lock contains private text, exact offsets, a source hash and a binding to one plan or writing session. All lock and preflight commands run locally. For an author's latest saved draft, repeat the same context flags used in the session, including any outline, profile, memory and document exclusion.

```sh
python -m kgec write lock paper.md runs/graph.json runs/snapshot.json runs/v2.json \
  --author Author-ID --output runs/draft-lock.json
python -m kgec pangram-check runs/draft-lock.json
```

This locks just that paragraph. It excludes prior drafts, evidence, author profiles and review notes. A draft can be measured before submission. This confers no approval. For a matched pair from an existing plan, use the same scope for both variants.

```sh
python -m kgec lock paper.md runs/graph.json runs/plan.json runs/source-lock.json --variant source --span b:01:01
python -m kgec lock paper.md runs/graph.json runs/plan.json runs/candidate-lock.json --variant candidate --span b:01:01
```

Repeat `--span` to include more blocks. Omitting it includes **all nonempty source blocks**, including protected material. Inspect the private lock locally before authorizing a transfer. Text uses two newlines between blocks. Each lock hash covers the selection, variant, offsets and content. The hash detects changes and does not authenticate the source.

### Run one authorized measurement

KGEC uses Pangram's [asynchronous REST API](https://docs.pangram.com/api-reference/ai-detection). Supply `PANGRAM_API_KEY` securely through the process environment. Never put it in a command argument, lock or committed configuration. Run preflight and use the exact `lock_hash` it displays. The second command can transmit unpublished text and incur charges.

```sh
python -m kgec pangram-check runs/draft-lock.json
python -m kgec pangram runs/draft-lock.json runs/draft-report.json \
  --model default --allow-pangram-upload --confirm-hash EXACT_LOCK_HASH
python -m kgec pangram-brief runs/draft-lock.json runs/draft-report.json runs/measurement.md
```

- The client checks [models](https://docs.pangram.com/api-reference/models), [inference capacity](https://docs.pangram.com/api-reference/limits) and [available balance](https://docs.pangram.com/api-reference/balance) before a new submission. It sends the locked text, selected model and `public_dashboard_link=false` to the fixed Pangram endpoint. Redirects and automatic retries are disabled.
- Default limits are 140,000 characters (`KGEC_MAX_CHARS`), 25,000 whitespace-delimited words (`--max-words`), 180 polls (`--max-polls`) and 180 seconds of polling (`--timeout`). Both polling limits have a maximum of 600. A positive balance is required. `--min-balance-usd` can raise the pre-submission threshold. These checks provide no dollar cost guarantee or account-wide rate control. Each invocation submits at most one text.
- Before POST, KGEC reserves the text digest in a private `.kgec-pangram/` directory beside the lock. It saves a task receipt after receiving an ID. Keep both files. On a polling interruption, repeat the authorized command with the same lock and model, a fresh output path and `--resume`. This only polls the saved task. If a reservation has no receipt, check provider activity before considering any new submission. An ambiguous failure may be billable. Duplicate prevention is local to this directory.
- For a completed response already on disk, use `python -m kgec pangram-import LOCK RAW_JSON REPORT --task-id ID --model SELECTOR`. This verifies the response against the lock without network access. Imports are labeled separately. The original response can contain private text.

### Read results independently

`pangram-brief` rebuilds the report against its lock. It shows whole-text fractions and the verified windows that intersect each span. Window numbers start at zero and end offsets are exclusive. Windows may overlap or cross paragraphs. They are contextual observations, so KGEC does not derive paragraph scores by averaging them. Inspect short passages with particular caution.

Pangram may normalize submitted text. If the returned text differs only by Unicode NFC or whitespace normalization, the global result is retained and **all paragraph mappings are withheld**. Other text changes fail validation. Unverified or separator-only windows remain in the unmapped list.

For two completed measurements, run the following command with their original locks.

```sh
python -m kgec compare runs/source-report.json runs/candidate-report.json \
  runs/source-lock.json runs/candidate-lock.json runs/comparison.json
```

The reports must match their locks and share a source, plan, ordered selection, origin, selector and returned model version. Imports cannot be paired with live reports. Numeric differences express classifier outputs only. They establish neither authorship nor technical accuracy. No score feeds generation, candidate selection, author memory, technical review or compilation.

### Local MCP bridge

KGEC provides its own stdio server over the same REST adapter. Configure a trusted MCP client to run the installed `kgec-pangram-mcp` executable with absolute manifest and report paths as arguments. For example, this configuration exposes offline preflight only.

```json
{
  "mcpServers": {
    "kgec-pangram": {
      "command": "/absolute/path/to/.venv/bin/kgec-pangram-mcp",
      "args": ["/private/draft-lock.json", "/private/draft-report.json"]
    }
  }
}
```

The zero-argument `pangram_preflight` tool returns size, variant and hash. To authorize one specific lock, launch a new server with `--allow-pangram-upload --confirm-hash EXACT_LOCK_HASH` appended as separate arguments and the API key in its environment. This exposes `pangram_measure` to the connected client for the configured lock. The client cannot supply new text, paths, selectors or credentials. Only a completion summary returns through MCP. Open the saved report locally. Stop the server after use. The same budget and resume flags apply.

## MCP paper service

`kgec-mcp` offers paragraph editing to a platform that already signs its users in, such as an agent host. Each user gets a private paper store. An agent can read, check and suggest text over MCP. New text is saved only when the author saves or accepts it on the editing page or a review page, or through the web API.

```sh
uv sync --locked --extra service
export KGEC_SERVICE_KEY="$(openssl rand -hex 32)"
kgec-mcp --data /private/kgec-papers --public-url https://kgec.example.com
```

To deploy it as a BigGraph AI agent, follow [deploy/README.md](deploy/README.md).

The platform's server connects to `/mcp` (streamable HTTP) with two headers. Never send the key to a browser: whoever holds it can act as any user.

```yaml
mcpServers:
  kgec:
    type: streamable-http
    url: http://127.0.0.1:8790/mcp
    headers:
      X-KGEC-Key: "${KGEC_SERVICE_KEY}"
      X-User-Id: "{{LIBRECHAT_USER_ID}}"
```

| MCP tool | What it does |
| --- | --- |
| `paper_create`, `paper_list`, `paper_outline` | Start a paper with a link to its editing page, find it, list its paragraphs, pins and pending suggestions |
| `editor_link` | Get a new link to one paper's editing page |
| `paragraph_get`, `paragraph_check` | Read a paragraph and its history, get feedback on a draft |
| `paragraph_suggest` | Propose text and get a review link. Nothing is saved yet |
| `version_pin`, `version_restore` | Name a version that never changes, bring one back as new revisions |
| `language_guide`, `language_setup` | Read the optional writing language, get a link where the author turns it on and approves terms |
| `ai_wording`, `style_sample_link` | List sentences that came from AI suggestions, get a page where the author offers a paper as a sample of their own style |
| `ai_use_statement`, `detector_report_link` | Draft an AI-use disclosure, get a page where the author can request a Pangram report |
| `paper_export` | Build the saved paper or a pinned version and get a download link |

The web API takes the same headers and a JSON object at `POST /api/<operation>`. It has every tool above plus the author's own actions: `paragraph_save` (with `expected_revision`, so a stale page cannot overwrite newer text), `paragraph_join`, `paragraph_split`, `suggestion_decide`, `language_set`, `style_set` and `paper_delete`. `paper_document`, `version_compare` and `suggestion_get` are reads for a page. Call these only for an action the signed-in author took.

**Editing page.** The author uploads a file, clicks a paragraph, edits it with feedback beside it, and presses Save. The page also shows an agent's pending suggestions, marks sentences that came from an AI suggestion, pins, compares and restores versions, and exports the paper. Each link works for 24 hours and acts for its user, so treat it like a password. A link from `paper_create` or `editor_link` with a paper opens that paper only. The platform can call `POST /api/editor_link` without a paper to open all of the user's papers, including creating and deleting them. To try the page on your own computer, print such a link at start:

```sh
KGEC_SERVICE_KEY="$(openssl rand -hex 32)" kgec-mcp --data /tmp/kgec-try --local-author me
```

**Paragraphs from a PDF.** KGEC finds headings and page numbers, and joins a paragraph that continues in the next column or on the next page. It joins only when the sentence is clearly unfinished, so some breaks stay. The author can join or split paragraphs on the page. Each join or split is a revision, so pins and restore include it. Other formats keep the paragraphs of the source file.

**Writing language.** Each paper can turn on Clear, a small set of rules for plain research prose. It is off by default, and nothing below applies until the author turns it on. The author turns it on and approves a term list on a setup page (`language_setup` returns the link) or through `language_set`. The agent reads the rules with `language_guide`.

When it is on, `paragraph_suggest` checks the agent's text first, as a compiler checks code. Text that breaks a rule comes back as `needs changes`, with the place of each finding in `at`. So does text that loses or adds a number, citation, formula, negation or degree of certainty, unless the agent names that change in `intended_changes` because the author asked for it. After five tries the author gets the text anyway, with its open findings shown. The author's own edits only get comments.

The rules ask for a direct author voice: "we measured", not "it was measured". The agent may not claim work or opinions that the paper does not state.

The rules are lexical patterns, so they can miss a problem or flag a good sentence. They cannot prove that the meaning is unchanged: the author still decides. They describe clear writing and are not tuned to any AI detector. Authors still need to follow their venue's rules on disclosing AI use.

The rules also ask for a mix of sentence lengths: four sentences in a row with nearly the same length are flagged.

**The author's own style.** `style_sample_link` returns a page where the author confirms that they wrote an uploaded paper themselves. While the writing language is on, `language_guide` then returns the author's usual sentence length and up to three example paragraphs, taken from the uploaded text and never from later edits. Text far from that length gets a `note`, which blocks nothing. The author can stop using a sample on the same page.

**AI wording to rewrite.** `ai_wording` lists the current sentences that came from accepted AI suggestions, so that the author can write them in their own words. `ai` marks a sentence AI wrote. `ai_edited` marks AI and author wording mixed. `start` and `end` count characters in the paragraph's current text. A flag ends when the sentence no longer resembles the AI text, and `paragraph_check` shows whether the facts changed. This is read from the edit history and is not a guess, but it cannot see AI text that was in the upload or pasted into an edit. A rewritten sentence still counts as AI-suggested in the AI-use statement.

**AI-use statement.** `ai_use_statement` drafts a disclosure from the edit history: how many paragraphs hold AI-suggested wording, how many of those the author edited, and in which sections. Editing AI wording by hand still counts as AI-suggested. KGEC cannot see AI used elsewhere, such as in the uploaded draft or in pasted text, so the author completes and checks the statement.

**Pangram report.** Off unless the service starts with `--allow-pangram-upload` and `PANGRAM_API_KEY`. `detector_report_link` returns a page where the author agrees to send the saved body text to Pangram. Each report is charged to the service's Pangram account. An unchanged text is not sent again from the same browser, and each user can request five reports a day. The page lists the passages Pangram marked and says which have changed since. These are estimates and can be wrong in both directions, above all for short passages. The result appears only in the browser that sent the paper. It is not returned by any MCP tool or API operation, and nothing in KGEC uses it to change text. An agent that can drive a browser could still open a link it was given, so do not give such tools to the same agent.

**Feedback.** Changed numbers, citations, formulas and units come back as `warning`; wording questions come back as `note`. Neither blocks a save. Edits that the file format cannot hold are refused, for example a blank line inside a paragraph. Word edits must keep specially formatted words. Only body paragraphs can be edited.

**Export.** An author can export alone. The file name and result say `author approved`, and `independently_reviewed` is false. This is separate from the dual approval that `kgec compile` requires. LaTeX, Markdown, text and Word papers keep their format and everything outside the edited paragraphs. A PDF is rebuilt from its text as Word, Markdown, LaTeX or text, without the original layout or figures, and its tables and equations become plain text. PDF paragraphs follow the PDF's own text blocks, so one that crosses a page or column is split.

**Storage.** Each user has one SQLite file under `--data`, in a folder named by a hash of the user ID. Papers are not encrypted, so use an encrypted disk, back the folder up, and run one service per folder on a local disk. The edit history is hash-chained to find damage; it is not proof against someone who can write to the disk. Uploads are read in a separate process with time and memory limits. Review, setup and report links last 24 hours, upload and download links one hour. Anyone with a link can use it until then. Changing the service key cancels every link.

Nothing is sent to a model, a detector or any other service, except a Pangram report that the author agrees to. Serve it over HTTPS. PyMuPDF is licensed under AGPL or a commercial license; settle which one applies before offering this as a hosted service.

## KEL: one text for each meaning record

`kgec/kel.py` is an experimental language for engineering statements. `render` turns a checked record into its only text, and `parse` turns that text back into the same record. Neither uses a model. Every mention of an entity carries its identifier, as in `the pump P1`, so nothing depends on working out what "it" or "the pump" refers to. Text outside the language is refused with a named reason.

```
python -m kgec.kel render benchmarks/kel/lexicon.json record.json
python benchmarks/kel/run.py
```

No other part of KGEC uses it yet, and it does not extract records from prose. The round trip shows that a text says what its record says. It does not show that the record matches its source. See `benchmarks/kel/README.md` for the benchmark and its limits.

## Measured author voice and fidelity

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
