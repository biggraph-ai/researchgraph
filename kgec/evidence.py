"""Read-only, deterministic manuscript retrieval and graph diagnostics."""

import math
import re
from collections import Counter, defaultdict
from itertools import combinations

from .graph import ingest, verify_source
from .research import extract, fragment
from .science import CITE, SENTENCE, unique_offset
from .semantics import compare, frame, terms
from .util import KGECError, canonical, fingerprint, normalize

LABEL = re.compile(r"^(?:Table|Figure|Fig\.?)\s+\d+[a-z]?[.:]?\s+", re.IGNORECASE)
IGNORED = re.compile(
    r"^(?:how to cite|CC BY|copyright|references\b)|https?://", re.IGNORECASE
)


def plain(text):
    return " ".join(re.sub(CITE, "", normalize(text)).casefold().split()).rstrip(". ")


def anchor(span, text, quote):
    start = unique_offset(text, quote)
    return {"span": span, "quote": quote, "start": start, "end": start + len(quote)}


class Ranker:
    """One inverted index over unique candidate sentences in the source."""

    def __init__(self, blocks, encoder=None, *, external=False):
        self.encoder = encoder
        self.external = external
        self.docs = []
        self.postings = defaultdict(list)
        sizes = []
        for block in blocks:
            text = block["text"]
            if block["kind"] not in {
                "prose",
                "caption",
                "table",
                "figure",
            } or (not external and IGNORED.search(text)):
                continue
            for match in SENTENCE.finditer(text):
                quote = (
                    match.group() if external else LABEL.sub("", match.group())
                ).strip()
                if (
                    not quote
                    or text.find(quote) != text.rfind(quote)
                    or fragment(text, match.start(), quote)
                ):
                    continue
                tokens = Counter(terms(quote))
                if not tokens:
                    continue
                for token in tokens:
                    self.postings[token].append(len(self.docs))
                sizes.append(tokens.total())
                self.docs.append(
                    (anchor(block["id"], text, quote), tokens, frame(quote))
                )
        self.avg = sum(sizes) / max(1, len(sizes))
        self.idf = {
            k: math.log(1 + (len(sizes) - len(v) + 0.5) / (len(v) + 0.5))
            for k, v in self.postings.items()
        }

        if encoder and self.docs:
            import numpy as np

            self.vectors = np.stack(
                [encoder.encode(row[0]["quote"]) for row in self.docs]
            )

    def rank(self, span, quote, *, exclude=()):
        request = frame(quote)
        query = set(terms(quote))
        qualifiers = set(terms(" ".join(request["conditions"])))
        qualifiers.update(m["unit"].casefold() for m in request["measurements"])
        # A shared condition or unit alone says nothing about the subject.
        content = query - qualifiers
        normalized = plain(quote)
        ids = {i for term in query for i in self.postings.get(term, ())}
        similarity = {}
        if self.encoder and self.docs:
            import numpy as np

            scores = np.einsum("ij,j->i", self.vectors, self.encoder.encode(quote))
            similarity = {i: round(float(s), 6) for i, s in enumerate(scores)}
            ids.update(i for i, s in similarity.items() if s >= 0.5)
        ranked = []
        for i in ids:
            where, tokens, other = self.docs[i]
            if (
                where["span"] == span
                or where["span"] in exclude
                or (not self.external and plain(where["quote"]) == normalized)
            ):
                continue
            overlap = sorted(query.intersection(tokens))
            cites = sorted(set(request["citations"]).intersection(other["citations"]))
            exact = any(m in other["measurements"] for m in request["measurements"])
            lexical = (
                bool(content.intersection(tokens))
                and (len(overlap) >= 2 or exact)
                and (
                    exact or cites or len(overlap) >= 0.2 * min(len(query), len(tokens))
                )
            )
            cosine = similarity.get(i)
            if not lexical and (cosine is None or cosine < 0.5):
                continue
            # BM25, with bounded bonuses for matching citations and exact measurements.
            penalty = 1.2 * (0.25 + 0.75 * tokens.total() / self.avg)
            score = sum(
                self.idf[t] * tokens[t] * 2.2 / (tokens[t] + penalty) for t in overlap
            )
            score += 0.75 * bool(cites) + 1.5 * bool(exact)
            extra = {}
            if cosine is not None:
                extra = {"cosine": cosine, "bm25_adjusted": round(score, 6)}
                score = 0.6 * cosine + 0.4 * (score / (score + 4) if lexical else 0)
            ranked.append(
                {
                    **where,
                    **extra,
                    "concepts": overlap,
                    "citations": cites,
                    "same_measurement": exact,
                    "flags": compare(request, other),
                    "score": round(score, 6),
                    "status": "UNREVIEWED",
                }
            )
        ranked.sort(key=lambda h: (-h["score"], h["span"], h["start"]))
        return ranked


