"""Consented, author-scoped profiles and descriptive comparisons."""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from copy import deepcopy

from .retrieval import canonical_term, normalized_rules, search, terminology
from .schemas import check, check_plan, check_reviews
from .util import KGECError, digest, fingerprint, load, now, save
from .voice_models import Preference, Profile, Rules, Sample

FUNCTION_WORDS = (
    "the",
    "and",
    "of",
    "to",
    "in",
    "that",
    "which",
    "we",
    "it",
    "is",
    "not",
    "but",
    "if",
    "may",
    "can",
    "however",
)
HEDGES = {
    "may",
    "might",
    "could",
    "possibly",
    "perhaps",
    "likely",
    "suggests",
    "suggest",
    "appears",
    "approximately",
}
TRANSITIONS = {
    "however",
    "therefore",
    "thus",
    "consequently",
    "moreover",
    "whereas",
    "although",
    "nevertheless",
}
SUBORDINATORS = {
    "although",
    "because",
    "when",
    "while",
    "whereas",
    "if",
    "unless",
    "since",
    "which",
    "that",
}
PROVENANCE = "explicit author approval, not an author-written sample"


def words(t):
    return re.findall(r"\b[\w]+(?:['’][\w]+)?\b", t.lower())


def features(t):
    w = words(t)
    counts = Counter(w)
    n = max(1, len(w))
    paragraphs = [p for p in re.split(r"\n\s*\n", t) if p.strip()]
    sent = [len(words(x)) for x in re.split(r"(?<=[.!?])\s+", t.strip()) if words(x)]

    def rate(terms):
        return sum(counts[x] for x in terms) * 100 / n

    citations = re.findall(
        r"\[\d+(?:\s*[,–-]\s*\d+)*\]|\\cite\w*\{[^}]+\}|\[@[^]]+\]", t
    )
    return {
        "mean_sentence_words": sum(sent) / max(len(sent), 1),
        "sentence_sd": statistics.pstdev(sent) if sent else 0,
        "mean_word_length": sum(map(len, w)) / n,
        "words_per_paragraph": len(w) / max(1, len(paragraphs)),
        "sentences_per_paragraph": len(sent) / max(1, len(paragraphs)),
        "lexical_diversity": len(counts) / n,
        "hedge_rate": rate(HEDGES),
        "transition_rate": rate(TRANSITIONS),
        "subordinator_rate": rate(SUBORDINATORS),
        "citation_rate": len(citations) * 100 / n,
        **{
            label + "_rate": t.count(mark) * 100 / n
            for label, mark in (
                ("question", "?"),
                ("semicolon", ";"),
                ("comma", ","),
                ("colon", ":"),
                ("dash", "—"),
            )
        },
        **{f"fw_{x}": counts[x] * 100 / n for x in FUNCTION_WORDS},
    }


def centroid(rows):
    return {k: statistics.mean(r[k] for r in rows) for k in rows[0]} if rows else {}


def distance(a, b):
    if not a or not b:
        return None
    if a.keys() != b.keys():
        raise KGECError("Incompatible feature sets")
    return math.sqrt(
        math.fsum(((a[k] - b[k]) / max(1.0, abs(b[k]))) ** 2 for k in a) / len(a)
    )


def _hash(row, key):
    return fingerprint({k: v for k, v in row.items() if k != key})


def validate_memory(memory, author=None):
    check(list[Preference], memory)
    for row in memory:
        if row["record_hash"] != _hash(row, "record_hash"):
            raise KGECError("Preference record changed")
        if author is None:
            author = row["author"]
        if row["author"] != author:
            raise KGECError("Mixed author memory")
    return author


def _assemble(author, training, heldout, excluded, rules, memory, revision, parent):
    if rules["author_id"] != author:
        raise KGECError("Terminology belongs to another author")
    normalized_rules(rules)
    validate_memory(memory, author)
    groups = defaultdict(lambda: defaultdict(list))
    seen = set()
    documents = set()
    for r in training:
        if (
            r["author_id"] != author
            or not r["consent"]
            or r["split"] != "train"
            or r["provenance"] != "author_verified"
        ):
            raise KGECError("Only verified training samples belong in a profile")
        key = digest(canonical_term(r["text"]))
        if key in seen:
            raise KGECError("Duplicate training text")
        seen.add(key)
        documents.add(r["document_id"])
        groups[r["role"]][r["document_id"]].append(features(r["text"]))
    profiles = {}
    for role in sorted(
        set(groups)
        | {m["role"] for m in memory}
        | set(rules["roles"])
        | {r["role"] for r in heldout}
    ):
        docs = groups[role]
        profiles[role] = {
            "centroid": centroid([centroid(rows) for rows in docs.values()]),
            "samples": sum(map(len, docs.values())),
            "verified_documents": len(docs),
            "status": "documented"
            if len(docs) >= 3
            else "provisional"
            if docs
            else "unavailable",
            "approved_preferences": list(
                dict.fromkeys(m["preference"] for m in memory if m["role"] == role)
            ),
        }
    evaluated = []
    for row in heldout:
        if row["document_id"] in documents or row["text_hash"] in seen:
            raise KGECError("Held-out overlap")
        seen.add(row["text_hash"])
        if row["features"].keys() != features("").keys():
            raise KGECError("Invalid held-out features")
        evaluated.append(
            {
                **row,
                "distance": distance(
                    row["features"], profiles[row["role"]]["centroid"]
                ),
            }
        )
    result = deepcopy(
        {
            "schema": "KGEC-voice-3.5",
            "author_id": author,
            "revision": revision,
            "previous_hash": parent,
            "rules": rules,
            "memory": memory,
            "training": training,
            "excluded": excluded,
            "profiles": profiles,
            "heldout": evaluated,
        }
    )
    result["profile_hash"] = fingerprint(result)
    return check(Profile, result)


