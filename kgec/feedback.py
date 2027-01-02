"""Questions about one edit, for the author to weigh. They never block a save."""

import re
from html import escape

from . import guards
from .technical import semantic_findings

CITE = re.compile(r"\\[a-zA-Z]*cite\w*\*?(?:\[[^]]*\])*\{[^}]*\}|\[[^][]*@[^][]*\]")
MATH = re.compile(r"(?<!\\)\$[^$]+\$|\\\(.+?\\\)", re.DOTALL)
VALUES = (
    ("citation_sequence", "Citations changed. Check that each source supports the text.",
     lambda t: guards.citations(t) + CITE.findall(t)),
    ("numeric_sequence", "Numbers changed. Check them against your results.",
     guards.numbers),
    ("percentage_sequence", "Percentages changed. Check them against your results.",
     guards.percentages),
    ("negative_sequence", "A negative value changed. Check its sign.",
     guards.negatives),
    ("identifier_sequence", "A model, hypothesis or question label changed.",
     guards.references),
    ("formula", "A formula changed.", MATH.findall),
)  # fmt: skip
BINDINGS = {
    "quantity_units": "A value or its unit changed.",
    "multiple_measurements": "A sentence with several measurements changed.",
    "scientific_bindings": "Check which subject, comparison and conditions each measurement belongs to.",
}


def item(paragraph, severity, code, message, before=(), after=(), at=None):
    """One shape for all feedback, so other checkers can be added beside KGEC."""
    return {
        "paragraph": paragraph,
        "severity": severity,
        "source": "kgec",
        "code": code,
        "message": message,
        "before": list(before),
        "after": list(after),
        "at": at,
        "link": None,
    }


def review(paragraph, before, after):
    """`warning` marks a changed fact. `note` is a question about the wording."""
    if before == after:
        return []
    result = []
    for code, message, extract in VALUES:
        x, y = extract(before), extract(after)
        if x != y:
            result.append(item(paragraph, "warning", code, message, x, y))
    checks, _ = guards.test(before, escape(after, quote=False))
    for code, message in BINDINGS.items():
        if not checks.get(code, True):
            result.append(item(paragraph, "warning", code, message))
    for f in semantic_findings(before, after):
        result.append(
            item(paragraph, "note", f["code"], f["question"], f["before"], f["after"])
        )
    return result
