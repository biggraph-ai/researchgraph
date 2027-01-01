"""Independent, offline, claim-by-claim technical review of exact patches."""

import re
from collections import Counter
from copy import deepcopy

from .schemas import TechnicalReport, check, check_reviews
from .science import SENTENCE
from .util import KGECError, fingerprint, normalize, now

# Compare lexical cues, leaving interpretation and disposition to the specialist.
CUES = {
    "negation": (
        r"no|not|never|without|neither|nor|cannot|\w+n['’]t",
        "Did the polarity of any claim change?",
    ),
    "modality": (
        r"may|might|could|possibly|perhaps|likely|suggests?|appears?|must|will|proves?|demonstrates?",
        "Does the wording preserve the strength of the evidence?",
    ),
    "causality": (
        r"caus\w*|leads? to|results? in|due to|because|associated|correlat\w*",
        "Does the evidence support the causal or associative wording?",
    ),
    "condition": (
        r"under (?:[\w-]+ ){0,4}conditions?|under|during|provided that|when|if|unless",
        "Were the conditions and limitations of the finding preserved?",
    ),
    "scope": (
        r"all|any|every|always|only|some|most|none|unless|except|limited|exclusively",
        "Are the population, exclusions and scope unchanged?",
    ),
    "significance": (
        r"significant(?:ly)?|statistically|noninferior\w*|equivalent|superior|inferior",
        "Is the statistical interpretation justified?",
    ),
    "direction": (
        r"higher|lower|fewer|more|less|better|worse|increas\w*|decreas\w*|improv\w*|reduc\w*",
        "Verify the direction and baseline of the comparison.",
    ),
}


def identity(label):
    return " ".join(normalize(label).casefold().split())


def _finding(code, question, before=(), after=()):
    return {
        "code": code,
        "question": question,
        "before": list(before),
        "after": list(after),
    }


def semantic_findings(source, candidate):
    result = []
    for code, (pattern, question) in CUES.items():
        regex = re.compile(r"\b(?:" + pattern + r")\b")
        before, after = [
            regex.findall(normalize(t).casefold()) for t in (source, candidate)
        ]
        if code == "modality":
            # Group equivalent tentative markers for a count-based screen.
            def strength(words):
                return Counter(
                    "tentative" if w in {"may", "might", "could"} else w for w in words
                )

            changed = strength(before) != strength(after)
        else:
            changed = Counter(before) != Counter(after)
        if changed:
            result.append(_finding(code, question, before, after))
    a, b = [len(SENTENCE.findall(t)) for t in (source, candidate)]
    if a != b:
        result.append(
            _finding(
                "added_sentence" if b > a else "removed_sentence",
                "Check for added assertions or lost qualifications.",
                [str(a)],
                [str(b)],
            )
        )
    return result


def _case(g, patch, limit):
    span = patch["span"]
    if "outline_context" in patch:
        source = patch["outline_context"]["source"]
        dependencies = patch["outline_context"]["dependencies"]
    else:
        source = g.nodes[span]["text"]
        ctx = g.editing_context(span, limit)
        dependencies = {
            n["id"]: n["text"]
            for n in ctx["nodes"]
            if n["type"] == "source_block" and n["id"] != span
        }
    flags = semantic_findings(source, patch["text"])
    claims = []
    for cid in patch["obligations"]:
        links = [
            g.nodes[e["to"]]
            for e in g.out[cid]
            if e["type"] in {"SUPPORTED_BY", "CITES"}
        ]
        evidence = sorted(
            [n for n in links if n["type"] == "evidence"], key=lambda n: n["id"]
        )
        citations = sorted(
            [n for n in links if n["type"] == "citation"], key=lambda n: n["id"]
        )
        findings = list(flags)
        if not evidence:
            findings.append(
                _finding(
                    "source_only",
                    "No direct evidence is linked. Can you confirm fidelity to the source alone?",
                )
            )
        claims.append(
            {
                "obligation": g.nodes[cid],
                "evidence": evidence,
                "citations": citations,
                "findings": findings,
                "status": "PENDING",
            }
        )
    case = {
        "span": span,
        "patch_hash": patch["patch_hash"],
        "source": source,
        "candidate": patch["text"],
        "claims": claims,
        "dependencies": dependencies,
    }
    return {
        **case,
        "assessment_hash": fingerprint(case),
        "history": [],
        "status": "PENDING",
    }


