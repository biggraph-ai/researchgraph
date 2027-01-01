"""Deterministic invariants; these screen facts, not prove semantic identity."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from .science import multiple_measurements, quantities, signature, statements
from .util import KGECError, compact, normalize


class ProseParser(HTMLParser):
    allowed = frozenset({"p", "b", "strong", "em", "i", "code", "div"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.data = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.allowed or attrs:
            raise KGECError("Unsafe candidate HTML")
        self.stack.append(tag)
        self.data.append(" ")

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise KGECError("Unbalanced candidate HTML")
        self.data.append(" ")

    def handle_data(self, data):
        self.data.append(data)

    def handle_comment(self, data):
        raise KGECError("Candidate comments forbidden")

    def handle_decl(self, decl):
        raise KGECError("Candidate declarations forbidden")


def plaintext(s):
    p = ProseParser()
    p.feed(s)
    p.close()
    if p.stack:
        raise KGECError("Unclosed candidate tag")
    return "".join(p.data).strip()


def numbers(s):
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", normalize(s))
    return re.findall(r"\d+(?:\.\d+)*", s)


def negatives(s):
    s = normalize(s)
    return re.findall(r"(?<!\w)[−-]\s*\d+(?:,\d{3})*(?:\.\d+)?", s)


def percentages(s):
    # Numbers, range tail, and percentage marks. Spelled-out percent normalized.
    return re.findall(
        r"\d+(?:\.\d+)?\s*(?:%|percent\b)",
        normalize(s).replace(" percent", "%"),
        re.IGNORECASE,
    )


def citations(s):
    return re.findall(r"\[\d+(?:\s*[,–-]\s*\d+)*\]", normalize(s))


def references(s):
    return re.findall(r"\b(?:GPT-\d+(?:\.\d+)*|[WHA]\d+|RQ\d+)\b", normalize(s))


def test(source, candidate_html, claims=()):
    t = plaintext(candidate_html)
    # Whitespace between negative signs and digits may differ due to PDF line wrapping.
    tests = {
        "nonempty": bool(t),
        "numeric_sequence": numbers(source) == numbers(t),
        "negative_sequence": [compact(v).replace("-", "−") for v in negatives(source)]
        == [compact(v).replace("-", "−") for v in negatives(t)],
        "percentage_sequence": [compact(v).lower() for v in percentages(source)]
        == [compact(v).lower() for v in percentages(t)],
        "citation_sequence": [compact(x) for x in citations(source)]
        == [compact(x) for x in citations(t)],
        "identifier_sequence": references(source) == references(t),
    }
    tests["quantity_units"] = quantities(source) == quantities(t)
    tests["multiple_measurements"] = multiple_measurements(
        source
    ) == multiple_measurements(t)
    expected = [signature(f) for _, f in statements(source)]
    if expected or any(c.get("fact") for c in claims):
        tests["scientific_bindings"] = expected == [
            signature(f) for _, f in statements(t)
        ]
    for c in claims:
        for j, x in enumerate(c.get("must_contain", [])):
            tests[f"{c['id']}:literal:{j}"] = x in t
        for j, x in enumerate(c.get("must_not_contain", [])):
            tests[f"{c['id']}:forbidden:{j}"] = x not in t
    return tests, t
