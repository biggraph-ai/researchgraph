"""Deterministic paragraph snapshots. Never grant editing or compilation approval."""

import html
import re
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter

from .graph import verify_source
from .ingestion.locks import flat, literals
from .schemas import Outline, ParaSubgraph, check
from .util import ContextBudget, KGECError, canonical, fingerprint


def _neighbor(rows, index):
    if not 0 <= index < len(rows):
        return None
    return {k: rows[index][k] for k in ("id", "role", "objective")}


def _outline(g, pid, outline):
    check(Outline, outline)
    if outline["source_sha256"] != g.raw["source_sha256"]:
        raise KGECError("Outline references another source")
    rows = outline["paragraphs"]
    entries = {row["id"]: row for row in rows}
    if len(entries) != len(rows) or pid not in entries:
        raise KGECError("Missing or duplicate paragraph ID")
    dag = {}
    for row in rows:
        deps = row.get("depends_on", [])
        claims = row["claims"]
        if len(set(deps)) != len(deps) or not set(deps) <= entries.keys():
            raise KGECError("Unknown or duplicate paragraph dependency")
        if len(set(claims)) != len(claims) or any(
            g.nodes.get(k, {}).get("type") != "claim_obligation" for k in claims
        ):
            raise KGECError("Expected unique, reviewed claim IDs")
        for cid in claims:
            claim = g.nodes[cid]
            owner = next(
                g.nodes[e["to"]] for e in g.out[cid] if e["type"] == "EXTRACTED_FROM"
            )
            wording = flat(claim.get("quote") or claim["assertion"])
            if owner["format"] in {"tex", "md"} and any(
                x in wording for x in literals(owner)
            ):
                raise KGECError(
                    "Outlines cannot use claims with inline citations, math or formatting yet"
                )
        dag[row["id"]] = deps
    try:
        order = list(TopologicalSorter(dag).static_order())
    except CycleError:
        raise KGECError("Circular paragraph prerequisites") from None
    needed = {pid}
    for key in reversed(order):
        if key in needed:
            needed.update(dag[key])
    index = list(entries).index(pid)
    row = entries[pid]
    return {
        "mode": "outline",
        "paragraph_id": pid,
        "span": None,
        "section": row["section"],
        "objective": row["objective"],
        "role": row["role"],
        "claims": row["claims"],
        "preferences": row.get("preferences", []),
        "depends_on": dag[pid],
        "dependencies": [entries[k] for k in order if k != pid and k in needed],
        "previous": _neighbor(rows, index - 1),
        "following": _neighbor(rows, index + 1),
    }


def _manuscript(g, pid, objective, preferences):
    paras = {
        n["anchor"]["span"]: n for n in g.nodes.values() if n["type"] == "paragraph"
    }
    node = g.nodes.get(pid, {})
    sid = node["anchor"]["span"] if node.get("type") == "paragraph" else pid
    if sid not in paras or g.nodes[sid].get("policy") != "EDIT_CANDIDATE":
        raise KGECError("Select a reviewed, editable paragraph")
    para = paras[sid]
    section = next(
        (
            g.nodes[e["to"]]["text"]
            for e in g.out[para["id"]]
            if g.nodes[e["to"]]["type"] == "section"
        ),
        "Document",
    )
    rows = [
        {"id": b["id"], "role": b["role"], "objective": b["text"]}
        for b in g.spans
        if b["text"].strip()
    ]
    i = next(i for i, r in enumerate(rows) if r["id"] == sid)
    return {
        "mode": "manuscript",
        "paragraph_id": para["id"],
        "span": sid,
        "section": section,
        "objective": objective
        if objective is not None
        else "Explain the reviewed claims and retain their qualifications.",
        "role": g.nodes[sid]["role"],
        "claims": [c["id"] for c in g.obligations(sid)],
        "preferences": preferences if preferences is not None else [],
        "previous": _neighbor(rows, i - 1),
        "following": _neighbor(rows, i + 1),
        "dependencies": [],
        "depends_on": sorted(e["to"] for e in g.out[sid] if e["type"] == "DEPENDS_ON"),
    }