def _status(statuses):
    return next(
        s for s in ("REJECTED", "UNCERTAIN", "PENDING", "APPROVED") if s in statuses
    )


def _apply(case, row, authors):
    history = case["history"]
    last = history[-1] if history else None
    if case["status"] == "REJECTED":
        raise KGECError("Rejected patch requires a new revision")
    if not identity(row["reviewer"]) or identity(row["reviewer"]) in authors:
        raise KGECError("Independent technical reviewer required")
    if last and last["reviewer"] != row["reviewer"]:
        raise KGECError("Different reviewer on an assigned patch")
    if (
        row["assessment_hash"] != case["assessment_hash"]
        or row["previous_hash"] != (last["record_hash"] if last else None)
        or row["record_hash"]
        != fingerprint({k: v for k, v in row.items() if k != "record_hash"})
    ):
        raise KGECError("Stale or altered technical history")
    target = next(
        (c for c in case["claims"] if c["obligation"]["id"] == row["claim"]), None
    )
    if not target:
        raise KGECError("Claim is outside the patch")
    if row["quote"] is not None and (
        row["quote"] not in case["candidate"]
        or case["candidate"].find(row["quote"]) != case["candidate"].rfind(row["quote"])
    ):
        raise KGECError("Quote must identify one exact candidate passage")
    approving = row["decision"] == "approve"
    if approving and not row["quote"]:
        raise KGECError("Quote the candidate wording supporting this claim")
    for field, expected in (
        ("evidence", {n["id"] for n in target["evidence"]}),
        ("acknowledge", {f["code"] for f in target["findings"]}),
    ):
        values = set(row[field])
        if (
            len(values) != len(row[field])
            or not values <= expected
            or (approving and values != expected)
        ):
            raise KGECError(
                "Verify the exact " + field + " entries in technical inspect"
            )
    target["status"] = {
        "reject": "REJECTED",
        "approve": "APPROVED",
        "uncertain": "UNCERTAIN",
    }[row["decision"]]
    history.append(row)
    case["status"] = _status({c["status"] for c in case["claims"]})


def replay(g, patches, rows, limit=140000):
    """Reconstruct every review state against compiler-validated patches."""
    check_reviews(rows)
    cases = {sid: _case(g, p, limit) for sid, p in patches.items()}
    authors = {identity(r["reviewer"]) for r in rows if r["role"] == "author"}
    authors.update(
        identity(p["voice_measure"]["author_id"])
        for p in patches.values()
        if p["voice_measure"].get("author_id")
    )
    for row in rows:
        case = cases.get(row["span"])
        if not case or case["patch_hash"] != row["patch_hash"]:
            raise KGECError("Review references a stale or unrelated patch")
        if row["version"] == "KGEC-technical-3.7":
            _apply(case, row, authors)
        elif row["role"] == "technical" and row["decision"] == "approve":
            raise KGECError("Use technical decide for claim-level approval")
    for row in rows:
        if row["decision"] == "reject":
            cases[row["span"]]["status"] = "REJECTED"
    report = {
        "schema": "KGEC-technical-report-3.7",
        "source_sha256": g.raw["source_sha256"],
        "reviews_hash": fingerprint(rows),
        "patches": list(cases.values()),
        "status": _status({c["status"] for c in cases.values()})
        if cases
        else "NO_PATCHES",
    }
    return deepcopy(check(TechnicalReport, report))


