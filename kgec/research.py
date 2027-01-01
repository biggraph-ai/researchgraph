"""Materialize reviewed science as reproducible source mentions and relationships."""

import re
from collections import defaultdict
from decimal import Decimal
from itertools import combinations

from .science import (
    CITE,
    SENTENCE,
    citation_keys,
    condition_key,
    parse,
    unique_offset,
)
from .util import KGECError, fingerprint

# Ordered cues label a quotation only. They do not infer truth or supporting evidence.
CUES = [
    (category, re.compile(r"\b(?:" + pattern + r")\b", re.IGNORECASE))
    for category, pattern in (
        (
            "limitation",
            r"limited by|limitations? (?:is|of|include)|cannot|does not (?:address|support|cover|guarantee)|remain(?:s)? unclear|lack(?:s)? of",
        ),
        ("hypothesis", r"hypothesi[sz]e[sd]?|hypothesis|we predict|we expect"),
        (
            "definition",
            r"defined as|refers? to|is termed|is called|means that|we define|consists? of|is an? (?:[\w-]+[ ,]+){0,6}(?:archive|database|repository|resource|framework|protocol|standard|registry)",
        ),
        (
            "recommendation",
            r"must|should|ought to|need(?:s)? to|we recommend|we propose|it is (?:essential|necessary|important)",
        ),
        (
            "interpretation",
            r"suggest(?:s|ed)? that|indicate(?:s|d)? that|demonstrate(?:s|d)? that|show(?:s|ed)? that|may|might|can (?:be|help|enable|improve|reduce|lead)|is (?:required|necessary|essential) for|enable[sd]?|allow[sd]?",
        ),
        (
            "method",
            r"we (?:used|evaluated|developed|analysed|analyzed|measured|compared|implemented|collected|designed|tested)",
        ),
    )
]


def targets(graph):
    from .graph import formal

    for block in graph.spans:
        text = block["text"]
        if re.fullmatch("references", text.strip(), re.IGNORECASE):
            break
        if block["kind"] == "prose" and not formal(block):
            yield block


ABBREVIATION = re.compile(
    r"\b(?:e\.g|i\.e|et al|Fig|Dr|Prof|vs|Eq|Ref|Mr|Mrs)\.$", re.IGNORECASE
)


def fragment(text, start, quote):
    return ABBREVIATION.search(quote) or ABBREVIATION.search(
        text[max(0, start - 24) : start].rstrip()
    )


def qualitative(quote):
    if (
        not quote.endswith(".")
        or len(quote.split()) < 4
        or re.search(
            r"https?://|www\.|@|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d",
            quote,
        )
    ):
        return None
    return next((name for name, pattern in CUES if pattern.search(quote)), None)


def extract(graph, *, quantitative_only=False):
    annotations = {}
    for block in targets(graph):
        text = block["text"]
        claims = []
        for match in SENTENCE.finditer(text):
            quote = match.group()
            if text.find(quote) != text.rfind(quote):
                continue
            parsed = parse(quote)
            if parsed:
                claims.append({"assertion": quote, "quote": quote, "fact": parsed[0]})
            elif (
                not quantitative_only
                and not fragment(text, match.start(), quote)
                and (category := qualitative(quote))
            ):
                claims.append(
                    {"assertion": quote, "quote": quote, "category": category}
                )
        if claims:
            annotations[block["id"]] = {
                "role": "results" if any("fact" in c for c in claims) else "discussion",
                "claims": claims,
            }
    return {
        "status": "UNREVIEWED_ANNOTATION_SUGGESTIONS",
        "source_sha256": graph.raw["source_sha256"],
        "annotations": annotations,
        "instructions": "Inspect each extracted sentence, evidence and binding before review-annotations. Unsupported statements are omitted.",
    }