def validate_profile(p, author=None):
    check(Profile, p)
    if author is not None and author != p["author_id"]:
        raise KGECError("Profile author mismatch")
    if (p["revision"] == 1) != (p["previous_hash"] is None) or p[
        "profile_hash"
    ] != _hash(p, "profile_hash"):
        raise KGECError("Invalid profile version")
    rebuilt = _assemble(
        p["author_id"],
        p["training"],
        p["heldout"],
        p["excluded"],
        p["rules"],
        p["memory"],
        p["revision"],
        p["previous_hash"],
    )
    if rebuilt != p:
        raise KGECError("Inconsistent profile statistics")
    return p


def build_profile(corpus, *, author=None, rules=None, previous=None):
    check(list[Sample], corpus)
    authors = {r.get("author_id", "local") for r in corpus}
    if author is None:
        if len(authors) != 1:
            raise KGECError("Select one corpus author")
        author = next(iter(authors))
    if author not in authors:
        raise KGECError("No samples for selected author")
    if previous is not None:
        validate_profile(previous, author)
    if rules is None:
        rules = previous["rules"] if previous else {"author_id": author, "roles": {}}
    check(Rules, rules)
    training = []
    heldout = []
    excluded = 0
    docs = {}
    seen = set()
    for row in corpus:
        if row.get("author_id", "local") != author:
            continue
        r = Sample.model_validate(row).model_dump()
        if not r["consent"]:
            raise KGECError("Consent required for every selected sample")
        key = digest(canonical_term(r["text"]))
        if docs.setdefault(r["document_id"], r["split"]) != r["split"] or key in seen:
            raise KGECError("Duplicate text or training/held-out leakage")
        seen.add(key)
        if r["provenance"] != "author_verified":
            excluded += 1
        elif r["split"] == "train":
            training.append(r)
        else:
            heldout.append(
                {
                    "document_id": r["document_id"],
                    "role": r["role"],
                    "text_hash": key,
                    "features": features(r["text"]),
                }
            )
    return _assemble(
        author,
        training,
        heldout,
        excluded,
        rules,
        previous["memory"] if previous else [],
        previous["revision"] + 1 if previous else 1,
        previous["profile_hash"] if previous else None,
    )


def forget(profile, documents):
    validate_profile(profile)
    remove = set(documents)
    available = {r["document_id"] for r in profile["training"] + profile["heldout"]}
    if not remove or not remove <= available:
        raise KGECError("Select existing document IDs")

    def keep(rows):
        return [r for r in rows if r["document_id"] not in remove]

    return _assemble(
        profile["author_id"],
        keep(profile["training"]),
        keep(profile["heldout"]),
        profile["excluded"],
        profile["rules"],
        profile["memory"],
        profile["revision"] + 1,
        profile["profile_hash"],
    )


def retrieve(profile, role, query, *, limit=3, exclude_document=None):
    validate_profile(profile)
    return search(profile, role, query, limit=limit, exclude_document=exclude_document)


def guidance(profile, role, query, *, external=False, exclude_document=None):
    """Call only after validation. Keep identity, history and features local."""
    if not profile:
        return {}
    terms = profile["rules"]["roles"].get(role, {})
    rows = search(
        profile, role, query, external=external, exclude_document=exclude_document
    )
    return {
        "examples": [r["text"] for r in rows if len(r["text"]) <= 2000],
        "terminology": terms,
        "approved_preferences": profile["profiles"]
        .get(role, {})
        .get("approved_preferences", []),
    }


def measure(before, after, role, profile):
    p = profile.get("profiles", {}).get(role)
    a, b = features(before), features(after)
    ref = p["centroid"] if p else {}
    return {
        "role": role,
        "source_features": a,
        "candidate_features": b,
        "reference_status": p["status"] if p else "unavailable",
        "source_distance": distance(a, ref),
        "candidate_distance": distance(b, ref),
        "author_id": profile.get("author_id"),
        "profile_hash": profile.get("profile_hash"),
        "interpretation": "Descriptive feature distance only. No authorship or quality inference.",
    }


