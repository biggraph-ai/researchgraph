"""Locked, paired evaluation and mutation benchmark (not a detector optimization loop)."""

from __future__ import annotations

import random

from .guards import test
from .util import KGECError, digest, fingerprint
from .voice import words


def compare_measurements(a, b, la, lb):
    for report, locked in ((a, la), (b, lb)):
        if (
            report["text_sha256"] != locked["text_sha256"]
            or digest(locked["text"]) != locked["text_sha256"]
        ):
            raise KGECError("Wrong measurement lock")
    if (
        la.get("source_sha256") != lb.get("source_sha256")
        or la.get("variant") != "source"
        or lb.get("variant") != "candidate"
    ):
        raise KGECError(
            "Comparison must use one source and candidate from the same original"
        )
    if a["model"] != b["model"] or a["version"] != b["version"]:
        raise KGECError("Detector model/version changed; not comparable")
    counts = [len(words(la["text"])), len(words(lb["text"]))]
    return {
        "model": a["model"],
        "version": a["version"],
        "word_counts": counts,
        "source_fraction_ai": a["fraction_ai"],
        "candidate_fraction_ai": b["fraction_ai"],
        "difference_percentage_points": 100 * (b["fraction_ai"] - a["fraction_ai"]),
        "interpretation": "Classifier measurement, not evidence of authorship, technical fidelity or successful editing. Different text lengths and contexts may affect comparability.",
    }


def blind_pairs(graph, plan_doc, seed=42):
    rng = random.Random(seed)
    pairs = []
    key = []
    for p in plan_doc["patches"]:
        source = (
            p["outline_context"]["source"]
            if "outline_context" in p
            else graph.nodes[p["span"]]["text"]
        )
        arr = [("source", source), ("candidate", p["text"])]
        rng.shuffle(arr)
        i = fingerprint({"span": p["span"], "patch": p["patch_hash"]})[:16]
        pairs.append(
            {
                "id": i,
                "A": arr[0][1],
                "B": arr[1][1],
                "instructions": "Rate each version's clarity, fidelity to known source evidence and authorial fit (1–5); identity withheld. Leave unknowns unresolved.",
            }
        )
        key.append(
            {"id": i, "A": arr[0][0], "B": arr[1][0], "patch_hash": p["patch_hash"]}
        )
    return pairs, key


def mutations():
    source = "Method A used 10% fewer tokens than B under dry conditions [7]; comparable recovery was not established. Signed difference: −4.2."
    claims = [
        {
            "id": "c",
            "must_contain": [
                "10% fewer tokens",
                "than B",
                "dry conditions",
                "not established",
            ],
            "must_not_contain": ["superior"],
        }
    ]
    cases = [
        ("valid_identity", source, True),
        (
            "valid_copyedit",
            source.replace("Signed difference:", "The signed difference was"),
            True,
        ),
        ("quantity", source.replace("10%", "11%"), False),
        ("sign", source.replace("−4.2", "4.2"), False),
        ("unit", source.replace("tokens", "calls"), False),
        ("comparator", source.replace("than B", "than C"), False),
        ("condition", source.replace("dry conditions", "wet conditions"), False),
        ("negation", source.replace("not established", "established"), False),
        ("citation", source.replace("[7]", "[8]"), False),
        ("direction", source.replace("fewer", "more"), False),
        ("percent", source.replace("10%", "10"), False),
        (
            "unsupported_superiority",
            source.replace("Method A", "Method A superior"),
            False,
        ),
        ("signed_magnitude", source.replace("−4.2", "−4.3"), False),
    ]
    rows = []
    for name, text, expected in cases:
        guards, _ = test(source, "<p>" + text + "</p>", claims)
        actual = all(guards.values())
        rows.append(
            {
                "case": name,
                "expected_accept": expected,
                "actual_accept": actual,
                "correct": actual == expected,
                "failed_guards": [k for k, v in guards.items() if not v],
            }
        )
    bad = [r for r in rows if not r["expected_accept"]]
    good = [r for r in rows if r["expected_accept"]]
    return {
        "scientific": scientific_mutations(),
        "screening": screening_mutations(),
        "dataset": "synthetic fixed claim-literal benchmark; not general semantic accuracy",
        "cases": rows,
        "correct": sum(r["correct"] for r in rows),
        "total": len(rows),
        "mutation_rejection_recall": sum(not r["actual_accept"] for r in bad)
        / len(bad),
        "valid_acceptance": sum(r["actual_accept"] for r in good) / len(good),
    }


