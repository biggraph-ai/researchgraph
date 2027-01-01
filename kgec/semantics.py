"""Conservative English sentence features for local comparison and retrieval."""

import re

from .science import CITE, citation_keys, parse, quantities
from .util import normalize

# Only search uses these variants. Source text, graph identities and units stay exact.
GROUPS = (
    "latency delay delays",
    "duration elapsed lasted timing",
    "metadata descriptor descriptors",
    "retrieve retrieves retrieved retrieval retrieving fetch fetching",
    "access accessible accessibility accessing accessed",
    "find findable findability discovery discover discoverable",
    "reuse reusable reusability reusing reused",
    "interoperate interoperable interoperability",
    "preserve preservation preserving preserved",
    "record records recorded recording",
    "dataset datasets",
    "identifier identifiers",
    "repository repositories",
    "token tokens",
    "method methods",
    "decrease decreased decreases reducing reduce reduced reduces lower fewer less",
    "increase increased increases increasing higher more raise raises raised",
    "enable enables enabled allow allows allowed",
    "cause causes caused causing",
    "association associated correlated correlation",
    "cache caches caching cached",
)
ALIASES = {word: group.split()[0] for group in GROUPS for word in group.split()}
STOP = frozenset(
    [
        "a",
        "about",
        "all",
        "also",
        "an",
        "and",
        "another",
        "any",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "between",
        "both",
        "but",
        "by",
        "can",
        "common",
        "could",
        "data",
        "did",
        "different",
        "do",
        "does",
        "during",
        "each",
        "example",
        "figure",
        "following",
        "for",
        "from",
        "group",
        "had",
        "has",
        "have",
        "how",
        "however",
        "if",
        "in",
        "information",
        "into",
        "is",
        "it",
        "its",
        "made",
        "make",
        "makes",
        "manner",
        "many",
        "may",
        "might",
        "more",
        "most",
        "much",
        "must",
        "need",
        "new",
        "no",
        "not",
        "of",
        "often",
        "on",
        "one",
        "only",
        "or",
        "other",
        "our",
        "part",
        "provide",
        "provides",
        "results",
        "same",
        "set",
        "should",
        "some",
        "specific",
        "study",
        "such",
        "table",
        "than",
        "that",
        "the",
        "their",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "two",
        "under",
        "use",
        "used",
        "using",
        "very",
        "was",
        "way",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "without",
        "would",
    ]
)
WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*", re.UNICODE)
CONDITION = re.compile(
    r"\b(?:under|during|when|if|unless|provided that|except for)\s+[^,;:.!?\[\]]+",
    re.IGNORECASE,
)
MODAL = re.compile(
    r"\b(?:must|should|shall|may|might|can|could|would|will|likely|possibly|suggests?|appears?)\b",
    re.IGNORECASE,
)
NEGATION = re.compile(
    r"\b(?:no(?!t only)|not(?! only)|never|without|neither|nor|cannot|fails? to|\w+n['’]t)\b",
    re.IGNORECASE,
)
SCOPE = re.compile(
    r"\b(?:every|all|always|only|some|most|none|except|exclusively)\b", re.IGNORECASE
)
PREDICATES = {
    "association": r"(?:is |are |was |were )?(?:associated|correlated) with|correlates? with",
    "cause": r"causes?|caused|leads? to|results? in",
    "decrease": r"reduc(?:e[sd]?|ing)|decreas(?:e[sd]?|ing)|lowers?|lowered",
    "increase": r"increas(?:e[sd]?|ing)|raises?|raised",
    "enable": r"enables?|enabled|allows?|allowed|permits?",
    "require": r"requires?|required|needs?",
    "define": r"is defined as|refers? to|means|consists? of|is an?",
    "observe": r"suggests? that|shows? that|indicates? that|demonstrates? that",
}
REL = re.compile(
    r"\b(?:"
    + "|".join(f"(?P<{key}>{value})" for key, value in PREDICATES.items())
    + r")\b",
    re.IGNORECASE,
)


def terms(text):
    return [
        ALIASES.get(word, word)
        for word in WORD.findall(normalize(text).casefold())
        if word not in STOP and len(word) > 1
    ]


def frame(quote):
    """Separate cues from asserted facts. Unknown roles are left empty."""
    parsed = parse(quote)
    fact = parsed[0] if parsed else {}
    body = re.sub(CITE, "", quote).strip().rstrip(".")
    conditions = [m.group().strip() for m in CONDITION.finditer(body)]
    body = CONDITION.sub("", body).strip(" ,")
    match = REL.search(body)
    relation = subject = obj = predicate = None
    if fact:
        relation = "measurement"
        predicate = fact["predicate"]
        subject = fact["subject"]
        obj = fact.get("comparator")
        conditions = [fact["condition"]] if fact.get("condition") else []
    elif match:
        relation = match.lastgroup
        predicate = match.group()
        left = body[: match.start()]
        subject = (
            re.sub(
                r"(?i)(?:\s+(?:may|might|could|would|can|should|will|must|shall|does|did|do|not|never|cannot|also|possibly|significantly))+$",
                "",
                left.strip(),
            ).strip()
            or None
        )
        obj = body[match.end() :].strip() or None
        passive = re.fullmatch(
            r"(.+?) (?:is|are|was|were|be|been)(?: not)?", left.strip(), re.IGNORECASE
        )
        if (
            passive
            and obj
            and obj.lower().startswith("by ")
            and predicate.lower().endswith("ed")
        ):
            subject, obj = obj[3:].strip(), passive[1]
    return {
        "subject": subject,
        "relation": relation,
        "predicate": predicate,
        "object": obj,
        "negated": bool(NEGATION.search(quote)),
        "modality": MODAL.findall(quote.casefold()),
        "conditions": conditions,
        "scope": SCOPE.findall(quote.casefold()),
        "measurements": [{"value": v, "unit": u} for v, u in quantities(quote)],
        "citations": [
            key for ref in re.findall(CITE, quote) for key in citation_keys(ref)
        ],
        "fact": fact or None,
    }


def compare(a, b):
    """Questions for inspection, never evidence decisions."""
    flags = []
    if a["negated"] != b["negated"]:
        flags.append("negation")
    if set(a["modality"]) != set(b["modality"]):
        flags.append("modality")
    if set(a["scope"]) != set(b["scope"]):
        flags.append("scope")
    if {c.casefold() for c in a["conditions"]} != {
        c.casefold() for c in b["conditions"]
    }:
        flags.append("condition")
    relations = {a["relation"], b["relation"]}
    if relations == {"decrease", "increase"}:
        flags.append("direction")
    if relations == {"cause", "association"}:
        flags.append("causality")
    if (
        a["relation"]
        and a["relation"] == b["relation"]
        and all(a[k] and b[k] for k in ("subject", "object"))
    ):
        x, y = (a[k].casefold() for k in ("subject", "object"))
        if x != y and x == b["object"].casefold() and y == b["subject"].casefold():
            flags.append("reversed_roles")
    if a["measurements"] and b["measurements"]:
        if {x["unit"] for x in a["measurements"]} != {
            x["unit"] for x in b["measurements"]
        }:
            flags.append("unit")
        elif {x["value"] for x in a["measurements"]} != {
            x["value"] for x in b["measurements"]
        }:
            flags.append("value")
    if a["fact"] and b["fact"]:
        signs = {"higher": 1, "more": 1, "lower": -1, "less": -1, "fewer": -1}
        if (
            signs.get(a["fact"].get("direction"), 0)
            * signs.get(b["fact"].get("direction"), 0)
            < 0
        ):
            flags.append("direction")
    return flags
