import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kgec.cli import main
from kgec.compiler import approvals_for, compile_document, validate_plan
from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.subgraphs import build
from kgec.technical import decide
from kgec.util import KGECError, fingerprint, load, save
from kgec.voice import build_profile
from kgec.writing import Workspace

A = "b:01:01"
GOOD = "Under dry conditions, Method A used 10% fewer tokens than Method B [7]."
BAD = GOOD.replace("10%", "11%")


class Writing(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.src = self.root / "paper.md"
        self.src.write_bytes(Path("examples/paragraphs.md").read_bytes())
        notes = extract(ingest(self.src))
        notes["annotations"][A]["claims"][0]["evidence"] = [
            {
                "span": "b:01:03",
                "quote": "Dry run token counts were 90 for Method A and 100 for Method B.",
            }
        ]
        self.g = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        self.p = build(self.g, self.src, A)
        self.w = Workspace(self.g, self.src, self.p, "alice")
        self.s = self.w.start()
        self.outline = load("examples/outline.json")

    def test_brief(self):
        self.assertIn("Dry run token counts", self.w.brief())
        self.assertEqual(self.s["revisions"], [])
        with self.assertRaises(KGECError):
            self.w.submit(self.s)

    def test_revision_chain(self):
        first = self.w.draft(self.s, BAD)
        self.assertIn("numeric_sequence", self.w.feedback(first))
        with self.assertRaises(KGECError):
            self.w.submit(first)
        second = self.w.draft(first, GOOD)
        self.assertEqual(len(first["revisions"]), 1)
        self.assertEqual(second["revisions"][0]["text"], BAD)
        self.assertEqual(
            second["revisions"][1]["previous_hash"],
            first["revisions"][0]["revision_hash"],
        )
        self.assertIn("11%", self.w.feedback(second))
        self.assertIn("10%", self.w.feedback(second))
        self.assertEqual(self.w.submit(second)["patches"][0]["text"], GOOD)

    def test_history_tampering(self):
        s = self.w.draft(self.w.draft(self.s, BAD), GOOD)
        for change in ("text", "reorder", "author", "metadata"):
            with self.subTest(change=change), self.assertRaises(KGECError):
                bad = copy.deepcopy(s)
                if change == "text":
                    bad["revisions"][0]["text"] = GOOD
                if change == "reorder":
                    bad["revisions"].reverse()
                if change == "author":
                    bad["author_id"] = "other"
                if change == "metadata":
                    bad["detector_score"] = 0.1
                bad.pop("session_hash")
                bad["session_hash"] = fingerprint(bad)
                self.w.submit(bad)

    def test_revalidate_source(self):
        s = self.w.draft(self.s, GOOD)
        self.src.write_text("changed")
        for method in (self.w.submit, self.w.feedback, lambda s: self.w.draft(s, BAD)):
            with self.assertRaises(KGECError):
                method(s)

    def test_changed_snapshot(self):
        p = build(self.g, self.src, A, objective="New objective", previous=self.p)
        with self.assertRaises(KGECError):
            Workspace(self.g, self.src, p, "alice").draft(self.s, GOOD)

    def test_blocked_graph(self):
        g = ingest(
            self.src, review_annotations(self.src, extract(ingest(self.src)), "fixture")
        )
        with self.assertRaises(KGECError):
            Workspace(g, self.src, build(g, self.src, A), "alice").start()

    def test_single_paragraph(self):
        for text in ("", "  ", "one\n\ntwo", "x\x00y", " x", "x\u2029y"):
            with self.subTest(text=text), self.assertRaises(KGECError):
                self.w.draft(self.s, text)

    def test_invalid_revisions(self):
        for text in (
            GOOD.replace("[7]", "[8]"),
            GOOD.replace("fewer", "more"),
            GOOD.replace("dry", "wet"),
            "# " + GOOD,
            self.g.nodes[A]["text"],
        ):
            with self.subTest(text=text), self.assertRaises(KGECError):
                self.w.submit(self.w.draft(self.s, text))
        with self.assertRaises(KGECError):
            self.w.draft(self.w.draft(self.s, GOOD), GOOD)

    def test_outline(self):
        p = build(self.g, self.src, "P1", outline=self.outline)
        w = Workspace(self.g, self.src, p, "alice", outline=self.outline)
        s = w.start()
        with self.assertRaises(KGECError):
            w.submit(w.draft(s, BAD))
        result = w.submit(w.draft(s, GOOD))
        self.assertNotIn("patches", result)
        self.assertEqual(result["text"], GOOD)
        self.assertEqual(result["status"], "PENDING_REVIEW")
        self.outline["paragraphs"][0]["objective"] = "changed"
        with self.assertRaises(KGECError):
            w.draft(s, GOOD)

    def test_voice(self):
        profile = build_profile(
            [
                {
                    "author_id": "alice",
                    "document_id": "d",
                    "role": "results",
                    "consent": True,
                    "provenance": "author_verified",
                    "split": "train",
                    "text": "We measured tokens.",
                }
            ],
            rules={"author_id": "alice", "roles": {"results": {"avoid": ["fewer"]}}},
        )
        w = Workspace(self.g, self.src, self.p, "alice", profile=profile)
        s = w.draft(w.start(), GOOD)
        self.assertIn("We measured tokens.", w.brief())
        self.assertNotIn("We measured tokens.", str(s))
        self.assertIn("fewer", w.feedback(s))
        with self.assertRaises(KGECError):
            self.w.submit(s)
        with self.assertRaises(KGECError):
            Workspace(self.g, self.src, self.p, "bob", profile=profile).start()

    def test_exact_review(self):
        before = self.src.read_bytes()
        plan = self.w.submit(self.w.draft(self.s, GOOD))
        self.assertEqual(list(validate_plan(self.g, self.src, plan)), [A])
        self.assertEqual(plan["patches"][0]["writing"]["author_id"], "alice")
        output = self.root / "result.md"
        auth = approvals_for(plan, "alice", "author", [A])
        tech = decide(
            self.g,
            self.src,
            plan,
            [],
            span=A,
            claim="claim:" + A + ":0",
            reviewer="tech",
            decision="approve",
            reason="Verified the trial counts and scope.",
            quote=GOOD,
            evidence=["evidence:b:01:03:9:72"],
        )
        with self.assertRaises(KGECError):
            approvals_for(plan, "bob", "author", [A])
        for approvals in ([], auth, tech):
            with self.assertRaises(KGECError):
                compile_document(self.g, self.src, plan, output, approvals)
        other = self.w.submit(self.w.draft(self.w.draft(self.s, BAD), GOOD))
        with self.assertRaises(KGECError):
            compile_document(self.g, self.src, other, output, auth + tech)
        compile_document(self.g, self.src, plan, output, auth + tech)
        self.assertIn(GOOD, output.read_text())
        self.assertEqual(before, self.src.read_bytes())

    def test_cli(self):
        save(self.root / "graph", self.g.raw)
        save(self.root / "snapshot", self.p)

        def run(action, target, *args):
            return main(
                [
                    "write",
                    action,
                    str(self.src),
                    str(self.root / "graph"),
                    str(self.root / "snapshot"),
                    "--author",
                    "alice",
                    "--output",
                    str(self.root / target),
                    *args,
                ]
            )

        brief = self.root / "brief.md"
        self.assertEqual(run("start", "s0", "--brief", str(brief)), 0)
        self.assertIn("Evidence", brief.read_text())
        with patch("builtins.input", return_value=GOOD):
            self.assertEqual(run("draft", "s1", str(self.root / "s0")), 0)
        self.assertEqual(run("lock", "locked", str(self.root / "s1")), 0)
        locked = load(self.root / "locked")
        self.assertEqual(locked["text"], GOOD)
        self.assertEqual(locked["binding"], load(self.root / "s1")["session_hash"])
        self.assertNotIn("alice", str(locked))
        self.assertEqual(run("feedback", "report.md", str(self.root / "s1")), 0)
        self.assertEqual(run("submit", "plan", str(self.root / "s1")), 0)
        self.assertEqual(run("submit", "plan", str(self.root / "s1")), 2)
        self.assertEqual(load(self.root / "plan")["patches"][0]["text"], GOOD)

    def test_export(self):
        session = self.w.draft(self.w.draft(self.s, BAD), GOOD)
        self.assertEqual(self.w.export(session, 1), BAD)
        self.assertEqual(self.w.export(session), GOOD)
        for index in (0, -1, 3):
            with self.assertRaises(KGECError):
                self.w.export(session, index)
        with self.assertRaises(KGECError):
            self.w.export(self.s)

    def test_actionable_feedback(self):
        report = self.w.feedback(self.w.draft(self.s, BAD.replace("[7]", "[8]")))
        self.assertIn("Source citations · [7]", report)
        self.assertIn("Draft citations · [8]", report)
        self.assertIn("Source percentages · 10%", report)
        self.assertIn("Draft percentages · 11%", report)
        self.assertIn("Dry run token counts", report)

    def test_no_markup_execution(self):
        text = "<img src=x onerror=alert()> & text"
        s = self.w.draft(self.s, text)
        self.assertEqual(self.w.export(s), text)
        self.assertIn("    +" + text, self.w.feedback(s))
        with self.assertRaises(KGECError):
            self.w.submit(s)

    def test_forged_review_label(self):
        plan = self.w.submit(self.w.draft(self.s, GOOD))
        records = decide(
            self.g,
            self.src,
            plan,
            approvals_for(plan, "alice", "author", [A]),
            span=A,
            claim="claim:" + A + ":0",
            reviewer="tech",
            decision="approve",
            reason="Verified the trial counts and scope.",
            quote=GOOD,
            evidence=["evidence:b:01:03:9:72"],
        )
        records[0]["reviewer"] = "bob"
        with self.assertRaises(KGECError):
            compile_document(self.g, self.src, plan, self.root / "out.md", records)

    def test_broken_history_after_rehash(self):
        session = self.w.draft(self.w.draft(self.s, BAD), GOOD)
        first = session["revisions"][0]
        first["text"] = "modified first draft"
        first.pop("revision_hash")
        first["revision_hash"] = fingerprint(first)
        session.pop("session_hash")
        session["session_hash"] = fingerprint(session)
        with self.assertRaises(KGECError):
            self.w.submit(session)

    def test_submission_keeps_prior_drafts_private(self):
        session = self.w.draft(self.w.draft(self.s, "Private unfinished notes."), GOOD)
        plan = self.w.submit(session)
        self.assertNotIn("Private unfinished notes.", str(plan))
        self.assertEqual(
            plan["patches"][0]["writing"]["session_hash"], session["session_hash"]
        )