def assess(g, source, plan, rows=None, *, max_chars=140000):
    from .compiler import validate_plan

    return replay(
        g,
        validate_plan(g, source, plan, max_chars=max_chars),
        [] if rows is None else rows,
        max_chars,
    )


def decide(
    g,
    source,
    plan,
    rows,
    *,
    span,
    claim,
    reviewer,
    decision,
    reason,
    quote=None,
    evidence=(),
    acknowledge=(),
    max_chars=140000,
):
    from .compiler import validate_plan

    patches = validate_plan(g, source, plan, max_chars=max_chars)
    report = replay(g, patches, rows, max_chars)
    case = next((c for c in report["patches"] if c["span"] == span), None)
    if not case or case["status"] == "REJECTED":
        raise KGECError("Select a pending or reviewed patch")
    history = case["history"]
    row = {
        "version": "KGEC-technical-3.7",
        "role": "technical",
        "patch_hash": case["patch_hash"],
        "span": span,
        "claim": claim,
        "reviewer": reviewer,
        "decision": decision,
        "reason": reason,
        "quote": quote,
        "evidence": list(evidence),
        "acknowledge": list(acknowledge),
        "timestamp": now(),
        "previous_hash": history[-1]["record_hash"] if history else None,
        "assessment_hash": case["assessment_hash"],
    }
    row["record_hash"] = fingerprint(row)
    result = [*rows, row]
    replay(g, patches, result, max_chars)
    return result


def brief(report):
    """Render untrusted prose and reviewer notes only in literal blocks."""
    check(TechnicalReport, report)
    lines = [
        "# Independent technical review",
        "",
        f"Technical status · {report['status']}",
        "",
        "Check each claim against the cited evidence. Look for new claims, missing qualifications and changes in meaning even when no automatic question appears. Author approval is separate.",
        "",
    ]

    def block(label, text):
        lines.extend(
            [
                "**" + label + "**",
                "",
                "\n".join("    " + part for part in text.splitlines()),
                "",
            ]
        )

    for case in report["patches"]:
        lines.extend([f"## {case['span']} · {case['status']}", ""])
        block("Source", case["source"])
        block("Candidate", case["candidate"])
        for i, c in enumerate(case["claims"], 1):
            lines.extend([f"### Claim {i} · {c['status']}", ""])
            claim = c["obligation"]
            block("Claim ID and assertion", claim["id"] + "\n" + claim["assertion"])
            for field, label in (
                ("must_contain", "Required wording"),
                ("must_not_contain", "Excluded wording"),
            ):
                if claim.get(field):
                    block(label, "\n".join(claim[field]))
            for node in c["evidence"] + c["citations"]:
                a = node["anchor"]
                block(
                    node["type"].capitalize(),
                    f"{node['id']} · {a['span']} · characters {a['start']}–{a['end']}\n{node['text']}",
                )
            for finding in c["findings"]:
                detail = finding["code"] + " · " + finding["question"]
                if finding["before"] or finding["after"]:
                    detail += "\nSource cues · " + (
                        ", ".join(finding["before"]) or "none"
                    )
                    detail += "\nDraft cues · " + (
                        ", ".join(finding["after"]) or "none"
                    )
                block("Review question", detail)
            for row in case["history"]:
                if row["claim"] != claim["id"]:
                    continue
                detail = [
                    row["decision"].upper()
                    + " · "
                    + row["reviewer"]
                    + " · "
                    + row["timestamp"],
                    row["reason"],
                ]
                if row["quote"]:
                    detail.append("Candidate passage · " + row["quote"])
                if row["acknowledge"]:
                    detail.append("Addressed · " + ", ".join(row["acknowledge"]))
                if row["evidence"]:
                    detail.append("Evidence · " + ", ".join(row["evidence"]))
                block("Decision history", "\n".join(detail))
        for sid, text in case["dependencies"].items():
            block("Related source block", sid + "\n" + text)
        block("Patch SHA-256", case["patch_hash"])
    block("Review history SHA-256", report["reviews_hash"])
    return "\n".join(lines)
