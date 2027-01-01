import tempfile
import unittest
from pathlib import Path

from kgec.access import Access, create
from kgec.annotation import Desk, verify_bundle
from kgec.graph import ingest
from kgec.research import extract
from kgec.subgraphs import build
from kgec.util import KGECError, load

S = "A registry is defined as a curated collection of records [7]."
T = "The study is limited by uneven sampling."
E = "Table 1. The catalogue contains curated records."
A, B, C = "b:01:00", "b:01:01", "b:01:02"


class Annotation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory()
        path = Path(cls.base.name) / "accounts.json"
        create(path, "Ada", "one private example", "Rae", "two private examples")
        cls.access = Access(path)
        cls.author = cls.access.login("Ada", "one private example")
        cls.tech = cls.access.login("Rae", "two private examples")

    @classmethod
    def tearDownClass(cls):
        cls.base.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "paper.md"
        self.src.write_text(
            f"{S}\n\n{T}\n\n{E}\n\n## References\n\nRecords must be curated by trained staff."
        )
        self.app = self.open()
        self.choice = {
            "quote": S,
            "category": "definition",
            "evidence": [
                {"span": C, "quote": "The catalogue contains curated records."}
            ],
        }

    def open(self):
        return Desk(self.src, self.root / "project", self.access)

    def act(self, action, key=A, tech=False, **kw):
        return self.app.run(
            {"action": action, "key": key, "version": self.app.version, **kw},
            session=self.tech if tech else self.author,
        )

    def submit(self):
        return self.act("select", claims=[self.choice])

    def approve(self):
        self.submit()
        return self.act("accept", tech=True, reason="Table supports the definition.")

    def test_library_checkpoint(self):
        from kgec.literature import Library

        folder = self.root / "literature"
        library = Library({"works": []})
        self.app = Desk(self.src, folder, self.access, library=library)
        self.assertEqual(
            self.act("view")["options"][0]["citations"][0]["status"], "UNMAPPED"
        )
        self.submit()
        self.assertEqual(
            self.act("view", tech=True)["options"][0]["citations"][0]["status"],
            "UNMAPPED",
        )
        with self.assertRaises(KGECError):
            Desk(self.src, folder, self.access)

    def test_qualitative(self):
        data = extract(ingest(self.src))["annotations"]
        self.assertEqual(set(data), {A, B})
        self.assertEqual(data[A]["claims"][0]["category"], "definition")
        self.assertEqual(data[B]["claims"][0]["category"], "limitation")
        self.assertEqual(data[A]["claims"][0]["quote"], S)

    def test_review_graph(self):
        self.approve()
        self.app = self.open()
        folder = self.app.root / self.act("export")["exported"]
        g = verify_bundle(folder, self.src, self.access)
        self.assertEqual([x["id"] for x in g.eligible], [A])
        self.assertEqual(build(g, self.src, A)["status"], "READY_TO_DRAFT")
        self.assertIn("DEFINES", {e["type"] for e in g.out[A]})
        self.assertTrue(
            {"DERIVED_FROM", "CITES", "SUPPORTED_BY"}
            <= {e["type"] for e in g.out["claim:" + A + ":0"]}
        )
        self.assertEqual(load(folder / "summary.json")["accepted"], 1)
        (folder / "graph.json").write_text("{}")
        with self.assertRaises(KGECError):
            verify_bundle(folder, self.src, self.access)

    def test_no_auto_accept(self):
        self.submit()
        with self.assertRaises(KGECError):
            self.act("export")
        with self.assertRaises(KGECError):
            self.act("accept", reason="I agree")
        with self.assertRaises(KGECError):
            self.act("select", claims=[self.choice], tech=True)

    def test_changes_invalidate(self):
        self.approve()
        self.choice["category"] = "interpretation"
        self.submit()
        with self.assertRaises(KGECError):
            self.act("export")

    def test_return_for_correction(self):
        self.submit()
        self.act("return", tech=True, reason="Insufficient context.")
        with self.assertRaises(KGECError):
            self.act("export")
        self.assertEqual(self.act("view")["entry"]["reason"], "Insufficient context.")

    def test_evidence(self):
        for evidence in [
            [],
            [{"span": C, "quote": "absent"}],
            [{"span": A, "quote": S}],
        ]:
            with self.assertRaises(KGECError):
                self.act("select", claims=[{**self.choice, "evidence": evidence}])

    def test_untrusted_selection(self):
        for claims in [
            [self.choice, self.choice],
            [{**self.choice, "quote": "Invented."}],
            [{**self.choice, "assertion": "Other"}],
        ]:
            with self.assertRaises(KGECError):
                self.act("select", claims=claims)
        with self.assertRaises(KGECError):
            self.act("select", C, claims=[self.choice])

    def test_stale(self):
        old = self.open()
        self.submit()
        with self.assertRaises(KGECError):
            old.run({"action": "skip", "key": A, "version": 0}, session=self.author)
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            self.act("view")

    def test_skipped_and_manual(self):
        self.act("skip", B)
        self.assertEqual(self.act("view", B)["entry"]["status"], "skipped")
        self.assertEqual(
            self.act(
                "select", B, claims=[{**self.choice, "quote": T, "category": "manual"}]
            )["entry"]["status"],
            "submitted",
        )

    def test_no_ambiguous_or_questions(self):
        self.src.write_text(
            S
            + " "
            + S
            + "\n\nShould users publish all data?\n\nTable 1. Data must be shared."
        )
        self.assertFalse(extract(ingest(self.src))["annotations"])

    def test_modality(self):
        self.src.write_text(
            "Records should remain accessible after archival. The results suggest that coverage may improve."
        )
        cs = extract(ingest(self.src))["annotations"][A]["claims"]
        self.assertEqual(
            [c["category"] for c in cs], ["recommendation", "interpretation"]
        )
        self.assertIn("may", cs[1]["quote"])

    def test_resource_definition_and_legacy_mode(self):
        self.src.write_text(
            "DataHub is a curated data archive for observations. Trial A lasted 20 ms."
        )
        g = ingest(self.src)
        claims = extract(g)["annotations"][A]["claims"]
        self.assertEqual(claims[0]["category"], "definition")
        self.assertEqual(
            extract(g, quantitative_only=True)["annotations"][A]["claims"], claims[1:]
        )

    def test_no_abbreviated_fragment(self):
        self.src.write_text(
            "Smith et al. suggest that timing may change. We hypothesize that reporting improves."
        )
        claims = extract(ingest(self.src))["annotations"][A]["claims"]
        self.assertEqual([c["category"] for c in claims], ["hypothesis"])

    def test_retyped_measurement_blocked(self):
        self.src.write_text("Trial A lasted 20 ms.\n\nTable 1. Elapsed time was 20 ms.")
        self.app = Desk(self.src, self.root / "second", self.access)
        row = {
            "quote": "Trial A lasted 20 ms.",
            "category": "manual",
            "evidence": [{"span": B, "quote": "20 ms"}],
        }
        with self.assertRaises(KGECError):
            self.act("select", claims=[row])
        result = self.act("select", claims=[{**row, "category": "measurement"}])
        self.assertEqual(
            result["entry"]["annotation"]["claims"][0]["fact"]["unit"], "ms"
        )

    def test_retrieval_is_advisory(self):
        result = self.act("view")
        option = result["options"][0]
        self.assertEqual(option["frame"]["relation"], "define")
        self.assertEqual(option["candidates"][0]["span"], C)
        self.assertEqual(result["entry"], {})
        self.assertEqual(self.app.version, 0)
        self.submit()
        decision = self.act("view", tech=True)
        self.assertEqual(decision["entry"]["status"], "submitted")
        self.assertIn("flags", decision["checks"][0][0])
