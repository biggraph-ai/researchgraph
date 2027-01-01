"""Offline, role-restricted TF-IDF retrieval using author-defined concept aliases."""

import math
import re
from collections import Counter

from .util import KGECError, normalize


def canonical_term(text):
    return " ".join(normalize(text).casefold().split())


def normalized_rules(rules):
    for terms in rules["roles"].values():
        labels = {}
        for preferred, aliases in terms.get("preferred", {}).items():
            for term in [preferred, *aliases]:
                token = canonical_term(term)
                if token in labels:
                    raise KGECError("Ambiguous terminology within role")
                labels[token] = preferred
        if {canonical_term(t) for t in terms.get("avoid", [])} & {
            canonical_term(t) for t in labels.values()
        }:
            raise KGECError("A preferred term cannot also be avoided")
    return rules


def matches(text, term):
    return re.search(r"(?<!\w)" + re.escape(canonical_term(term)) + r"(?!\w)", text)


def terminology(terms, text):
    text = canonical_term(text)
    return {
        "avoid": [t for t in terms.get("avoid", []) if matches(text, t)],
        "alternatives": {
            alias: key
            for key, aliases in terms.get("preferred", {}).items()
            for alias in aliases
            if matches(text, alias)
        },
    }


STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "has",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "was",
    "we",
    "were",
    "with",
}


def tokens(text, terms):
    text = canonical_term(text)
    result = Counter(w for w in re.findall(r"\b\w+\b", text) if w not in STOP)
    for key, aliases in terms.get("preferred", {}).items():
        if any(matches(text, t) for t in [key, *aliases]):
            result["concept:" + key] += 3
    return result


def search(profile, role, query, *, limit=3, exclude_document=None, external=False):
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise KGECError("Example limit must be 1 to 10")
    terms = profile["rules"]["roles"].get(role, {})
    rows = [
        r
        for r in profile["training"]
        if r["role"] == role
        and r["document_id"] != exclude_document
        and (not external or r["share_with_model"])
        and canonical_term(r["text"]) != canonical_term(query)
    ]
    docs = [tokens(r["text"], terms) for r in rows]
    frequency = Counter(t for doc in docs for t in doc)

    def vector(counts):
        weights = {
            t: (1 + math.log(n)) * (1 + math.log((len(rows) + 1) / (1 + frequency[t])))
            for t, n in counts.items()
        }
        norm = math.sqrt(sum(x * x for x in weights.values())) or 1
        return {t: x / norm for t, x in weights.items()}

    target = vector(tokens(query, terms))
    ranked = []
    for r, doc in zip(rows, docs, strict=True):
        score = sum(v * target.get(t, 0) for t, v in vector(doc).items())
        if score > 0:
            ranked.append(
                {
                    "document_id": r["document_id"],
                    "text": r["text"],
                    "score": round(score, 8),
                }
            )
    result = []
    seen = set()
    for r in sorted(ranked, key=lambda x: (-x["score"], x["document_id"], x["text"])):
        if r["document_id"] in seen:
            continue
        result.append(r)
        seen.add(r["document_id"])
        if len(result) == limit:
            break
    return result
