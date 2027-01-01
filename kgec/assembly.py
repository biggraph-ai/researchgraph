"""Assemble submitted author revisions without copying earlier drafts or profiles."""

from copy import deepcopy
from html import escape

from . import compiler, guards, subgraphs, technical, voice
from .graph import verify_source
from .schemas import Outline, OutlineDraft, Plan, check, check_plan
from .util import KGECError, canonical, digest, fingerprint
from .writing import Workspace


def _ordered(g, outline, ids):
    if outline is None:
        return [s["id"] for s in g.spans if s["id"] in ids]
    check(Outline, outline)
    order = []
    seen = set()
    for row in outline["paragraphs"]:
        if row["id"] in seen or not set(row.get("depends_on", [])) <= seen:
            raise KGECError(
                "Each outline prerequisite must precede its dependent paragraph"
            )
        order.append(row["id"])
        seen.add(row["id"])
    if seen != set(ids):
        raise KGECError("Supply exactly one submission per outline paragraph")
    return order


def _outline_patch(g, p, text, origin, index, prior, fmt, max_chars):
    """Page zero is reserved for virtual review slots, never evidence graph edits."""
    claims = [g.nodes[c] for c in p["claims"]]
    base = " ".join(c.get("quote") or c["assertion"] for c in claims)
    html = "<p>" + escape(text, quote=False) + "</p>"
    checks, parsed = guards.test(base, html, claims)
    if parsed != text or not all(checks.values()):
        raise KGECError("Outline claim checks failed")
    related = {
        "Section": p["section"],
        "Paragraph": p["paragraph_id"],
        "Objective": p["objective"],
    }
    for node in p["nodes"]:
        if node["type"] == "source_block":
            related[node["id"]] = node["text"]
    parents = {}
    for dep in p["dependencies"]:
        key = dep["id"]
        parents[key] = prior[key]["patch_hash"]
        related["Prerequisite " + key] = prior[key]["text"]
    context = {"source": base, "dependencies": related}
    if len(canonical(context)) > max_chars:
        raise KGECError("Outline review context exceeds budget")
    measure = voice.measure(base, text, p["role"], {})
    measure["author_id"] = origin["author_id"]
    patch = {
        "span": f"b:00:{index:02d}",
        "writing": origin,
        "text": text,
        "html": html,
        "obligations": p["claims"],
        "guards": checks,
        "semantic_screen": {"decision": "not_run", "issues": []},
        "voice_measure": measure,
        "outline_context": context,
        "source_sha256": p["source_sha256"],
        "span_sha256": digest(base),
        "context_sha256": fingerprint([fmt, p["version_hash"], parents]),
    }
    patch["patch_hash"] = fingerprint(patch)
    return patch


def build(
    g, source, items, *, outline=None, fmt=None, max_chars=140000, max_spans=1000
):
    verify_source(g, source)
    if not items or len(items) > max_spans:
        raise KGECError("Empty or oversized paragraph selection")
    fmt = fmt or ("md" if outline is not None else g.spans[0]["format"])
    selection = {}
    for snap, session, submission in items:
        # Source inventory is verified once for the full selection above.
        subgraphs.validate_snapshot(g, snap, outline=outline, max_chars=max_chars)
        if not isinstance(session, dict):
            raise KGECError("Expected a saved writing session")
        if (snap["mode"] == "outline") != (outline is not None):
            raise KGECError("Mixed assembly modes")
        key = snap["span"] or snap["paragraph_id"]
        if key in selection:
            raise KGECError("Duplicate paragraph target")
        selection[key] = (snap, session, submission)
    order = _ordered(g, outline, selection)
    patches = {}
    entries = []
    for i, key in enumerate(order, 1):
        p, s, submission = selection[key]
        w = Workspace(
            g, source, p, s.get("author_id"), outline=outline, max_chars=max_chars
        )
        w.validate_history(s)
        if (
            not s["revisions"]
            or s["paragraph_id"] != p["paragraph_id"]
            or s["paragraph_hash"] != p["version_hash"]
            or s["source_sha256"] != p["source_sha256"]
        ):
            raise KGECError("Session belongs to another paragraph revision")
        origin = w.reference(s)
        text = s["revisions"][-1]["text"]
        if outline is not None:
            check(OutlineDraft, submission)
            if (
                submission["paragraph_id"] != key
                or submission["claims"] != p["claims"]
                or submission["source_sha256"] != p["source_sha256"]
                or submission["writing"] != origin
                or submission["text"] != text
            ):
                raise KGECError("Stale outline submission")
            patch = _outline_patch(g, p, text, origin, i, patches, fmt, max_chars)
        else:
            check(Plan, submission)
            check_plan(submission)
            if (
                submission["source_sha256"] != p["source_sha256"]
                or len(submission["patches"]) != 1
            ):
                raise KGECError("Expected one source-bound patch per paragraph")
            patch = submission["patches"][0]
            if (
                patch["span"] != key
                or patch.get("writing") != origin
                or patch["text"] != text
                or patch["voice_measure"].get("profile_hash") != s["profile_hash"]
            ):
                raise KGECError("Select the submission for the latest session revision")
        patches[key] = patch
        entries.append(
            {
                "paragraph_id": p["paragraph_id"],
                "objective": p["objective"],
                "preferences": p["preferences"],
                "history": p["history"],
                "revision_hashes": [row["revision_hash"] for row in s["revisions"]],
            }
        )
    data = deepcopy(
        {
            "schema": "KGEC-assembly-3.9",
            "format": fmt,
            "graph_sha256": g.hash,
            "source_sha256": g.raw["source_sha256"],
            "outline": outline,
            "items": entries,
            "patches": list(patches.values()),
            "decisions": [
                {
                    "span": p["span"],
                    "patch_hash": p["patch_hash"],
                    "decision": "PENDING_REVIEW",
                }
                for p in patches.values()
            ],
        }
    )
    data["assembly_hash"] = fingerprint(data)
    compiler.validate_plan(g, source, data, max_chars=max_chars)
    return data


