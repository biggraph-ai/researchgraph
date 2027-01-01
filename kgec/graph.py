"""Graph indexes, source binding and bounded mandatory context retrieval."""

from __future__ import annotations

import re
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from typing import get_args

from .research import materialize
from .schemas import Annotations, Approval, GraphData, Relation, Suggestions, check
from .util import KGECError, digest, fingerprint, load, now

MANDATORY = set(get_args(Relation))
EXTENSIONS = {
    "CONCERNS": ("source_block", "concept"),
    "USES_MOVE": ("source_block", "move"),
    "GROUNDED_IN": ("concept", "source_block"),
    "OBSERVED_IN": ("move", "source_block"),
    "REVISES": ("revision", "source_block"),
    "CONTEXT_FROM": ("revision", "source_block"),
}


class Graph:
    def __init__(self, raw):
        raw = deepcopy(check(GraphData, raw))
        self.raw = raw
        self.nodes = {n["id"]: n for n in raw["nodes"]}
        if len(self.nodes) != len(raw["nodes"]):
            raise KGECError("Duplicate node ID")
        self.out = defaultdict(list)
        self.inc = defaultdict(list)
        for edge in raw["edges"]:
            a, b = edge["from"], edge["to"]
            if a not in self.nodes or b not in self.nodes:
                raise KGECError("Dangling graph edge")
            self.out[a].append(edge)
            self.inc[b].append(edge)
        blocks = self.spans
        if not blocks:
            raise KGECError("Empty block inventory")
        items = []
        is_pdf = "bbox" in blocks[0]
        last_end = 0
        for index, n in enumerate(blocks):
            if n["id"] != f"b:{n['page']:02d}:{n['block']:02d}":
                raise KGECError("Block identifier mismatch")
            fields = ["id", "page", "block", "text"]
            if is_pdf:
                if not n.get("bbox"):
                    raise KGECError("Missing PDF rectangle")
                x, y, u, v = n["bbox"]
                if x >= u or y >= v:
                    raise KGECError("Invalid PDF rectangle")
                fields.append("bbox")
            else:
                if n.get("start") is None or n.get("end") != n["start"] + len(
                    n["text"]
                ):
                    raise KGECError("Invalid text offsets")
                if n["page"] != 1 or n["block"] != index or n["start"] < last_end:
                    raise KGECError("Invalid text block order or overlap")
                last_end = n["end"]
                fields.extend(["start", "end"])
            items.append({k: n[k] for k in fields})
        expected = build(raw["source_sha256"], items, raw["review"])
        core = {
            n["id"]: n
            for n in raw["nodes"]
            if n["type"] not in {"concept", "move", "revision"}
            or n["id"].startswith("concept:")
        }
        if core != {n["id"]: n for n in expected["nodes"]}:
            raise KGECError("Graph differs from reviewed source blocks")
        edges = set()
        for e in raw["edges"]:
            key = (e["from"], e["type"], e["to"])
            if key in edges or key[0] == key[2]:
                raise KGECError("Duplicate or self edge")
            edges.add(key)
            if (
                e["type"] in EXTENSIONS
                and (self.nodes[key[0]]["type"], self.nodes[key[2]]["type"])
                != EXTENSIONS[e["type"]]
            ):
                raise KGECError("Invalid relationship endpoints")
        if {e for e in edges if e[1] not in EXTENSIONS} != {
            (e["from"], e["type"], e["to"]) for e in expected["edges"]
        }:
            raise KGECError("Missing or unauthorized graph relationships")
        self.hash = fingerprint(raw)

    @classmethod
    def read(cls, path):
        return cls(load(path))

    @property
    def spans(self):
        return sorted(
            (n for n in self.nodes.values() if n["type"] == "source_block"),
            key=lambda n: (n.get("page", 0), n.get("block", 0)),
        )

    @property
    def eligible(self):
        return [
            n
            for n in self.spans
            if n.get("policy") == "EDIT_CANDIDATE" and not n.get("protected", False)
        ]

    def obligations(self, s):
        return sorted(
            [
                self.nodes[e["from"]]
                for e in self.inc[s]
                if e["type"] == "EXTRACTED_FROM"
                and self.nodes[e["from"]]["type"] == "claim_obligation"
            ],
            key=lambda n: n["id"],
        )

    def editing_context(self, s, max_chars=140000):
        ctx = self.context(s, max_chars)
        if any(e["type"] == "CONTRADICTS" for e in ctx["edges"]):
            raise KGECError("Conflicting reviewed claims require independent review")
        return ctx

    def closure(self, roots):
        """All mandatory incoming and outgoing dependencies, without document order."""
        selected = set(roots)
        if not selected or not selected.issubset(self.nodes):
            raise KGECError("Unknown or empty dependency roots")
        pending = list(selected)
        while pending:
            current = pending.pop()
            for e in self.out[current] + self.inc[current]:
                if e["type"] in {"PART_OF", "PRECEDES"}:
                    continue
                other = e["to"] if e["from"] == current else e["from"]
                if other not in selected:
                    selected.add(other)
                    pending.append(other)
        return selected

    def context(self, s, max_chars=140000):
        selected = self.closure([s])
        ns = [self.nodes[k] for k in sorted(selected)]
        relations = sorted(
            [
                e
                for e in self.raw["edges"]
                if e["from"] in selected and e["to"] in selected
            ],
            key=fingerprint,
        )
        ctx = {
            "span": s,
            "source_version": self.raw["source_sha256"],
            "nodes": ns,
            "edges": relations,
        }
        if len(str(ctx)) > max_chars:
            raise KGECError(
                "Required graph context exceeds budget; no silent truncation"
            )
        ctx["fingerprint"] = fingerprint(ctx)
        return ctx