def materialize(items, annotations, nodes, edges):
    blocks = {item["id"]: item["text"] for item in items}
    groups = defaultdict(list)
    denotations = set()

    def edge(a, rel, b):
        if rel == "DENOTES":
            if (a, b) in denotations:
                return
            denotations.add((a, b))
        edges.append({"from": a, "type": rel, "to": b})

    def mention(kind, sid, start, text, **props):
        key = f"{kind}:{sid}:{start}:{start + len(text)}"
        obj = {
            "id": key,
            "type": kind,
            "text": text,
            "anchor": {"span": sid, "start": start, "end": start + len(text)},
            **props,
        }
        mentions[key] = obj
        return key

    concepts = {}

    def concept(title):
        key = "concept:" + fingerprint(title)
        concepts[key] = {"id": key, "type": "concept", "title": title}
        return key

    mentions = {}
    sections = []
    labels = {}
    references = []
    last_structure = None
    last_caption = None
    for block in items:
        sid, text = block["id"], block["text"]
        if not text.strip():
            continue
        kind = block["kind"]
        if kind == "section" or re.match(r"^#{1,6}\s", text):
            level = block.get("level", len(text) - len(text.lstrip("#")))
            while sections and sections[-1][0] >= level:
                sections.pop()
            section = mention("section", sid, 0, text)
            edge(section, "PART_OF", sections[-1][1] if sections else "doc:original")
            sections.append((level, section))
        para = mention("paragraph", sid, 0, text)
        edge(para, "PART_OF", sections[-1][1] if sections else "doc:original")
        edge(para, "PART_OF", sid)
        if kind == "prose":
            for name, pattern in (
                ("table", r"^table\s+\d"),
                ("figure", r"^fig(?:ure)?[.]?\s+\d"),
                ("equation", r"^\\begin\{equation\*?\}"),
            ):
                if re.search(pattern, text.strip(), re.IGNORECASE):
                    kind = name
                    break
        adjacent = last_structure
        container = None
        if kind in {
            "table",
            "figure",
            "equation",
            "proof",
            "code",
            "caption",
            "bibliography_entry",
            "bibliography",
        }:
            props = {"keys": block["keys"]} if block.get("keys") else {}
            if block.get("fields"):
                props["fields"] = block["fields"]
            container = mention(kind, sid, 0, text, **props)
            edge(container, "PART_OF", para)
            if kind == "caption" and last_structure:
                edge(container, "CAPTION_OF", last_structure)
            if kind in {"table", "figure"} and last_caption:
                edge(last_caption, "CAPTION_OF", container)
        last_structure = container if kind in {"table", "figure"} else None
        last_caption = container if kind == "caption" and not adjacent else None
        for token in block.get("marks", []):
            a, b = token["start"], token["end"]
            if not 0 <= a < b <= len(text):
                raise KGECError("Invalid syntax anchor")
            typ = token["kind"]
            keys = token.get("keys", [])
            mark = mention(typ, sid, a, text[a:b], **({"keys": keys} if keys else {}))
            edge(mark, "ANCHORED_IN", sid)
            if typ == "caption" and container:
                edge(mark, "CAPTION_OF", container)
            elif typ == "label":
                for key in keys:
                    if key in labels:
                        raise KGECError("Duplicate LaTeX label")
                    labels[key] = mark
                target = (
                    container or adjacent or (sections[-1][1] if sections else None)
                )
                if target:
                    edge(mark, "LABELS", target)
            elif typ == "reference":
                references.extend((mark, key) for key in keys)
        sentences = {}
        for m in SENTENCE.finditer(text):
            sent = mention("sentence", sid, m.start(), m.group())
            sentences[m.start()] = sent
            edge(sent, "PART_OF", para)
        for m in re.finditer(CITE, text):
            if kind in {"code", "bibliography_entry", "bibliography"} or any(
                t["start"] <= m.start() < t["end"] for t in block.get("marks", [])
            ):
                continue
            ref = mention(
                "citation", sid, m.start(), m.group(), keys=citation_keys(m.group())
            )
            edge(ref, "PART_OF", para)
        annotation = annotations.get(sid, {})
        for tag in annotation.get("tags", []):
            quote = tag["quote"]
            mark = mention(
                "entity" if tag["type"] == "concept" else tag["type"],
                sid,
                unique_offset(text, quote),
                quote,
            )
            if tag["type"] == "concept":
                edge(mark, "DENOTES", concept(quote))
            edge(
                sid,
                {"author": "AUTHORED_BY", "definition": "DEFINES"}.get(
                    tag["type"], "DESCRIBES"
                ),
                mark,
            )
        for i, claim in enumerate(annotation.get("claims", [])):
            if isinstance(claim, str):
                continue
            cid = f"claim:{sid}:{i}"
            for evidence in claim.get("evidence", []):
                target = evidence["span"]
                if target not in blocks:
                    raise KGECError("Unknown evidence block")
                quote = evidence["quote"]
                at = unique_offset(blocks[target], quote)
                eid = mention("evidence", target, at, quote)
                edge(cid, "SUPPORTED_BY", eid)
            quote = claim.get("quote")
            if quote and text.count(quote) == 1:
                # Author-key citations are anchored by the document syntax.
                at = text.index(quote)
                for token in block.get("marks", []):
                    a, b = token["start"], token["end"]
                    if token["kind"] == "citation" and at <= a and b <= at + len(quote):
                        edge(cid, "CITES", f"citation:{sid}:{a}:{b}")
            fact = claim.get("fact")
            if not fact:
                if claim.get("category"):
                    quote = claim.get("quote")
                    if not quote or claim["assertion"] != quote:
                        raise KGECError("Categorized claims require an exact quotation")
                    start = unique_offset(text, quote)
                    if (
                        start not in sentences
                        or mentions[sentences[start]]["text"] != quote
                        or parse(quote)
                    ):
                        raise KGECError(
                            "Select one complete qualitative source sentence"
                        )
                    edge(cid, "DERIVED_FROM", sentences[start])
                    for ref in re.finditer(CITE, quote):
                        rid = mention(
                            "citation",
                            sid,
                            start + ref.start(),
                            ref.group(),
                            keys=citation_keys(ref.group()),
                        )
                        edge(cid, "CITES", rid)
                continue
            if claim.get("category"):
                raise KGECError("Measurements have a typed fact")
            quote = claim.get("quote")
            if not quote:
                raise KGECError("Typed claims require a verbatim sentence")
            start = unique_offset(text, quote)
            result = parse(quote)
            if (
                not result
                or result[0] != fact
                or start not in sentences
                or mentions[sentences[start]]["text"] != quote
            ):
                raise KGECError("Typed claim does not match the source sentence")
            match = result[1]
            edge(cid, "DERIVED_FROM", sentences[start])

            def field(kind, name, sid=sid, start=start, match=match):
                return mention(kind, sid, start + match.start(name), match[name])

            subject = field("entity", "subject")
            edge(cid, "SUBJECT", subject)
            edge(subject, "DENOTES", concept(fact["subject"]))
            q = field("quantity", "value")
            edge(cid, "HAS_QUANTITY", q)
            edge(q, "MEASURED_IN", field("unit", "unit"))
            if "comparator" in fact:
                other = field("entity", "comparator")
                edge(cid, "COMPARED_WITH", other)
                edge(other, "DENOTES", concept(fact["comparator"]))
            if "condition" in fact:
                pos = 0 if match["prefix"] else match.start("prep")
                edge(
                    cid,
                    "UNDER_CONDITION",
                    mention("condition", sid, start + pos, fact["condition"]),
                )
            for ref in re.finditer(CITE, quote):
                rid = mention(
                    "citation",
                    sid,
                    start + ref.start(),
                    ref.group(),
                    keys=citation_keys(ref.group()),
                )
                edge(cid, "CITES", rid)
            condition = condition_key(fact)
            entities = tuple(sorted([fact["subject"], fact.get("comparator", "")]))
            group = (
                entities,
                fact["predicate"],
                fact.get("metric"),
                fact["unit"],
                condition,
            )
            groups[group].append((cid, fact))

    for ref, key in references:
        if key in labels:
            edge(ref, "REFERS_TO", labels[key])
    for node in mentions.values():
        if node["type"] == "evidence":
            edge(node["id"], "ANCHORED_IN", node["anchor"]["span"])
    nodes.extend(mentions.values())
    nodes.extend(concepts.values())
    for entries in groups.values():
        for (a, x), (b, y) in combinations(entries, 2):
            # Reversing the baseline can change a percentage magnitude legitimately.
            if polarity(x) != polarity(y) or (
                x["subject"] == y["subject"] and numeric(x) != numeric(y)
            ):
                edge(a, "CONTRADICTS", b)