def _snapshot(g, pid, outline, objective, preferences, max_chars):
    if outline is not None:
        if objective is not None or preferences is not None:
            raise KGECError("Specify objectives and preferences inside the outline")
        data = _outline(g, pid, outline)
    else:
        data = _manuscript(g, pid, objective, preferences)
    required = set(data["claims"])
    for dep in data["dependencies"]:
        required.update(dep["claims"])
    # A source DEPENDS_ON link explicitly requires its target's reviewed claims.
    # In contrast shared concepts can add context without adding writing obligations.
    stack = [
        e["to"] for cid in required for e in g.out[cid] if e["type"] == "EXTRACTED_FROM"
    ]
    visited = set()
    while stack:
        sid = stack.pop()
        if sid in visited:
            continue
        visited.add(sid)
        for edge in g.out[sid]:
            if edge["type"] == "DEPENDS_ON":
                target = edge["to"]
                required.update(c["id"] for c in g.obligations(target))
                stack.append(target)
    data["prerequisite_claims"] = sorted(required - set(data["claims"]))
    ids = g.closure(required)
    # Include structural anchors locally, without traversing PART_OF to other sections.
    # Evidence quoted by unrelated claims stays out. Its block already holds the text.
    for node in g.nodes.values():
        if node["type"] != "evidence" and node.get("anchor", {}).get("span") in ids:
            ids.add(node["id"])
    nodes = [g.nodes[k] for k in sorted(ids)]
    edges = sorted(
        (e for e in g.raw["edges"] if e["from"] in ids and e["to"] in ids),
        key=fingerprint,
    )
    conflicts = [e for e in edges if e["type"] == "CONTRADICTS"]
    missing = sorted(
        c
        for c in required
        if not any(
            e["type"] == "SUPPORTED_BY" and g.nodes[e["to"]]["type"] == "evidence"
            for e in g.out[c]
        )
    )
    data.update(
        schema="KGEC-paragraph-3.4",
        source_sha256=g.raw["source_sha256"],
        nodes=nodes,
        edges=edges,
        conflicts=conflicts,
        missing_evidence=missing,
        status="REVIEW_REQUIRED" if missing or conflicts else "READY_TO_DRAFT",
    )
    if max_chars is not None and len(canonical(data)) > max_chars:
        raise ContextBudget(
            "Paragraph context exceeds budget. No dependencies were truncated."
        )
    return deepcopy(data)


def build(
    g,
    source,
    paragraph,
    *,
    outline=None,
    previous=None,
    objective=None,
    preferences=None,
    max_chars=140000,
):
    verify_source(g, source)
    if previous is not None:
        inspect(previous)
        if outline is None:
            if objective is None:
                objective = previous["objective"]
            if preferences is None:
                preferences = previous["preferences"]
    data = _snapshot(g, paragraph, outline, objective, preferences, max_chars)
    history = []
    if previous is not None:
        if any(
            previous[k] != data[k] for k in ("mode", "paragraph_id", "source_sha256")
        ):
            raise KGECError("Revision belongs to a different source or paragraph")
        history = [*previous["history"], previous["version_hash"]]
    return versioned(data, history)


def versioned(data, history):
    data.update(
        dependency_hash=fingerprint(data), history=history, revision=len(history) + 1
    )
    data["version_hash"] = fingerprint(data)
    return check(ParaSubgraph, data)


def inspect(snapshot):
    """Offline consistency only. Currentness requires validate()."""
    check(ParaSubgraph, snapshot)
    p = snapshot
    if (
        fingerprint({k: v for k, v in p.items() if k != "version_hash"})
        != p["version_hash"]
    ):
        raise KGECError("Paragraph version hash mismatch")
    old = p["history"]
    if len(old) + 1 != p["revision"] or len(set(old)) != len(old):
        raise KGECError("Invalid revision history")
    body = {
        k: v
        for k, v in p.items()
        if k not in {"version_hash", "history", "revision", "dependency_hash"}
    }
    if fingerprint(body) != p["dependency_hash"]:
        raise KGECError("Paragraph dependency hash mismatch")
    return {
        k: p[k]
        for k in (
            "paragraph_id",
            "mode",
            "role",
            "objective",
            "section",
            "revision",
            "status",
            "claims",
            "prerequisite_claims",
            "preferences",
            "depends_on",
            "conflicts",
            "missing_evidence",
            "version_hash",
        )
    }


