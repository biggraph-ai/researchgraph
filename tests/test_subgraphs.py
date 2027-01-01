import copy
import tempfile
import unittest
from pathlib import Path

from kgec.cli import main
from kgec.graph import Graph, ingest, review_annotations
from kgec.research import extract
from kgec.subgraphs import brief, build, impact, inspect, validate
from kgec.util import KGECError, fingerprint, load, save

A, B, C, D = [f"b:01:0{i}" for i in range(1, 5)]
CA, CB, CC = [f"claim:{s}:0" for s in (A, B, C)]


class Paragraphs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "paper.md"
        self.src.write_text(
            "# Results\n\nA used 10 kg under dry conditions [7].\n\nB lasted 20 ms [8].\n\nC weighed 5 g.\n\nTable 1. First. Second. Third."
        )
        self.data = extract(ingest(self.src))
        self.notes = self.data["annotations"]
        for sid, q in zip((A, B, C), ("First.", "Second.", "Third."), strict=True):
            self.notes[sid]["claims"][0]["evidence"] = [{"span": D, "quote": q}]
        self.g = self.graph()
        self.outline = {
            "schema": "KGEC-outline-3.3",
            "source_sha256": self.g.raw["source_sha256"],
            "paragraphs": [
                {
                    "id": f"P{i}",
                    "section": "Analysis",
                    "objective": f"Explain result {i}",
                    "role": "results",
                    "claims": [c],
                    "depends_on": [f"P{i - 1}"] if i else [],
                }
                for i, c in enumerate([CA, CB, CC])
            ],
        }

    def graph(self):
        return ingest(self.src, review_annotations(self.src, self.data, "fixture"))

    def test_manuscript(self):
        p = build(self.g, self.src, B)
        self.assertEqual(p["status"], "READY_TO_DRAFT")
        self.assertEqual(p["claims"], [CB])
        self.assertEqual(p["section"], "# Results")
        self.assertEqual(p["previous"]["id"], A)
        self.assertEqual(p["following"]["id"], C)
        self.assertEqual(build(self.g, self.src, p["paragraph_id"]), p)
        self.assertTrue(validate(self.g, self.src, p))

    def test_required_context(self):
        p = build(self.g, self.src, A)
        ids = {n["id"] for n in p["nodes"]}
        self.assertTrue({A, D, CA} <= ids)
        # A shared evidence table does not make the other claims a dependency.
        self.assertFalse({B, C, CB, CC} & ids)
        self.assertEqual(
            [n["text"] for n in p["nodes"] if n["type"] == "evidence"], ["First."]
        )
        self.assertTrue(all(e["from"] in ids and e["to"] in ids for e in p["edges"]))
        self.assertIn("dry conditions", brief(self.g, self.src, p))
        self.assertIn("First.", brief(self.g, self.src, p))
        self.assertIn(r"\[7\]", brief(self.g, self.src, p))

    def test_missing_evidence(self):
        self.notes[A]["claims"][0].pop("evidence")
        g = self.graph()
        p = build(g, self.src, A)
        self.assertEqual(p["status"], "REVIEW_REQUIRED")
        self.assertIn(CA, p["missing_evidence"])
        with self.assertRaises(KGECError):
            brief(g, self.src, p)

    def test_budget(self):
        with self.assertRaises(KGECError):
            build(self.g, self.src, A, max_chars=50)

    def test_protected(self):
        with self.assertRaises(KGECError):
            build(self.g, self.src, D)
        with self.assertRaises(KGECError):
            build(ingest(self.src), self.src, A)

    def test_outline(self):
        p = build(self.g, self.src, "P2", outline=self.outline)
        self.assertEqual(p["claims"], [CC])
        self.assertEqual({d["id"] for d in p["dependencies"]}, {"P0", "P1"})
        self.assertEqual(p["previous"]["objective"], "Explain result 1")
        self.assertIsNone(p["following"])
        self.assertTrue(validate(self.g, self.src, p, outline=self.outline))
        with self.assertRaises(KGECError):
            validate(self.g, self.src, p)

    def test_cycle(self):
        self.outline["paragraphs"][0]["depends_on"] = ["P2"]
        with self.assertRaises(KGECError):
            build(self.g, self.src, "P2", outline=self.outline)

    def test_stale(self):
        p = build(self.g, self.src, "P2", outline=self.outline)
        self.outline["paragraphs"][0]["objective"] = "changed"
        with self.assertRaises(KGECError):
            validate(self.g, self.src, p, outline=self.outline)

    def test_tamper(self):
        p = build(self.g, self.src, A)
        p["nodes"].pop()
        with self.assertRaises(KGECError):
            inspect(p)
        p["version_hash"] = fingerprint(
            {k: v for k, v in p.items() if k != "version_hash"}
        )
        with self.assertRaises(KGECError):
            validate(self.g, self.src, p)

    def test_revision(self):
        p = build(self.g, self.src, A)
        self.notes[A]["claims"][0]["evidence"][0]["quote"] = "Third."
        g = self.graph()
        with self.assertRaises(KGECError):
            validate(g, self.src, p)
        r = build(g, self.src, A, previous=p)
        self.assertEqual(r["revision"], 2)
        self.assertEqual(r["history"], [p["version_hash"]])
        self.assertTrue(validate(g, self.src, r))
        with self.assertRaises(KGECError):
            build(g, self.src, B, previous=p)

    def test_disconnected(self):
        p = build(self.g, self.src, A)
        raw = copy.deepcopy(self.g.raw)
        raw["nodes"].append({"type": "concept", "title": "Other", "id": "other"})
        self.assertTrue(validate(Graph(raw), self.src, p))

    def test_same_snapshot_after_roundtrip(self):
        p = build(
            self.g,
            self.src,
            A,
            objective="State the result",
            preferences=["Use active voice"],
        )
        out = self.dir / "saved.json"
        save(out, p)
        self.assertEqual(inspect(load(out))["preferences"], ["Use active voice"])
        updated = build(self.g, self.src, A, previous=load(out))
        self.assertEqual(updated["dependency_hash"], p["dependency_hash"])
        self.assertNotEqual(updated["version_hash"], p["version_hash"])
        self.assertIn("Use active voice", brief(self.g, self.src, updated))

    def test_conflicts(self):
        self.src.write_text("A used 10 kg.\n\nA used 20 kg.\n\nTable 1. Values.")
        self.data = extract(ingest(self.src))
        for row in self.data["annotations"].values():
            row["claims"][0]["evidence"] = [{"span": "b:01:02", "quote": "Values."}]
        g = self.graph()
        p = build(g, self.src, "b:01:00")
        self.assertEqual(len(p["conflicts"]), 1)
        self.assertEqual(p["missing_evidence"], [])
        with self.assertRaises(KGECError):
            brief(g, self.src, p)

    def test_stale_source(self):
        p = build(self.g, self.src, A)
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            validate(self.g, self.src, p)
        with self.assertRaises(KGECError):
            build(self.g, self.src, A)

    def test_invalid_outline(self):
        for updates in [
            {"id": "P0"},
            {"claims": ["missing"]},
            {"claims": [A]},
            {"depends_on": ["absent"]},
            {"claims": [CC, CC]},
            {"author_approved": True},
        ]:
            outline = copy.deepcopy(self.outline)
            outline["paragraphs"][2].update(updates)
            with self.subTest(updates=updates), self.assertRaises(KGECError):
                build(self.g, self.src, "P2", outline=outline)
        self.outline["source_sha256"] = "0" * 64
        with self.assertRaises(KGECError):
            build(self.g, self.src, "P2", outline=self.outline)

    def test_prerequisite_evidence(self):
        self.notes[A]["claims"][0].pop("evidence")
        g = self.graph()
        p = build(g, self.src, "P2", outline=self.outline)
        self.assertEqual(p["missing_evidence"], [CA])
        self.assertEqual(p["prerequisite_claims"], [CA, CB])
        with self.assertRaises(KGECError):
            validate(g, self.src, p, outline=self.outline)

    def test_source_dependencies(self):
        for a, b in [(A, B), (B, C), (C, A)]:
            self.notes[a]["links"] = [{"type": "DEPENDS_ON", "to": b}]
        self.notes[C]["claims"][0].pop("evidence")
        g = self.graph()
        p = build(g, self.src, A)
        self.assertEqual(p["depends_on"], [B])
        self.assertEqual(p["prerequisite_claims"], [CB, CC])
        self.assertEqual(p["missing_evidence"], [CC])

    def test_selective_invalidation(self):
        ps = [build(self.g, self.src, f"P{i}", outline=self.outline) for i in range(3)]
        self.outline["paragraphs"][2]["preferences"] = ["Avoid acronyms"]
        result = impact(self.g, self.src, ps, outline=self.outline)
        self.assertEqual(
            [r["status"] for r in result],
            ["READY_TO_DRAFT", "READY_TO_DRAFT", "INVALIDATED"],
        )
        self.outline["paragraphs"][0]["objective"] = "Revised"
        self.assertTrue(
            all(
                r["status"] == "INVALIDATED"
                for r in impact(self.g, self.src, ps, outline=self.outline)
            )
        )

    def test_separate_evidence(self):
        self.src.write_text(self.src.read_text() + "\n\nTable 2. Other.")
        self.data["source_sha256"] = ingest(self.src).raw["source_sha256"]
        self.notes[C]["claims"][0]["evidence"] = [
            {"span": "b:01:05", "quote": "Other."}
        ]
        g = self.graph()
        ps = [build(g, self.src, s) for s in [A, B, C]]
        self.notes[A]["claims"][0]["evidence"][0]["quote"] = "Third."
        rows = impact(self.graph(), self.src, ps)
        self.assertEqual(
            [r["status"] for r in rows],
            # B shares Table 1 with A. Its own claim and evidence did not change.
            ["INVALIDATED", "READY_TO_DRAFT", "READY_TO_DRAFT"],
        )

    def test_escape(self):
        p = build(
            self.g, self.src, A, preferences=["<img src=x> [test](https://example.org)"]
        )
        text = brief(self.g, self.src, p)
        self.assertNotIn("<img", text)
        self.assertNotIn("[test](", text)

    def test_cli(self):
        def cli(*args):
            return main(list(map(str, args)))

        graph = self.dir / "g.json"
        p = self.dir / "p.json"
        out = self.dir / "brief.md"
        report = self.dir / "report.json"
        save(graph, self.g.raw)
        args = ["subgraph", "build", self.src, graph, "--paragraph", A, "--output", p]
        self.assertEqual(cli(*args), 0)
        self.assertEqual(cli(*args), 2)
        self.assertEqual(cli("subgraph", "inspect", p), 0)
        self.assertEqual(cli("subgraph", "validate", self.src, graph, p), 0)
        self.assertEqual(cli("brief", self.src, graph, p, "--output", out), 0)
        self.assertIn("Paragraph writing brief", out.read_text())
        self.assertEqual(
            cli("subgraph", "impact", self.src, graph, p, "--output", report), 0
        )
        self.assertEqual(load(report)[0]["status"], "READY_TO_DRAFT")
        self.assertEqual(cli("brief", self.src, graph, p, "--output", self.src), 2)

    def test_no_blocked_brief(self):
        self.notes[A]["claims"][0].pop("evidence")
        g = self.graph()
        p = self.dir / "p"
        graph = self.dir / "g"
        out = self.dir / "brief.md"
        save(graph, g.raw)
        save(p, build(g, self.src, A))
        self.assertEqual(
            main(["brief", str(self.src), str(graph), str(p), "--output", str(out)]), 2
        )
        self.assertFalse(out.exists())

    def test_recomputed_hashes_cannot_hide_removed_evidence(self):
        p = build(self.g, self.src, A)
        p["edges"] = [e for e in p["edges"] if e["type"] != "SUPPORTED_BY"]
        p["dependency_hash"] = fingerprint(
            {
                k: v
                for k, v in p.items()
                if k not in {"version_hash", "dependency_hash", "history", "revision"}
            }
        )
        p["version_hash"] = fingerprint(
            {k: v for k, v in p.items() if k != "version_hash"}
        )
        inspect(p)
        with self.assertRaises(KGECError):
            validate(self.g, self.src, p)

    def test_outline_can_combine_disconnected_claims(self):
        self.notes[A]["claims"][0]["evidence"] = [{"span": A, "quote": "10 kg"}]
        self.outline["paragraphs"][0]["claims"] = [CA, CC]
        g = self.graph()
        p = build(g, self.src, "P0", outline=self.outline)
        self.assertEqual(p["claims"], [CA, CC])
        self.assertTrue({A, C, D} <= {n["id"] for n in p["nodes"]})
        self.assertIn("Third.", brief(g, self.src, p, outline=self.outline))

    def test_invalid_history(self):
        p = build(self.g, self.src, A)
        p["revision"] = 4
        p["version_hash"] = fingerprint(
            {k: v for k, v in p.items() if k != "version_hash"}
        )
        with self.assertRaises(KGECError):
            inspect(p)