class Index(Ranker):
    def __init__(self, g, encoder=None):
        self.g = g
        super().__init__(g.spans, encoder)

    def search(self, span, quote, limit=3, *, exclude=()):
        if type(limit) is not int or not 1 <= limit <= 10:
            raise KGECError("Choose 1 to 10 candidates")
        if not quote or self.g.nodes.get(span, {}).get("type") != "source_block":
            raise KGECError("Unknown source passage")
        unique_offset(self.g.nodes[span]["text"], quote)
        return self.rank(span, quote, exclude=exclude)[:limit]


def linked(g, claim):
    source = frame(g.nodes[claim].get("quote") or g.nodes[claim]["assertion"])
    return [
        {
            **n["anchor"],
            "quote": n["text"],
            "id": n["id"],
            "flags": compare(source, frame(n["text"])),
        }
        for e in g.out[claim]
        if e["type"] == "SUPPORTED_BY" and (n := g.nodes[e["to"]])["type"] == "evidence"
    ]


def connections(g, claims, focus=None):
    """Derived links live in the report only. Preserve reviewed graph directions."""
    groups = defaultdict(set)
    owners = defaultdict(list)
    edges = []
    for c in claims:
        cid = c["id"]
        owners[(c["span"], c["quote"])].append(cid)
        for edge in g.out.get(cid, []):
            if edge["type"] in ("SUBJECT", "COMPARED_WITH"):
                for target in g.out[edge["to"]]:
                    if target["type"] == "DENOTES":
                        groups["SHARED_CONCEPT", g.nodes[target["to"]]["title"]].add(
                            cid
                        )
        for ev in c["linked"]:
            groups["SHARED_EVIDENCE", ev["id"]].add(cid)
        for key in c["frame"]["citations"]:
            groups["SHARED_CITATION", key].add(cid)
    for (kind, key), ids in sorted(groups.items()):
        if focus is not None and not focus.intersection(ids):
            continue
        pairs = (
            combinations(sorted(ids), 2)
            if focus is None
            else (
                (left, right)
                for left in sorted(ids & focus)
                for right in sorted(ids)
                if right not in focus or left < right
            )
        )
        for left, right in pairs:
            if len(edges) >= 50000:
                raise KGECError(
                    "Too many graph links. Narrow the analysis to one span."
                )
            edges.append({"from": left, "to": right, "type": kind, "via": key})
    ids = {c["id"] for c in claims}
    for edge in g.raw["edges"]:
        if (
            edge["type"] == "CONTRADICTS"
            and {edge["from"], edge["to"]} <= ids
            and (focus is None or focus.intersection([edge["from"], edge["to"]]))
        ):
            edges.append(dict(edge))
    for c in claims:
        for hit in c["candidates"]:
            for target in owners.get((hit["span"], hit["quote"]), []):
                edges.append(
                    {
                        "from": c["id"],
                        "to": target,
                        "type": "RELATED_PASSAGE",
                        "flags": hit["flags"],
                    }
                )
    return edges