def source_spans(path):
    p = Path(path)
    data = p.read_bytes()
    h = digest(data)
    items = []
    if p.suffix.lower() == ".pdf":
        import fitz

        with fitz.open(stream=data, filetype="pdf") as doc:
            for page in doc:
                for j, b in enumerate(page.get_text("blocks")):
                    if b[6] != 0:
                        continue
                    items.append(
                        {
                            "id": f"b:{page.number + 1:02d}:{j:02d}",
                            "page": page.number + 1,
                            "block": j,
                            "bbox": list(b[:4]),
                            "text": b[4],
                        }
                    )
    elif p.suffix.lower() in {".txt", ".md"}:
        t = data.decode("utf-8")
        for j, m in enumerate(re.finditer(r"\S[\s\S]*?(?=\n\s*\n|\Z)", t)):
            items.append(
                {
                    "id": f"b:01:{j:02d}",
                    "page": 1,
                    "block": j,
                    "start": m.start(),
                    "end": m.end(),
                    "text": m.group(),
                }
            )
    else:
        raise KGECError("Only PDF, UTF-8 TXT and Markdown are supported")
    return h, items


def verify_source(g, path):
    if fingerprint(g.raw) != g.hash or g.nodes != {n["id"]: n for n in g.raw["nodes"]}:
        raise KGECError("Graph changed in memory")
    for index, key in ((g.out, "from"), (g.inc, "to")):
        expected = defaultdict(list)
        for edge in g.raw["edges"]:
            expected[edge[key]].append(edge)
        if expected != {k: v for k, v in index.items() if v}:
            raise KGECError("Graph index changed")
    h, items = source_spans(path)
    if h != g.raw["source_sha256"]:
        raise KGECError("Source version mismatch")
    actual = {n["id"]: n for n in items}
    if set(actual) != {n["id"] for n in g.spans}:
        raise KGECError("Source block inventory mismatch")
    for n in g.spans:
        a = actual[n["id"]]
        if (
            a["text"] != n["text"]
            or a.get("bbox") != n.get("bbox")
            or any(a.get(k) != n.get(k) for k in ("start", "end", "page", "block"))
        ):
            raise KGECError("Source span mismatch: " + n["id"])
    return actual


