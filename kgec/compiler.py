"""Propose, verify, review and compile; approvals never follow a changed patch."""

from __future__ import annotations

from pathlib import Path

from . import technical
from .graph import verify_source
from .guards import test
from .ingestion import safe_candidate
from .ingestion.locks import flat
from .render import pdf_output, text_output
from .schemas import check_plan, check_reviews
from .util import KGECError, compact, digest, fingerprint, now
from .voice import guidance, measure, validate_profile


def check_candidate(span, html, claims, context):
    checks, text = test(span["text"], html, claims)
    checks["source_syntax"] = safe_candidate(span, text)
    for node in context["nodes"]:
        anchor = node.get("anchor")
        if (
            anchor
            and anchor["span"] == span["id"]
            and node["type"]
            in {
                "entity",
                "evidence",
                "definition",
                "limitation",
                "hypothesis",
                "experiment",
                "author",
                "equation",
                "table",
                "figure",
            }
        ):
            checks["preserve:" + node["id"]] = flat(text).count(
                flat(node["text"])
            ) == flat(span["text"]).count(flat(node["text"]))
    return checks, text


def plan(
    g,
    source,
    provider,
    profile=None,
    reviewer=None,
    max_spans=1000,
    max_chars=140000,
    *,
    allow_voice_upload=False,
    exclude_document=None,
    target_span=None,
    writing=None,
):
    verify_source(g, source)
    profile = {} if profile is None else profile
    if profile != {}:
        validate_profile(profile)
    if max_spans < 0 or max_chars <= 0:
        raise KGECError("Invalid compiler budget")
    decisions = []
    patches = []
    spans = g.eligible
    if target_span is not None:
        spans = [s for s in spans if s["id"] == target_span]
        if not spans:
            raise KGECError("Ineligible writing target")
    for s in spans[:max_spans]:
        try:
            claims = g.obligations(s["id"])
            if not claims:
                raise KGECError("No claim obligations")
            ctx = g.editing_context(s["id"], max_chars)
            proposals = provider.propose(
                s,
                ctx,
                guidance(
                    profile,
                    s["role"],
                    s["text"],
                    external=True,
                    exclude_document=exclude_document,
                )
                if allow_voice_upload
                else {},
            )
            chosen = None
            for candidate in proposals[:2]:
                checks, t = check_candidate(s, candidate, claims, ctx)
                if compact(t) == compact(s["text"]):
                    continue
                if not all(checks.values()):
                    decisions.append(
                        {"span": s["id"], "decision": "REJECT", "guards": checks}
                    )
                    continue
                semantic = (
                    reviewer.semantic_screen(s, t, ctx)
                    if reviewer
                    else {"decision": "not_run", "issues": []}
                )
                if semantic["decision"] in {"fail", "uncertain"}:
                    decisions.append(
                        {
                            "span": s["id"],
                            "decision": "ASK_AUTHOR",
                            "semantic": semantic,
                        }
                    )
                    continue
                p = {
                    "span": s["id"],
                    "source_sha256": g.raw["source_sha256"],
                    "span_sha256": s["sha256"],
                    "context_sha256": ctx["fingerprint"],
                    "html": candidate,
                    "text": t,
                    "guards": checks,
                    "semantic_screen": semantic,
                    "obligations": [c["id"] for c in claims],
                    "voice_measure": measure(s["text"], t, s["role"], profile),
                }
                if writing:
                    p["writing"] = writing
                    p["voice_measure"]["author_id"] = writing["author_id"]
                p["patch_hash"] = fingerprint(p)
                chosen = p
                break
            if chosen:
                patches.append(chosen)
                decisions.append(
                    {
                        "span": s["id"],
                        "decision": "PENDING_REVIEW",
                        "patch_hash": chosen["patch_hash"],
                    }
                )
            else:
                decisions.append({"span": s["id"], "decision": "KEEP"})
        except KGECError as e:
            decisions.append(
                {"span": s["id"], "decision": "ASK_AUTHOR", "reason": str(e)}
            )
    return check_plan(
        {
            "schema": "KGEC-plan-3.2",
            "source_sha256": g.raw["source_sha256"],
            "graph_sha256": g.hash,
            "patches": patches,
            "decisions": decisions,
            "profile_sha256": profile.get("profile_hash") or fingerprint(profile),
            "created": now(),
        }
    )


def approvals_for(plan_doc, reviewer, role, ids, decision="approve"):
    check_plan(plan_doc)
    if (
        not reviewer.strip()
        or role not in {"author", "technical"}
        or decision not in {"approve", "reject"}
    ):
        raise KGECError("Invalid reviewer")
    selected = set(ids)
    if not selected.issubset({p["span"] for p in plan_doc["patches"]}):
        raise KGECError("Unknown patch in review")
    if role == "author" and any(
        p["span"] in selected
        and p.get("writing")
        and p["writing"]["author_id"] != reviewer
        for p in plan_doc["patches"]
    ):
        raise KGECError("Author review must match the writing session")
    return check_reviews(
        [
            {
                "version": "KGEC-review-3.2",
                "patch_hash": p["patch_hash"],
                "span": p["span"],
                "reviewer": reviewer,
                "role": role,
                "decision": decision,
                "timestamp": now(),
            }
            for p in plan_doc["patches"]
            if p["span"] in selected
        ]
    )