def analyze(
    source,
    g=None,
    *,
    span=None,
    limit=3,
    max_spans=1000,
    max_chars=140000,
    encoder=None,
    library=None,
):
    g = g or ingest(source)
    verify_source(g, source)
    if type(limit) is not int or not 1 <= limit <= 10:
        raise KGECError("Choose 1 to 10 candidates")
    if span is not None and g.nodes.get(span, {}).get("type") != "source_block":
        raise KGECError("Unknown span")
    if len(g.spans) > max_spans:
        raise KGECError("Evidence inventory exceeds span limit")
    proposals = extract(g)["annotations"] if not g.raw["review"] else {}
    index = Index(g, encoder)
    if library:
        library.prepare(g, encoder)
    claims = []
    gaps = []
    for block in g.spans:
        sid = block["id"]
        if span and sid != span:
            continue
        items = (
            g.obligations(sid)
            if g.raw["review"]
            else proposals.get(sid, {}).get("claims", [])
        )
        for i, item in enumerate(items):
            cid = item.get("id", f"proposal:{sid}:{i}")
            quote = item.get("quote")
            if not quote or block["text"].find(quote) != block["text"].rfind(quote):
                gaps.append(cid)
                continue
            approved = linked(g, cid) if "id" in item else []
            candidates = index.search(
                sid, quote, limit, exclude={e["span"] for e in approved}
            )
            row = {
                "id": cid,
                **anchor(sid, block["text"], quote),
                "frame": frame(quote),
                "category": item.get("category")
                or ("measurement" if item.get("fact") else "manual"),
                "linked": approved,
                "candidates": candidates,
            }
            if library:
                row.update(library.ground(sid, quote, limit))
            if len(canonical(row)) > max_chars:
                raise KGECError("Evidence context exceeds character limit")
            claims.append(row)
    graph_links = connections(g, claims)
    related = {}
    if span and g.raw["review"]:
        neighbors = neighborhood(g, [c["id"] for c in claims])
        graph_links = neighbors["connections"] + [
            e for e in graph_links if e["type"] == "RELATED_PASSAGE"
        ]
        related = neighbors["related"]
    report = {
        "schema": "KGEC-evidence-3.13",
        "status": "ADVISORY",
        "source_sha256": g.raw["source_sha256"],
        "graph_sha256": g.hash,
        "mode": "reviewed" if g.raw["review"] else "proposed",
        "span": span,
        "limit": limit,
        "claims": claims,
        "connections": graph_links,
        "related": related,
        "unanchored": gaps,
        "summary": {
            "analyzed": len(claims),
            "passages": sum(len(c["candidates"]) for c in claims),
            "with_candidates": sum(bool(c["candidates"]) for c in claims),
            "with_reviewed_evidence": sum(bool(c["linked"]) for c in claims),
            "flagged_pairs": sum(
                bool(h["flags"]) for c in claims for h in c["candidates"]
            ),
        },
    }
    if encoder or library:
        report["schema"] = "KGEC-evidence-3.14"
        report["encoder"] = encoder.identity if encoder else None
    if library:
        report["library"] = library.identity
        refs = [r for c in claims for r in c["citations"]]
        report["summary"].update(
            citation_keys=len(refs),
            citation_matches=sum(r["status"] == "CANDIDATE" for r in refs),
            discovery_passages=sum(len(c["discovery"]) for c in claims),
        )
    report["report_hash"] = fingerprint(report)
    return report


def verify(source, report, g=None, **budgets):
    expected = analyze(source, g, span=report["span"], limit=report["limit"], **budgets)
    if canonical(report) != canonical(expected):
        raise KGECError("Stale or altered evidence report")
    return True


def neighborhood(g, ids):
    """Find reviewed neighbors even when they fall outside the paragraph snapshot."""
    focus = set(ids)
    rows = []
    for n in g.nodes.values():
        if n["type"] != "claim_obligation":
            continue
        quote = n.get("quote") or n["assertion"]
        rows.append(
            {
                "id": n["id"],
                "span": None,
                "quote": quote,
                "frame": frame(quote),
                "linked": linked(g, n["id"]),
                "candidates": [],
            }
        )
    edges = connections(g, rows, focus)
    peers = {e[end] for e in edges for end in ("from", "to")} - focus
    return {
        "claims": [r for r in rows if r["id"] in focus],
        "connections": edges,
        "related": {key: g.nodes[key]["assertion"] for key in sorted(peers)},
    }