def _current(g, p, outline, max_chars):
    if p["source_sha256"] != g.raw["source_sha256"]:
        raise KGECError("Stale source")
    if p["mode"] == "outline":
        if outline is None:
            raise KGECError("Validation requires the current outline")
        expected = _snapshot(g, p["paragraph_id"], outline, None, None, max_chars)
    else:
        expected = _snapshot(
            g, p["paragraph_id"], None, p["objective"], p["preferences"], max_chars
        )
    if fingerprint(expected) != p["dependency_hash"]:
        raise KGECError("Stale paragraph dependencies. Rebuild before drafting.")


def validate(g, source, p, *, outline=None, max_chars=140000):
    verify_source(g, source)
    return validate_snapshot(g, p, outline=outline, max_chars=max_chars)


def validate_snapshot(g, p, *, outline=None, max_chars=140000):
    """Check a snapshot against a graph whose source was already verified."""
    inspect(p)
    _current(g, p, outline, max_chars)
    if p["status"] != "READY_TO_DRAFT":
        raise KGECError(
            "Resolve missing evidence or conflicting claims before drafting"
        )
    return True


def impact(g, source, snapshots, *, outline=None, max_chars=140000):
    verify_source(g, source)
    results = []
    for p in snapshots:
        inspect(p)
        try:
            _current(g, p, outline, max_chars)
        except KGECError as exc:
            status = "INVALIDATED"
            reason = str(exc)
        else:
            status = p["status"]
            reason = None
        results.append(
            {
                "paragraph_id": p["paragraph_id"],
                "version_hash": p["version_hash"],
                "status": status,
                "reason": reason,
            }
        )
    return results