def validate(g, plan, max_chars):
    """Reconstruct snapshot versions and virtual patch bindings on every use."""
    outline = plan["outline"]
    fmt = plan["format"]
    if outline is None:
        if fmt != g.spans[0]["format"]:
            raise KGECError("Reconstruction must preserve the source format")
    elif fmt == "pdf":
        raise KGECError("New outlines support Markdown, text, DOCX and LaTeX")
    ids = (
        [e["paragraph_id"] for e in plan["items"]]
        if outline
        else [p["span"] for p in plan["patches"]]
    )
    if ids != _ordered(g, outline, set(ids)):
        raise KGECError("Assembly is out of order")
    prior = {}
    revisions = set()
    for i, (entry, patch) in enumerate(
        zip(plan["items"], plan["patches"], strict=True), 1
    ):
        origin = patch.get("writing")
        history = entry["revision_hashes"]
        if (
            not origin
            or len(history) != origin["number"]
            or history[-1] != origin["revision_hash"]
            or len(set(history)) != len(history)
            or origin["session_hash"] in revisions
        ):
            raise KGECError("Invalid or repeated revision history")
        revisions.add(origin["session_hash"])
        snap = subgraphs._snapshot(
            g,
            entry["paragraph_id"],
            outline,
            None if outline else entry["objective"],
            None if outline else entry["preferences"],
            max_chars,
        )
        p = subgraphs.versioned(snap, entry["history"])
        subgraphs.inspect(p)
        if (
            p["status"] != "READY_TO_DRAFT"
            or p["version_hash"] != origin["paragraph_hash"]
            or entry["paragraph_id"] != p["paragraph_id"]
            or entry["objective"] != p["objective"]
            or entry["preferences"] != p["preferences"]
            or p["claims"] != patch["obligations"]
            or patch["voice_measure"]["role"] != p["role"]
        ):
            raise KGECError("Paragraph context changed")
        if outline is not None:
            expected = _outline_patch(
                g, p, patch["text"], origin, i, prior, fmt, max_chars
            )
            if expected != patch:
                raise KGECError("Changed outline patch or prerequisite")
            prior[p["paragraph_id"]] = patch
        elif p["span"] != patch["span"] or "outline_context" in patch:
            raise KGECError("Wrong manuscript paragraph")
    if outline is None:
        end = 0
        for span in g.spans:
            if span.get("start") is not None:
                if span["start"] < end:
                    raise KGECError("Overlapping source spans")
                end = span["end"]


def audit(g, plan, rows, assessment):
    paragraphs = []
    for item, p, case in zip(
        plan["items"], plan["patches"], assessment["patches"], strict=True
    ):
        origin = p["writing"]
        matches = [r for r in rows if r["patch_hash"] == p["patch_hash"]]
        paragraphs.append(
            {
                "paragraph_id": item["paragraph_id"],
                "span": p["span"],
                "revision": origin["number"],
                "writing": origin,
                "revision_hashes": item["revision_hashes"],
                "patch_hash": p["patch_hash"],
                "claims": p["obligations"],
                "technical_status": case["status"],
                "author_approved": any(
                    r["role"] == "author"
                    and r["reviewer"] == origin["author_id"]
                    and r["decision"] == "approve"
                    for r in matches
                )
                and not any(r["decision"] == "reject" for r in matches),
                "reviewers": sorted({r["reviewer"] for r in matches}),
                "review_hashes": [fingerprint(r) for r in matches],
            }
        )
    targets = {p["span"] for p in paragraphs}
    return {
        "assembly_hash": plan["assembly_hash"],
        "source_sha256": plan["source_sha256"],
        "reviews_hash": assessment["reviews_hash"],
        "status": "READY_TO_COMPILE"
        if assessment["status"] == "APPROVED"
        and all(p["author_approved"] for p in paragraphs)
        else "REVIEW_REQUIRED",
        "mode": "outline" if plan["outline"] else "manuscript",
        "format": plan["format"],
        "technical_status": assessment["status"],
        "paragraphs": paragraphs,
        "retained": []
        if plan["outline"]
        else [s["id"] for s in g.spans if s["id"] not in targets],
    }


def inspect(g, source, plan, rows, *, max_chars=140000):
    patches = compiler.validate_plan(g, source, plan, max_chars=max_chars)
    if "assembly_hash" not in plan:
        raise KGECError("Expected an assembly")
    return audit(g, plan, rows, technical.replay(g, patches, rows, max_chars))
