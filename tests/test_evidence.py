import tempfile
import unittest
from pathlib import Path

from kgec.cli import main
from kgec.evidence import Index, analyze, frame, verify
from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.util import KGECError, fingerprint, load

A, B, C = "b:01:00", "b:01:01", "b:01:02"
CLAIM = "Under dry conditions, caching may reduce network latency [7]."
MATCH = "Network delay decreased with caching under dry conditions [7]."


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "sample.md"
        self.graph = self.source(CLAIM, MATCH, "Latency was measured separately.")

    def source(self, *blocks):
        self.src.write_text("\n\n".join(blocks))
        return ingest(self.src)

    def test_frame(self):
        f = frame(CLAIM)
        self.assertEqual(f["subject"], "caching")
        self.assertEqual(f["relation"], "decrease")
        self.assertEqual(f["object"], "network latency")
        self.assertEqual(f["modality"], ["may"])
        self.assertEqual(f["conditions"], ["Under dry conditions"])
        self.assertEqual(f["citations"], ["7"])

    def test_disambiguate(self):
        self.assertEqual(
            frame("Stress is associated with delay.")["relation"], "association"
        )
        self.assertEqual(frame("Stress causes delay.")["relation"], "cause")
        self.assertTrue(frame("Stress does not cause delay.")["negated"])

    def test_ranking(self):
        hit = Index(self.graph).search(A, CLAIM)[0]
        self.assertEqual(hit["span"], B)
        self.assertEqual(hit["quote"], MATCH)
        self.assertIn("latency", hit["concepts"])
        self.assertIn("7", hit["citations"])
        self.assertIn("modality", hit["flags"])
        self.assertEqual(self.graph.nodes[B]["text"][hit["start"] : hit["end"]], MATCH)

    def test_examples(self):
        path = Path("examples/paragraphs.md")
        result = analyze(path)
        self.assertEqual(
            [c["candidates"][0]["span"] for c in result["claims"]],
            ["b:01:03", "b:01:04"],
        )
        self.assertFalse(any(c["linked"] for c in result["claims"]))

    def test_exclusions(self):
        g = self.source(
            CLAIM,
            CLAIM,
            MATCH + " " + MATCH,
            "Other prose [7].",
            "## References",
            MATCH,
        )
        self.assertFalse(Index(g).search(A, CLAIM))

    def test_no_false_support(self):
        g = self.source(
            CLAIM,
            "Caching does not reduce network latency.",
            "Caching increases network latency under wet conditions.",
        )
        hits = {x["span"]: x for x in Index(g).search(A, CLAIM)}
        self.assertIn("negation", hits[B]["flags"])
        self.assertIn("direction", hits[C]["flags"])
        self.assertIn("condition", hits[C]["flags"])
        self.assertEqual(g.eligible, [])

    def test_reversed_roles(self):
        g = self.source("Rain causes flooding.", "Flooding causes rain.")
        self.assertIn(
            "reversed_roles", Index(g).search(A, g.nodes[A]["text"])[0]["flags"]
        )

    def test_measurements(self):
        a = "Trial A lasted 20 ms."
        g = self.source(a, "Trial A lasted 25 ms.", "Trial A lasted 20 s.")
        hits = {x["span"]: x for x in Index(g).search(A, a)}
        self.assertIn("value", hits[B]["flags"])
        self.assertIn("unit", hits[C]["flags"])

    def test_graph(self):
        g = self.source(
            "Trial A lasted 20 ms [1].",
            "Trial A lasted 25 ms [1].",
            "Table 1. Trial A elapsed time was recorded.",
        )
        notes = extract(g)
        for key in [A, B]:
            notes["annotations"][key]["claims"][0]["evidence"] = [
                {"span": C, "quote": "Trial A elapsed time was recorded."}
            ]
        reviewed = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        focused = analyze(self.src, reviewed, span=A)
        self.assertIn("claim:" + B + ":0", focused["related"])
        before = fingerprint(reviewed.raw)
        result = analyze(self.src, reviewed)
        self.assertEqual(result["claims"][0]["linked"][0]["span"], C)
        self.assertTrue(
            {"SHARED_EVIDENCE", "SHARED_CITATION", "CONTRADICTS"}
            <= {e["type"] for e in result["connections"]}
        )
        self.assertEqual(before, fingerprint(reviewed.raw))
        self.assertTrue(verify(self.src, result, reviewed))

    def test_no_fabrication(self):
        with self.assertRaises(KGECError):
            Index(self.graph).search(A, "Fabricated quote.")
        with self.assertRaises(KGECError):
            analyze(self.src, limit=0)
        with self.assertRaises(KGECError):
            analyze(self.src, span="unknown")

    def test_stale_and_tampered(self):
        result = analyze(self.src)
        result["claims"][0]["candidates"][0]["quote"] = "fake"
        with self.assertRaises(KGECError):
            verify(self.src, result)
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            analyze(self.src, self.graph)

    def test_cli(self):
        path = self.src.with_suffix(".json")
        command = ["evidence", str(self.src), str(path), "--span", A, "--limit", "1"]
        self.assertEqual(main(command), 0)
        self.assertEqual(len(load(path)["claims"]), 1)
        self.assertEqual(main(command), 2)
        self.assertEqual(main(["verify-evidence", str(self.src), str(path)]), 0)

    def test_passive_alignment(self):
        f = frame("Network latency was reduced by caching.")
        self.assertEqual(
            (f["subject"], f["relation"], f["object"]),
            ("caching", "decrease", "Network latency"),
        )

    def test_shared_concepts_and_linked_disagreements(self):
        g = self.source(
            "Trial A lasted 20 ms.",
            "Trial A lasted 20 ms under dry conditions.",
            "Table 1. Trial A lasted 22 ms.",
        )
        notes = extract(g)
        for item in notes["annotations"].values():
            item["claims"][0]["evidence"] = [
                {"span": C, "quote": "Trial A lasted 22 ms."}
            ]
        reviewed = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        result = analyze(self.src, reviewed)
        self.assertIn("SHARED_CONCEPT", {e["type"] for e in result["connections"]})
        self.assertIn("value", result["claims"][0]["linked"][0]["flags"])
        self.assertFalse(
            result["claims"][0]["candidates"]
            and result["claims"][0]["candidates"][0]["span"] == C
        )

    def test_no_duplicate_claim_candidate_despite_citation(self):
        g = self.source(CLAIM, CLAIM.replace("[7]", "[8]"))
        self.assertFalse(Index(g).search(A, CLAIM))

    def test_immutable_and_repeatable(self):
        self.assertEqual(analyze(self.src), analyze(self.src))
        with self.assertRaises(KGECError):
            analyze(self.src, max_spans=1)
        with self.assertRaises(KGECError):
            analyze(self.src, max_chars=10)
        result = analyze(self.src)
        result["claims"][0]["candidates"][0]["flags"] = []
        result["report_hash"] = fingerprint(
            {k: v for k, v in result.items() if k != "report_hash"}
        )
        with self.assertRaises(KGECError):
            verify(self.src, result)

    def test_conditions_alone_are_not_evidence(self):
        for c in analyze(Path("examples/paragraphs.md"))["claims"]:
            self.assertEqual(len(c["candidates"]), 1)

    def test_reviewed_neighbors_outside_snapshot(self):
        from kgec.evidence import neighborhood

        g = self.source("Trial A lasted 20 ms.", "Trial A lasted 25 ms.")
        reviewed = ingest(self.src, review_annotations(self.src, extract(g), "fixture"))
        result = neighborhood(reviewed, ["claim:" + A + ":0"])
        self.assertEqual(
            result["related"]["claim:" + B + ":0"], "Trial A lasted 25 ms."
        )
        self.assertIn("CONTRADICTS", {edge["type"] for edge in result["connections"]})