def compare(profile, role, before, after):
    validate_profile(profile)
    terms = profile["rules"]["roles"].get(role, {})
    report = measure(before, after, role, profile)
    return {
        **report,
        "reference_features": profile["profiles"].get(role, {}).get("centroid", {}),
        "changes": {
            k: v - report["source_features"][k]
            for k, v in report["candidate_features"].items()
        },
        "source_terms": terminology(terms, before),
        "candidate_terms": terminology(terms, after),
    }


def evaluate_profile(profile):
    validate_profile(profile)
    roles = {}
    for role, summary in profile["profiles"].items():
        docs = defaultdict(list)
        for r in profile["heldout"]:
            if r["role"] == role:
                docs[r["document_id"]].append(r["distance"])
        distances = [statistics.mean(ds) for ds in docs.values() if None not in ds]
        roles[role] = {
            "documents": len(docs),
            "measured_documents": len(distances),
            "status": summary["status"],
            "mean_distance": statistics.mean(distances) if distances else None,
        }
    return {
        "profile_hash": profile["profile_hash"],
        "roles": roles,
        "excluded": profile["excluded"],
        "interpretation": "Each held-out document has equal weight. Distances are descriptive only.",
    }


def record_feedback(path, entry, *, previous=None):
    """Write a new review history while preserving any prior revision."""

    rows = check_reviews(load(previous)) if previous else []
    record = {**entry, "version": "KGEC-review-3.2", "timestamp": now()}
    save(path, check_reviews([*rows, record]))


def rating_summary(ratings):
    if not ratings:
        return {
            "count": 0,
            "mean_voice_rating": None,
            "mean_fidelity_rating": None,
            "note": "Awaiting actual blinded human ratings.",
        }
    for x in ratings:
        if not all(
            isinstance(x[k], (int, float)) and 1 <= x[k] <= 5
            for k in ("voice", "fidelity")
        ):
            raise KGECError("Ratings must lie in 1..5")
    return {
        "count": len(ratings),
        "mean_voice_rating": statistics.mean(x["voice"] for x in ratings),
        "mean_fidelity_rating": statistics.mean(x["fidelity"] for x in ratings),
    }


def learn_preferences(plan_doc, reviews, existing=None):
    """Learn only explicit author feedback, excluding any rejected patch."""
    if "schema" in plan_doc:
        check_plan(plan_doc)
        check_reviews(reviews)
    memory = [] if existing is None else existing
    author = validate_memory(memory)
    patches = {p["patch_hash"]: p for p in plan_doc["patches"]}
    for review in reviews:
        patch = patches.get(review["patch_hash"])
        if not patch or patch["span"] != review["span"]:
            raise KGECError("Feedback references stale patch")
        if author and patch["voice_measure"].get("author_id") not in (None, author):
            raise KGECError("Memory belongs to another author")
    rejected = {
        (r["patch_hash"], r["span"]) for r in reviews if r["decision"] == "reject"
    }
    memory = [m for m in memory if (m["patch_hash"], m["span"]) not in rejected]
    for r in reviews:
        if (
            r["role"] != "author"
            or r["decision"] != "approve"
            or not r.get("preference")
        ):
            continue
        p = patches[r["patch_hash"]]
        if (r["patch_hash"], r["span"]) in rejected:
            continue
        owner = p["voice_measure"].get("author_id") or r["reviewer"]
        if owner != r["reviewer"] or (author and author != owner):
            raise KGECError("Author feedback mismatch")
        author = owner
        row = {
            "patch_hash": r["patch_hash"],
            "span": r["span"],
            "role": p["voice_measure"]["role"],
            "author": owner,
            "preference": r["preference"],
            "provenance": PROVENANCE,
            "timestamp": r["timestamp"],
        }
        if not any(
            m["patch_hash"] == row["patch_hash"]
            and m["preference"] == row["preference"]
            for m in memory
        ):
            row["record_hash"] = fingerprint(row)
            memory.append(row)
    validate_memory(memory)
    return memory


def attach_preferences(profile, memory):
    if profile:
        validate_profile(profile)
    author = validate_memory(memory, profile.get("author_id"))
    if not author:
        return {}
    if not profile:
        return _assemble(
            author, [], [], 0, {"author_id": author, "roles": {}}, memory, 1, None
        )
    if profile["memory"] == memory:
        return profile
    return _assemble(
        author,
        profile["training"],
        profile["heldout"],
        profile["excluded"],
        profile["rules"],
        memory,
        profile["revision"] + 1,
        profile["profile_hash"],
    )