def brief(
    g, source, p, *, outline=None, max_chars=140000, profile=None, exclude_document=None
):
    """Render only revalidated inputs. Escape untrusted prose for Markdown."""
    validate(g, source, p, outline=outline, max_chars=max_chars)
    lines = []

    def safe(value):
        escaped = html.escape(" ".join(str(value).split()), quote=False)
        return re.sub(r"([\\`*_\[\]<>|~])", r"\\\1", escaped)

    def item(title, value):
        lines.append(f"- **{title}** · {safe(value)}")

    def heading(text):
        lines.extend(["", "## " + text, ""])

    def anchor(node):
        a = node["anchor"]
        return f"{a['span']} · characters {a['start']}–{a['end']}"

    lines.extend(["# Paragraph writing brief", "", safe(p["objective"]), ""])
    item("Paragraph", f"{p['paragraph_id']} · revision {p['revision']}")
    item("Section", p["section"].lstrip("# "))
    item("Role", p["role"])
    for value in p["preferences"]:
        item("Author preference", value)
    if p["previous"] or p["following"] or p["span"] or p["dependencies"]:
        heading("Continuity")

    def neighbor(key, label):
        row = p[key]
        if row:
            item(
                label + (" intent" if p["mode"] == "outline" else " block"),
                f"{row['id']} · {row['objective']}",
            )

    neighbor("previous", "Previous")
    if p["span"]:
        item("Current paragraph", g.nodes[p["span"]]["text"])
        for literal in literals(g.nodes[p["span"]]):
            item("Keep exactly as written, in this order", literal)
    neighbor("following", "Following")
    if p["depends_on"]:
        item("Direct dependencies", ", ".join(p["depends_on"]))
    for dep in p["dependencies"]:
        if any(
            row and row["id"] == dep["id"] for row in (p["previous"], p["following"])
        ):
            continue
        item(
            "Prerequisite",
            f"{dep['id']} · {dep['objective']} · {', '.join(dep['claims'])}",
        )

    shown = {
        n["anchor"]["span"]
        for n in p["nodes"]
        if n["type"] in {"table", "figure", "equation"}
        and g.nodes[n["anchor"]["span"]]["text"] == n["text"]
    }
    for title, ids in (
        ("Required claims", p["claims"]),
        ("Prerequisites for context", p["prerequisite_claims"]),
    ):
        if not ids:
            continue
        heading(title)
        for index, cid in enumerate(ids, 1):
            claim = g.nodes[cid]
            owner = next(e["to"] for e in g.out[cid] if e["type"] == "EXTRACTED_FROM")
            lines.extend([f"### {index}. {safe(claim['assertion'])}", ""])
            item("Source", f"{owner} · {cid}")
            wording = claim.get("quote") or g.nodes[owner]["text"]
            if wording == g.nodes[owner]["text"]:
                shown.add(owner)
            if wording != claim["assertion"]:
                item("Source wording", wording)
            if fact := claim.get("fact"):
                item(
                    "Measurement",
                    f"{fact['subject']} · {fact['predicate']} · {fact['value']} {fact['unit']}",
                )
                if fact.get("comparator"):
                    item(
                        "Comparison",
                        f"{fact['direction']} {fact.get('metric', '')} than {fact['comparator']}",
                    )
                if fact.get("condition"):
                    item("Condition", fact["condition"])
            for field, label in (
                ("must_contain", "Keep verbatim"),
                ("must_not_contain", "Exclude"),
            ):
                for phrase in claim.get(field, []):
                    item(label, phrase)
            for edge in g.out[cid]:
                if edge["type"] in {"SUPPORTED_BY", "CITES"}:
                    node = g.nodes[edge["to"]]
                    shown.add(node["id"])
                    item(
                        "Evidence" if node["type"] == "evidence" else "Citation",
                        f"{node['text']} · {anchor(node)}",
                    )
            if index < len(ids):
                lines.append("")
    heading("Preservation checklist")
    lines.extend(
        [
            "- Maintain all quantities, units, comparisons, conditions and citations.",
            "- Keep protected expressions intact. Add no unsupported claims.",
            "- Obtain independent author and technical review before compilation.",
        ]
    )
    references_start = len(lines)
    for n in p["nodes"]:
        if n["id"] in shown:
            continue
        if n["type"] in {
            "citation",
            "definition",
            "limitation",
            "hypothesis",
            "experiment",
            "author",
            "table",
            "figure",
            "equation",
            "evidence",
        }:
            item(n["type"].capitalize(), anchor(n) + " · " + n["text"])
        elif n["type"] == "source_block" and n["id"] != p["span"]:
            item("Connected block", n["id"] + " · " + n["text"])
        elif n["type"] in {"concept", "move"}:
            item(n["type"].capitalize(), n["title"])
    for edge in p["edges"]:
        if edge["type"] in {
            "DEPENDS_ON",
            "QUALIFIED_BY",
            "QUALIFIES",
            "DEFINES",
            "TESTS_HYPOTHESIS",
            "EXEMPLIFIED_BY",
        }:
            item("Relationship", f"{edge['from']} {edge['type']} {edge['to']}")
    if len(lines) > references_start:
        lines[references_start:references_start] = ["", "## Connected references", ""]
    if profile:
        from .voice import retrieve

        role = p["role"]
        query = (
            p["objective"]
            + " "
            + " ".join(n["text"] for n in p["nodes"] if n["id"] == p["span"])
        )
        examples = retrieve(profile, role, query, exclude_document=exclude_document)
        heading("Optional author guidance")
        ref = profile["profiles"].get(role, {})
        item("Profile", profile["profile_hash"])
        item("Reference", ref.get("status", "unavailable"))
        for pref in ref.get("approved_preferences", []):
            item("Author preference", pref)
        terms = profile["rules"]["roles"].get(role, {})
        for term in terms.get("preferred", {}):
            item("Preferred term", term)
        for term in terms.get("avoid", []):
            item("Avoid", term)
        for row in examples:
            item("Writing example", row["document_id"] + " · " + row["text"])
    heading("Provenance")
    item("Source SHA-256", p["source_sha256"])
    item("Paragraph SHA-256", p["version_hash"])
    return "\n".join(lines) + "\n"