def is_formal(text):
    s = text.strip()
    return bool(
        re.match(
            r"(?i)(references\b|acknowledg[e]?ments\b|table\s+\d|fig(?:ure)?[.]?\s+\d|listing\s+\d|theorem\s+\d|proposition\s+\d|proof\b|[WA]\d\b|#|\x60\x60\x60)",
            s,
        )
        or re.search(r"[∑∫∀∃≤≥]|\\begin\{|\\end\{|\\cite\{|\x60\x60\x60", s)
    )


def ingest(path, annotations=None):
    h, items = source_spans(path)
    if not items:
        raise KGECError("No selectable text found")
    return Graph(build(h, items, annotations))


def review_annotations(path, draft, reviewer):
    h = digest(Path(path).read_bytes())
    if isinstance(draft, dict) and "status" in draft:
        check(Suggestions, draft)
        if draft["source_sha256"] != h:
            raise KGECError("Stale suggestions")
        draft = draft["annotations"]
    check(Annotations, draft)
    if not draft:
        raise KGECError("No annotations selected")
    result = {
        "version": "KGEC-annotations-3.2",
        "status": "approved",
        "source_sha256": h,
        "annotations": draft,
        "timestamp": now(),
        "reviewer": reviewer,
    }
    result["review_hash"] = fingerprint(result)
    ingest(path, result)
    return result


def build(h, items, review):
    annotations = {}
    if review is not None:
        check(Approval, review)
        if (
            review["source_sha256"] != h
            or fingerprint({k: v for k, v in review.items() if k != "review_hash"})
            != review["review_hash"]
        ):
            raise KGECError("Stale or altered annotation approval")
        annotations = review["annotations"]
        if not annotations:
            raise KGECError("Empty approval")
    nodes = [{"id": "doc:original", "type": "document", "sha256": h}]
    edges = []
    byid = {i["id"]: i for i in items}
    if set(annotations) - set(byid):
        raise KGECError("Annotation references unknown span")
    prev = None
    refs = False
    for i in items:
        nid = i["id"]
        text = i["text"]
        if re.match(r"(?i)^references\s*$", text.strip()):
            refs = True
        formal = refs or is_formal(text)
        a = annotations.get(nid, {})
        if a and formal:
            raise KGECError("Cannot annotate structurally protected span: " + nid)
        claims = a.get("claims", [])
        if a and not claims:
            raise KGECError("Editable span must have explicit claim obligations")
        n = {
            **i,
            "type": "source_block",
            "sha256": digest(text),
            "policy": "EDIT_CANDIDATE" if a else "KEEP",
            "protected": formal or not a,
            "role": a.get("role", "unknown"),
        }
        nodes.append(n)
        edges.append({"from": nid, "to": "doc:original", "type": "PART_OF"})
        if prev:
            edges.append({"from": prev, "to": nid, "type": "PRECEDES"})
        prev = nid
        for j, c in enumerate(claims):
            c = {"assertion": c} if isinstance(c, str) else c
            if not c.get("assertion"):
                raise KGECError("Empty claim")
            if c.get("quote") and c["quote"] not in text:
                raise KGECError("Claim quote is not in source")
            cid = f"claim:{nid}:{j}"
            nodes.append(
                {
                    **c,
                    "id": cid,
                    "type": "claim_obligation",
                    "annotation_status": "approved",
                    "review_hash": fingerprint([h, nid, a, review["reviewer"]]),
                }
            )
            edges.append({"from": cid, "to": nid, "type": "EXTRACTED_FROM"})
        for link in a.get("links", []):
            if link["type"] not in MANDATORY or link["to"] not in byid:
                raise KGECError("Invalid annotation evidence link")
            edges.append({"from": nid, "to": link["to"], "type": link["type"]})
    materialize(items, annotations, nodes, edges)
    return {
        "schema": "KGEC-3.2",
        "review": review,
        "source_sha256": h,
        "nodes": nodes,
        "edges": edges,
    }
