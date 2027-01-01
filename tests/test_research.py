import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from kgec.compiler import plan, validate_plan
from kgec.graph import Graph, ingest, review_annotations
from kgec.guards import test as guard
from kgec.providers import Replay
from kgec.research import conflicts, extract, query, visualization
from kgec.util import KGECError, fingerprint, save

A = "b:01:00"
B = "b:01:01"
S = "Sample A weighed 10 kg under dry conditions [7, 9]."
T = "Sample B weighed 20 kg under dry conditions [8]."


class Research(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "sample.txt"
        self.path.write_text(S + " Further discussion follows.\n\n" + T)
        self.draft = extract(ingest(self.path))

    def graph(self):
        return ingest(self.path, review_annotations(self.path, self.draft, "fixture"))

    def candidate(self, g, text):
        return plan(g, self.path, Replay({"candidates": {A: {"html": text}}}))

    def test_unreviewed(self):
        self.assertEqual(self.draft["status"], "UNREVIEWED_ANNOTATION_SUGGESTIONS")
        with self.assertRaises(KGECError):
            ingest(self.path, self.draft)

    def test_units_untyped(self):
        self.assertFalse(all(guard("A used 10 kg.", "A used 10 mg.")[0].values()))

    def test_binding(self):
        g = self.graph()
        for old, new in [
            ("kg", "mg"),
            ("A", "B"),
            ("dry", "wet"),
            ("weighed", "did not weigh"),
            ("[7, 9]", "[9, 7]"),
        ]:
            with self.subTest(old=old):
                self.assertFalse(self.candidate(g, S.replace(old, new))["patches"])
        self.assertTrue(self.candidate(g, S + " Discussion follows.")["patches"])

    def test_typed_roundtrip(self):
        g = self.graph()
        out = self.path.with_suffix(".json")
        save(out, g.raw)
        self.assertEqual(Graph.read(out).hash, g.hash)
        kinds = {n["type"] for n in g.nodes.values()}
        self.assertTrue(
            {
                "quantity",
                "unit",
                "condition",
                "citation",
                "sentence",
                "paragraph",
                "claim_obligation",
                "entity",
            }
            <= kinds
        )
        self.assertEqual(query(g, kind="citation")["nodes"][0]["keys"], ["7", "9"])
        for n in g.nodes.values():
            if "anchor" in n:
                a = n["anchor"]
                self.assertEqual(
                    g.nodes[a["span"]]["text"][a["start"] : a["end"]], n["text"]
                )

    def test_wrong_unit(self):
        self.draft["annotations"][A]["claims"][0]["fact"]["unit"] = "mg"
        with self.assertRaises(KGECError):
            self.graph()

    def test_tamper(self):
        raw = copy.deepcopy(self.graph().raw)
        next(n for n in raw["nodes"] if n["type"] == "unit")["text"] = "mg"
        with self.assertRaises(KGECError):
            Graph(raw)

    def test_inconsistent_measurements(self):
        self.path.write_text(S + "\n\n" + S.replace("10", "11"))
        self.draft = extract(ingest(self.path))
        g = self.graph()
        self.assertEqual(len(conflicts(g)), 1)
        provider = Mock()
        p = plan(g, self.path, provider)
        self.assertFalse(p["patches"])
        provider.propose.assert_not_called()

    def test_distinct_conditions(self):
        self.path.write_text(S + "\n\n" + S.replace("dry", "wet").replace("10", "11"))
        self.draft = extract(ingest(self.path))
        self.assertFalse(conflicts(self.graph()))

    def test_evidence(self):
        c = self.draft["annotations"][A]["claims"][0]
        c["evidence"] = [{"span": B, "quote": T}]
        g = self.graph()
        self.assertIn(B, {n["id"] for n in g.context(A)["nodes"]})
        c["evidence"][0]["quote"] = "missing"
        with self.assertRaises(KGECError):
            self.graph()

    def test_validate_again(self):
        g = self.graph()
        p = self.candidate(g, S + " Discussion follows.")
        row = p["patches"][0]
        row["html"] = row["text"] = row["text"].replace("kg", "mg")
        row["patch_hash"] = fingerprint(
            {k: v for k, v in row.items() if k != "patch_hash"}
        )
        p["decisions"][0]["patch_hash"] = row["patch_hash"]
        with self.assertRaises(KGECError):
            validate_plan(g, self.path, p)

    def test_query(self):
        g = self.graph()
        q = query(g, start="claim:b:01:00:0", depth=1, relation="HAS_QUANTITY")
        self.assertEqual(len(q["nodes"]), 2)
        self.assertEqual(len(q["edges"]), 1)
        v = visualization(g)
        self.assertEqual(len(v["elements"]["nodes"]), len(g.nodes))
        self.assertEqual(len(v["elements"]["edges"]), len(g.raw["edges"]))

    def test_science_mutations(self):
        from kgec.evaluate import mutations

        r = mutations()["scientific"]
        self.assertEqual(r["total"], 20)
        self.assertEqual(
            r["correct"],
            20,
            [v for v in r["cases"] if v["expected_accept"] != v["actual_accept"]],
        )

    def test_screening_benchmark(self):
        from kgec.evaluate import mutations

        r = mutations()["screening"]
        self.assertEqual(r["total"], 11)
        self.assertEqual(r["correct"], 11, [c for c in r["cases"] if not c["correct"]])

    def test_shared_concept(self):
        self.path.write_text(S + "\n\n" + S.replace("dry", "wet"))
        self.draft = extract(ingest(self.path))
        g = self.graph()
        concepts = query(g, kind="concept")["nodes"]
        self.assertEqual(len(concepts), 1)
        self.assertEqual(len(g.inc[concepts[0]["id"]]), 2)
        ids = {n["id"] for n in g.context(A)["nodes"]}
        self.assertIn(concepts[0]["id"], ids)
        self.assertNotIn(B, ids)

    def test_reversed_comparison(self):
        c = "Method A used 10% fewer tokens than Method B under dry conditions [7]."
        self.path.write_text(c + "\n\n" + c.replace("fewer", "more"))
        self.draft = extract(ingest(self.path))
        g = self.graph()
        self.assertEqual(conflicts(g)[0]["reason"], "direction")
        self.assertEqual(len(query(g, relation="COMPARED_WITH")["edges"]), 2)

    def test_duplicate_quote(self):
        self.path.write_text(S + " " + S)
        self.assertEqual(extract(ingest(self.path))["annotations"], {})
        draft = {A: {"claims": [self.draft["annotations"][A]["claims"][0]]}}
        with self.assertRaises(KGECError):
            review_annotations(self.path, draft, "fixture")

    def test_wrong_citation_binding(self):
        self.draft["annotations"][A]["claims"][0]["fact"]["citations"] = ["9", "7"]
        with self.assertRaises(KGECError):
            self.graph()

    def test_tags(self):
        a = self.draft["annotations"][A]
        a["tags"] = [
            {"type": "limitation", "quote": "Further discussion follows."},
            {"type": "concept", "quote": "Sample A"},
        ]
        g = self.graph()
        self.assertEqual(len(query(g, kind="limitation")["nodes"]), 1)
        self.assertFalse(self.candidate(g, S + " No limitations.")["patches"])

    def test_evidence_protected(self):
        self.path.write_text(S + "\n\n" + T + " Recorded by Lee.")
        self.draft = extract(ingest(self.path))
        self.draft["annotations"][A]["claims"][0]["evidence"] = [
            {"span": B, "quote": "Recorded by Lee."}
        ]
        g = self.graph()
        p = plan(
            g, self.path, Replay({"candidates": {B: {"html": T + " Recorded by Kim."}}})
        )
        self.assertFalse(p["patches"])

    def test_no_reference_extraction(self):
        self.path.write_text("References\n\n" + T)
        self.assertEqual(extract(ingest(self.path))["annotations"], {})

    def test_removed_edge(self):
        raw = copy.deepcopy(self.graph().raw)
        raw["edges"] = [e for e in raw["edges"] if e["type"] != "MEASURED_IN"]
        with self.assertRaises(KGECError):
            Graph(raw)

    def test_cli_binding(self):
        from kgec.cli import main

        src = str(self.path)
        graph = src + ".graph"
        report = src + ".report"
        save(graph, self.graph().raw)
        self.path.write_text("stale")
        for cmd in ("visualize", "query", "conflicts"):
            self.assertEqual(main([cmd, src, graph, report]), 2)
            self.assertFalse(Path(report).exists())

    def test_query_bounds(self):
        g = self.graph()
        with self.assertRaises(KGECError):
            query(g, start=A, depth=100)
        with self.assertRaises(KGECError):
            query(g, start="unknown")

    def test_compound_units(self):
        self.assertFalse(all(guard("Speed was 8 m/s.", "Speed was 8 m/h.")[0].values()))
        self.assertFalse(all(guard("Area was 8 m².", "Area was 8 m³.")[0].values()))

    def test_inverted_comparator(self):
        first = "A used 10% fewer tokens than B."
        self.path.write_text(first + "\n\nB used 10% fewer tokens than A.")
        self.draft = extract(ingest(self.path))
        self.assertEqual(conflicts(self.graph())[0]["reason"], "direction")
        self.path.write_text(first + "\n\nB used 11% more tokens than A.")
        self.draft = extract(ingest(self.path))
        self.assertFalse(conflicts(self.graph()))

    def test_protected_table(self):
        self.path.write_text(S + "\n\nTable 1. Reference values.")
        self.draft = extract(ingest(self.path))
        self.draft["annotations"][A]["claims"][0]["evidence"] = [
            {"span": B, "quote": "Reference values."}
        ]
        g = self.graph()
        self.assertEqual(query(g, kind="table")["nodes"][0]["anchor"]["span"], B)
        self.assertTrue(g.nodes[B]["protected"])
        self.assertIn(B, {n["id"] for n in g.context(A)["nodes"]})

    def test_equation_inventory(self):
        self.path.write_text(r"\begin{equation}x=1\end{equation}")
        g = ingest(self.path)
        self.assertEqual(len(query(g, kind="equation")["nodes"]), 1)
        self.assertFalse(g.eligible)