def numeric(fact):
    return Decimal(fact["value"].replace("−", "-"))


def polarity(fact):
    sign = -1 if "comparator" in fact and fact["subject"] > fact["comparator"] else 1
    return sign * {"more": 1, "higher": 1, "fewer": -1, "less": -1, "lower": -1}.get(
        fact.get("direction"), 0
    )


def conflicts(g):
    rows = []
    for e in g.raw["edges"]:
        if e["type"] != "CONTRADICTS":
            continue
        pair = [g.nodes[e[k]] for k in ("from", "to")]
        rows.append(
            {
                "claims": [n["id"] for n in pair],
                "quotes": [n["quote"] for n in pair],
                "reason": "direction"
                if polarity(pair[0]["fact"]) != polarity(pair[1]["fact"])
                else "value",
                "status": "REVIEW_REQUIRED",
            }
        )
    return rows


def query(g, start=None, depth=1, kind=None, relation=None):
    """Bounded undirected traversal for exploration, retaining original edge directions."""
    if not 0 <= depth <= 10:
        raise KGECError("Depth must be between 0 and 10")
    ids = set(g.nodes)
    if start is not None:
        if start not in ids:
            raise KGECError("Unknown query node")
        ids = {start}
        frontier = {start}
        for _ in range(depth):
            following = set()
            for nid in frontier:
                for e in g.inc[nid] + g.out[nid]:
                    if relation is None or relation == e["type"]:
                        following.update((e["from"], e["to"]))
            frontier = following - ids
            ids.update(frontier)
            if not frontier:
                break
    if kind:
        ids = {i for i in ids if g.nodes[i]["type"] == kind}
    edges = [
        e
        for e in g.raw["edges"]
        if e["from"] in ids
        and e["to"] in ids
        and (not relation or e["type"] == relation)
    ]
    if relation and start is None:
        ids = {e[k] for e in edges for k in ("from", "to")}
    return {
        "graph_sha256": g.hash,
        "nodes": [g.nodes[i] for i in sorted(ids)],
        "edges": edges,
    }


def visualization(g):
    return {
        "graph_sha256": g.hash,
        "elements": {
            "nodes": [
                {
                    "data": {
                        "id": n["id"],
                        "type": n["type"],
                        "label": n.get(
                            "text", n.get("assertion", n.get("title", n["id"]))
                        )[:100],
                    }
                }
                for n in g.nodes.values()
            ],
            "edges": [
                {
                    "data": {
                        "id": "edge:" + fingerprint(e),
                        "source": e["from"],
                        "target": e["to"],
                        "label": e["type"],
                    }
                }
                for e in g.raw["edges"]
            ],
        },
    }
