import tempfile
import unittest
from pathlib import Path

from kgec.graph import ingest, review_annotations
from kgec.research import conflicts
from kgec.science import parse
from kgec.studio import Studio
from kgec.subgraphs import build
from kgec.util import KGECError

PROSE = " This paragraph adds explanatory prose about the experiment and its design."


class SharedContext(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "paper.md"

    def graph(self, quotes, evidence, links=None):
        """Claims come first. Every claim cites its own row of one shared table."""
        table = f"b:01:{len(quotes):02d}"
        self.src.write_text("\n\n".join([q + PROSE for q in quotes] + [evidence]))
        notes = {
            f"b:01:{i:02d}": {
                "claims": [
                    {
                        "assertion": q,
                        "quote": q,
                        "fact": parse(q)[0],
                        "evidence": [{"span": table, "quote": f"Row {i} holds."}],
                    }
                ],
                "links": (links or {}).get(i, []),
            }
            for i, q in enumerate(quotes)
        }
        return ingest(self.src, review_annotations(self.src, notes, "fixture"))

    def paper(self, n, **kw):
        quotes = [f"The model used {i + 1} tokens under setting S{i}." for i in range(n)]
        rows = " ".join(f"Row {i} holds." for i in range(n))
        return self.graph(quotes, "Table 1. " + rows, **kw)

    def act(self, app, action, key, **kw):
        return app.run(dict(action=action, key=key, version=app.version, **kw))

    def test_many_claims_share_subject_and_table(self):
        g = self.paper(200)
        app = Studio(self.src, g, self.root / "project", "Ada")
        text = g.nodes["b:01:00"]["text"].replace("adds", "gives")
        self.act(app, "draft", "b:01:00", text=text)
        result = self.act(app, "submit", "b:01:00")
        self.assertEqual(result["nav"][0]["status"], "Submitted")

    def test_context_does_not_grow_with_unrelated_claims(self):
        few = {n["id"] for n in self.paper(3).context("b:01:00")["nodes"]}
        many = {n["id"] for n in self.paper(60).context("b:01:00")["nodes"]}
        self.assertEqual(len(few), len(many))
        self.assertIn("claim:b:01:00:0", many)

    def test_direct_conflict_still_blocks(self):
        g = self.graph(
            [
                "The model used 10 tokens.",
                "The model used 12 tokens.",
                "The model used 9 samples.",
            ],
            "Table 1. Row 0 holds. Row 1 holds. Row 2 holds.",
        )
        self.assertEqual(len(conflicts(g)), 1)
        for sid in ("b:01:00", "b:01:01"):
            with self.subTest(sid=sid), self.assertRaises(KGECError):
                g.editing_context(sid)
        # The third claim shares the subject and table but takes no part in the conflict.
        g.editing_context("b:01:02")
        self.assertEqual(build(g, self.src, "b:01:02")["status"], "READY_TO_DRAFT")

    def test_explicit_links_keep_both_directions(self):
        g = self.paper(3, links={2: [{"type": "QUALIFIES", "to": "b:01:00"}]})
        for a, b in (("b:01:00", "b:01:02"), ("b:01:02", "b:01:00")):
            ids = {n["id"] for n in g.context(a)["nodes"]}
            self.assertIn(b, ids)
            self.assertNotIn("b:01:01", ids)

    def test_editing_an_evidence_block_reaches_dependent_claims(self):
        first, second = "The model used 10 tokens.", "The probe used 5 samples."
        self.src.write_text(first + "\n\n" + second + " Recorded by Lee.")
        notes = {
            sid: {"claims": [{"assertion": q, "quote": q, "fact": parse(q)[0]}]}
            for sid, q in (("b:01:00", first), ("b:01:01", second))
        }
        notes["b:01:00"]["claims"][0]["evidence"] = [
            {"span": "b:01:01", "quote": "Recorded by Lee."}
        ]
        g = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        ids = {n["id"] for n in g.context("b:01:01")["nodes"]}
        self.assertTrue({"claim:b:01:00:0", "b:01:00"} <= ids)

    def test_one_oversized_paragraph_does_not_close_project(self):
        from kgec.config import Settings

        links = {0: [{"type": "DEPENDS_ON", "to": f"b:01:{i:02d}"} for i in range(2, 12)]}
        g = self.paper(12, links=links)
        size = len(str(g.context("b:01:01")))
        settings = Settings(max_chars=3 * size)
        app = Studio(self.src, g, self.root / "project", "Ada", settings=settings)
        view = self.act(app, "view", "b:01:00")
        self.assertEqual(view["snapshot"]["status"], "REVIEW_REQUIRED")
        self.assertIn("exceeds budget", view["feedback"])
        text = g.nodes["b:01:00"]["text"].replace("adds", "gives")
        with self.assertRaises(KGECError):
            self.act(app, "draft", "b:01:00", text=text)
        text = g.nodes["b:01:01"]["text"].replace("adds", "gives")
        self.act(app, "draft", "b:01:01", text=text)
        self.assertEqual(
            self.act(app, "submit", "b:01:01")["nav"][1]["status"], "Submitted"
        )
        self.assertEqual(
            self.act(app, "assemble", "b:01:00")["audit"]["mode"], "manuscript"
        )


if __name__ == "__main__":
    unittest.main()