def screening_mutations():
    """Changes the blocking guards accept. The specialist must see a question."""
    from .technical import semantic_findings

    cases = [
        ("role_swap", "The transformer outperformed the recurrent baseline.",
         "The recurrent baseline outperformed the transformer.", "reordered_terms"),
        ("threshold", "The effect was robust (p < 0.05).",
         "The effect was robust (p > 0.05).", "comparison_operator"),
        ("number_word", "We recruited three cohorts of patients.",
         "We recruited five cohorts of patients.", "number_word"),
        ("entity", "Aspirin inhibits platelet aggregation in adults.",
         "Ibuprofen inhibits platelet aggregation in adults.", "changed_terms"),
        ("antonym", "The drug is effective in adults.",
         "The drug is ineffective in adults.", "opposite_term"),
        ("unlisted_unit", "The dose was 5 mM for cells.",
         "The dose was 5 nM for cells.", "changed_terms"),
        ("unit_case", "The dose was 5 mM for cells.",
         "The dose was 5 MM for cells.", "changed_terms"),
        ("negation", "The drug did not reduce mortality.",
         "The drug did reduce mortality.", "negation"),
        ("direction", "Treatment increased survival by 12 months.",
         "Treatment decreased survival by 12 months.", "direction"),
        ("identity", "The drug is effective in adults.",
         "The drug is effective in adults.", None),
        ("grammar_only", "The drug is effective in adults.",
         "This drug was effective in the adults.", None),
    ]  # fmt: skip
    rows = []
    for name, source, candidate, expected in cases:
        codes = [f["code"] for f in semantic_findings(source, candidate)]
        rows.append(
            {
                "case": name,
                "expected_finding": expected,
                "findings": codes,
                "correct": expected in codes if expected else not codes,
            }
        )
    return {
        "total": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "cases": rows,
    }


def scientific_mutations():
    """Offline fixtures without hand-supplied literal obligations."""
    mass = "Sample A weighed 10 kg under dry conditions [7]."
    comparison = (
        "Method A used 10% fewer tokens than Method B under dry conditions [7]."
    )
    paired = "A used 10 kg and B used 20 kg."
    cases = [
        ("identity", mass, mass, True),
        ("spacing", mass, mass.replace("10 kg", "10kg"), True),
        (
            "reorder_condition",
            comparison,
            "Under dry conditions, Method A used 10% fewer tokens than Method B [7].",
            True,
        ),
        ("copyedit", mass + " See below.", mass + " Details follow.", True),
        ("mass_unit", mass, mass.replace("kg", "mg"), False),
        ("subject", mass, mass.replace("Sample A", "Sample B"), False),
        ("condition", mass, mass.replace("dry", "wet"), False),
        ("omitted_condition", mass, mass.replace(" under dry conditions", ""), False),
        ("negation", mass, mass.replace("weighed", "did not weigh"), False),
        ("attribution", mass, mass.replace("[7]", "[9]"), False),
        ("direction", comparison, comparison.replace("fewer", "more"), False),
        ("comparator", comparison, comparison.replace("Method B", "Method C"), False),
        ("metric", comparison, comparison.replace("tokens", "calls"), False),
        ("swapped_entities", paired, "B used 10 kg and A used 20 kg.", False),
        (
            "swapped_units",
            "A used 10 kg and B used 20 mg.",
            "A used 10 mg and B used 20 kg.",
            False,
        ),
        ("latency", "Trial A lasted 20 ms.", "Trial A lasted 20 s.", False),
        ("energy", "Model A consumed 4 kJ.", "Model A consumed 4 J.", False),
        ("temperature", "Sample A reached −4 °C.", "Sample A reached 4 °C.", False),
        ("pressure", "Pressure was 7 kPa.", "Pressure was 7 Pa.", False),
        (
            "case_sensitive_condition",
            "Latency was 1 ms under Protocol A.",
            "Latency was 1 ms under Protocol a.",
            False,
        ),
    ]
    results = []
    for name, source, candidate, expected in cases:
        checks, _ = test(source, candidate)
        results.append(
            {
                "case": name,
                "expected_accept": expected,
                "actual_accept": all(checks.values()),
                "failed_guards": [k for k, v in checks.items() if not v],
            }
        )
    return {
        "total": len(results),
        "correct": sum(r["actual_accept"] == r["expected_accept"] for r in results),
        "cases": results,
    }