def validate_plan(g, source, plan_doc, *, max_chars=140000):
    verify_source(g, source)
    check_plan(plan_doc)
    if plan_doc["source_sha256"] != g.raw["source_sha256"]:
        raise KGECError("Stale source")
    if "assembly_hash" in plan_doc:
        from .assembly import validate

        validate(g, plan_doc, max_chars)
        if plan_doc["outline"] is not None:
            return {p["span"]: p for p in plan_doc["patches"]}
    # Graph identifiers are checked per patch through exact dependency fingerprints, rather
    # than invalidating unrelated approvals simply because an unrelated node was changed.
    valid = {}
    for p in plan_doc["patches"]:
        s = g.nodes.get(p["span"])
        if not s:
            raise KGECError("Missing or duplicate patch span")
        if s.get("policy") != "EDIT_CANDIDATE" or s.get("protected", False):
            raise KGECError("Attempt to edit protected content")
        ctx = g.editing_context(s["id"], max_chars)
        if (
            p["source_sha256"] != g.raw["source_sha256"]
            or p["span_sha256"] != s["sha256"]
            or p["context_sha256"] != ctx["fingerprint"]
        ):
            raise KGECError("Stale patch dependencies")
        claims = g.obligations(s["id"])
        checks, t = check_candidate(s, p["html"], claims, ctx)
        if (
            checks != p["guards"]
            or not claims
            or t != p["text"]
            or not all(checks.values())
            or [c["id"] for c in claims] != p["obligations"]
        ):
            raise KGECError("Patch guards failed during commit")
        if p["semantic_screen"]["decision"] in {"fail", "uncertain"}:
            raise KGECError("Unresolved semantic screen")
        valid[s["id"]] = p
    return valid


def compile_document(
    g,
    source,
    plan_doc,
    output,
    approvals=(),
    preview=False,
    font_dir=None,
    *,
    max_chars=140000,
):
    if Path(source).resolve() == Path(output).resolve():
        raise KGECError("Cannot overwrite source")
    # Avoid clobbering a previously approved document.
    if Path(output).exists():
        raise KGECError("Output already exists; choose a new filename")
    patches = validate_plan(g, source, plan_doc, max_chars=max_chars)
    expected = (
        "." + plan_doc["format"]
        if plan_doc.get("outline")
        else Path(source).suffix.lower()
    )
    if expected != Path(output).suffix.lower():
        raise KGECError("Output extension must match the target format " + expected)
    approvals = check_reviews([] if approvals == () else approvals)
    assessment = technical.replay(g, patches, approvals, max_chars)
    if not preview:
        if patches and assessment["status"] != "APPROVED":
            raise KGECError(
                "Every claim needs independent technical approval. Run technical inspect."
            )
        for p in patches.values():
            records = [
                a
                for a in approvals
                if a.get("patch_hash") == p["patch_hash"] and a.get("span") == p["span"]
            ]
            if any(a.get("decision") == "reject" for a in records):
                raise KGECError("Rejected patch cannot be committed")
            auth = {
                a["reviewer"].strip().casefold()
                for a in records
                if a.get("role") == "author"
                and (not p.get("writing") or a["reviewer"] == p["writing"]["author_id"])
                and a.get("decision") == "approve"
                and a.get("reviewer")
            }
            tech = {
                a["reviewer"].strip().casefold()
                for a in records
                if a.get("role") == "technical"
                and a.get("decision") == "approve"
                and a.get("reviewer")
            }
            if not any(a != t for a in auth for t in tech):
                raise KGECError(
                    "Separate author and technical approvals required for every patch"
                )
        if "preview" in Path(output).name.lower():
            raise KGECError("Do not label approved output as preview")
    else:
        if "preview" not in Path(output).name.lower():
            raise KGECError("Unapproved output filename must contain preview")
    # Render only the exact bytes whose digest was verified, even if the file changes.
    snapshot = Path(source).read_bytes()
    if digest(snapshot) != g.raw["source_sha256"]:
        raise KGECError("Source changed before rendering")
    if plan_doc.get("outline"):
        from .reconstruct import render

        result = render(plan_doc, output)
    else:
        result = (
            pdf_output(snapshot, output, g.spans, patches, font_dir)
            if Path(source).suffix.lower() == ".pdf"
            else text_output(snapshot, output, g.spans, patches)
        )
    result.update(
        {
            "status": "UNAPPROVED_PREVIEW" if preview else "REVIEW_APPROVED",
            "review_identity": "self_attested",
            "source_sha256": g.raw["source_sha256"],
            "graph_sha256": g.hash,
            "patches": len(patches),
            "semantic_equivalence": "Not formally proven; independent author and specialist review required.",
            "technical_review": {
                "status": assessment["status"],
                "reviews_hash": assessment["reviews_hash"],
                "assessment_hash": fingerprint(assessment),
            },
            "plan_hash": fingerprint(plan_doc),
            "created": now(),
        }
    )
    if "assembly_hash" in plan_doc:
        from .assembly import audit

        result["assembly"] = audit(g, plan_doc, approvals, assessment)
    return result
