import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kgec.cli import main
from kgec.compiler import plan, validate_plan
from kgec.graph import Graph, ingest, verify_source
from kgec.providers import Replay
from kgec.util import KGECError, fingerprint, load, save

A, B, C = [f"b:01:0{i}" for i in range(3)]


class Integrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / "source.txt"
        self.src.write_text("First.\n\nSecond.\n\nThird.")
        self.notes = {
            a: {
                "claims": [{"assertion": "supported"}],
                "links": [{"type": "DEPENDS_ON", "to": b}],
            }
            for a, b in [(A, B), (B, C), (C, A)]
        }
        self.draft = self.d / "draft.json"
        save(self.draft, self.notes)
        self.approved = self.d / "approved.json"
        self.out = self.d / "preview.txt"
        self.report = self.d / "report.json"

    def run_cli(self, *args):
        return main(list(map(str, args)))

    def graph(self):
        self.assertEqual(
            self.run_cli(
                "review-annotations",
                self.src,
                self.draft,
                self.approved,
                "--reviewer",
                "Alice",
            ),
            0,
        )
        return ingest(self.src, load(self.approved))

    def compilation(self):
        g = self.graph()
        p = plan(g, self.src, Replay({"candidates": {A: {"html": "First revised."}}}))
        save(self.d / "g", g.raw)
        save(self.d / "p", p)
        return [
            "compile",
            self.src,
            self.d / "g",
            self.d / "p",
            self.out,
            "--preview",
            "--report",
        ]

    def test_unreviewed(self):
        with self.assertRaises(KGECError):
            ingest(self.src, self.notes)

    def test_collision(self):
        original = self.src.read_bytes()
        self.assertEqual(self.run_cli("ingest", self.src, self.src), 2)
        self.assertEqual(original, self.src.read_bytes())

    def test_no_clobber(self):
        self.report.write_text("existing")
        self.assertEqual(self.run_cli("mutations", self.report), 2)
        self.assertEqual(self.report.read_text(), "existing")

    def test_symlink(self):
        self.report.symlink_to(self.out)
        self.assertEqual(self.run_cli("mutations", self.report), 2)
        self.assertTrue(self.report.is_symlink())

    def test_report_alias(self):
        args = self.compilation()
        for path in (self.src, self.out, self.d / "p"):
            self.assertEqual(self.run_cli(*args, path), 2)
            self.assertFalse(self.out.exists())

    def test_rollback(self):
        args = self.compilation()
        link = os.link

        def fail(src, dst, **kwargs):
            if Path(dst) == self.out:
                raise OSError("injected publication failure")
            link(src, dst, **kwargs)

        with patch("os.link", side_effect=fail):
            self.assertEqual(self.run_cli(*args, self.report), 2)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_cycle_closure(self):
        g = self.graph()
        ctx = g.context(A)
        self.assertEqual(len(ctx["nodes"]), 6)
        self.assertEqual(len({n["id"] for n in ctx["nodes"]}), 6)
        with self.assertRaises(KGECError):
            g.context(A, 100)

    def test_review_binding(self):
        self.graph()
        approved = load(self.approved)
        approved["annotations"][A]["claims"][0]["assertion"] = "changed"
        with self.assertRaises(KGECError):
            ingest(self.src, approved)
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            ingest(self.src, load(self.approved))

    def test_invalid_graph(self):
        g = self.graph()
        for field, value in [
            ("page", 2),
            ("block", 1),
            ("protected", "false"),
            ("extra", 1),
            ("start", 1),
        ]:
            raw = copy.deepcopy(g.raw)
            next(n for n in raw["nodes"] if n["id"] == A)[field] = value
            with self.subTest(field=field), self.assertRaises(KGECError):
                verify_source(Graph(raw), self.src)

    def test_edge_integrity(self):
        g = self.graph()
        for edge in [
            g.raw["edges"][0],
            {"type": "UNKNOWN", "from": A, "to": B},
            {"type": "PART_OF", "from": A, "to": C},
        ]:
            raw = copy.deepcopy(g.raw)
            raw["edges"].append(edge)
            with self.assertRaises(KGECError):
                Graph(raw)

    def test_invalid_plan(self):
        g = self.graph()
        p = plan(g, self.src, Replay({"candidates": {A: {"html": "First revised."}}}))
        row = p["patches"][0]
        row["semantic_screen"]["decision"] = "unknown"
        row["patch_hash"] = fingerprint(
            {k: v for k, v in row.items() if k != "patch_hash"}
        )
        with self.assertRaises(KGECError):
            validate_plan(g, self.src, p)

    def test_multihop_stale(self):
        from kgec.graph import review_annotations

        self.notes[C]["links"] = []
        g = ingest(self.src, review_annotations(self.src, self.notes, "Alice"))
        p = plan(g, self.src, Replay({"candidates": {A: {"html": "First revised."}}}))
        self.assertIn(C, {n["id"] for n in g.context(A)["nodes"]})
        self.notes[C]["claims"][0]["assertion"] = "revision"
        revised = ingest(self.src, review_annotations(self.src, self.notes, "Alice"))
        with self.assertRaises(KGECError):
            validate_plan(revised, self.src, p)

    def test_mutable_index(self):
        g = self.graph()
        g.out[A].clear()
        with self.assertRaises(KGECError):
            verify_source(g, self.src)

    def test_alias_before_network(self):
        with patch("kgec.cli.CompatibleChat.from_env") as provider:
            self.assertEqual(
                self.run_cli(
                    "suggest-annotations",
                    self.src,
                    self.src,
                    "--span",
                    A,
                    "--allow-model-upload",
                ),
                2,
            )
            provider.assert_not_called()

    def test_blind_collision(self):
        self.compilation()
        self.assertEqual(
            self.run_cli("blind", self.d / "g", self.d / "p", self.out, self.out), 2
        )
        self.assertFalse(self.out.exists())

    def test_config(self):
        with patch.dict(os.environ, KGEC_MAX_CHARS="0"):
            self.assertEqual(self.run_cli("ingest", self.src, self.out), 2)
            self.assertFalse(self.out.exists())

    def test_invalid_review(self):
        args = self.compilation()
        save(self.d / "reviews", [{"role": "technical", "decision": "approve"}])
        self.assertEqual(
            self.run_cli(*args, self.report, "--reviews", self.d / "reviews"), 2
        )
        self.assertFalse(self.out.exists())

    def test_competing_writer(self):
        args = self.compilation()
        link = os.link

        def compete(src, dst, **kwargs):
            if Path(dst) == self.out:
                self.out.write_text("winner")
            link(src, dst, **kwargs)

        with patch("os.link", side_effect=compete):
            self.assertEqual(self.run_cli(*args, self.report), 2)
        self.assertEqual(self.out.read_text(), "winner")
        self.assertFalse(self.report.exists())

    def test_review_chain(self):
        args = self.compilation()
        author = self.d / "author"
        both = self.d / "both"
        self.assertEqual(
            self.run_cli(
                "review",
                self.d / "p",
                author,
                "--span",
                A,
                "--role",
                "author",
                "--reviewer",
                "Alice",
            ),
            0,
        )
        self.assertEqual(
            self.run_cli(
                "review",
                self.d / "p",
                both,
                "--span",
                A,
                "--role",
                "technical",
                "--reviewer",
                "Bob",
                "--previous",
                author,
            ),
            2,
        )
        self.assertEqual(
            self.run_cli(
                "technical",
                "decide",
                self.src,
                self.d / "g",
                self.d / "p",
                both,
                "--span",
                A,
                "--claim",
                "claim:" + A + ":0",
                "--reviewer",
                "Bob",
                "--decision",
                "approve",
                "--reason",
                "Verified source wording",
                "--quote",
                "First revised.",
                "--acknowledge",
                "source_only",
                "--acknowledge",
                "changed_terms",
                "--previous",
                author,
            ),
            0,
        )
        self.assertEqual(len(load(author)), 1)
        self.assertEqual(len(load(both)), 2)
        self.assertEqual(
            self.run_cli(
                *args[:4],
                self.d / "final.txt",
                "--reviews",
                both,
                "--report",
                self.report,
            ),
            0,
        )
        self.assertEqual(load(self.report)["status"], "REVIEW_APPROVED")

    def test_duplicate_keys(self):
        self.draft.write_text('{"a":1,"a":2}')
        with self.assertRaises(KGECError):
            load(self.draft)

    def test_pdf_preview(self):
        import fitz

        from kgec.compiler import compile_document
        from kgec.graph import review_annotations

        fonts = Path(os.getenv("KGEC_FONT_DIR", "/usr/share/fonts/opentype/urw-base35"))
        if not (fonts / "NimbusRoman-Regular.otf").is_file():
            self.skipTest("Nimbus Roman unavailable")
        src = self.d / "source.pdf"
        with fitz.open() as doc:
            doc.new_page().insert_text(
                (72, 72),
                "The sample contained 10 kg of material.",
                fontsize=12,
                fontname="Times-Roman",
            )
            doc.save(src)
        g = ingest(src, review_annotations(src, {A: {"claims": ["10 kg"]}}, "fixture"))
        p = plan(
            g,
            src,
            Replay({"candidates": {A: {"html": "<p>Sample mass was 10 kg.</p>"}}}),
        )
        result = compile_document(
            g, src, p, self.d / "preview.pdf", preview=True, font_dir=fonts
        )
        self.assertEqual(result["edited_spans"], 1)
        self.assertEqual(result["raster_outside_diff_pixels"], 0)

    def test_every_cli_destination_protects_existing_source(self):
        from argparse import Namespace

        from kgec.transactions import OUTPUTS, transaction

        source_bytes = self.src.read_bytes()
        for command, names in OUTPUTS.items():
            for conflict in names:
                with self.subTest(command=command, conflict=conflict):
                    args = Namespace(
                        cmd=command,
                        **{
                            name: self.src if name == conflict else self.d / name
                            for name in names
                        },
                    )
                    with self.assertRaises(KGECError), transaction(args):
                        self.fail("Output preflight was skipped")
        self.assertEqual(self.src.read_bytes(), source_bytes)

    def test_report_staging_failure(self):
        args = self.compilation()
        with patch("kgec.cli.save", side_effect=OSError("report unavailable")):
            self.assertEqual(self.run_cli(*args, self.report), 2)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())
        self.assertFalse(list(self.d.glob(".kgec-*")))

    def test_unreviewed_suggestion_and_stale_review(self):
        from kgec.graph import review_annotations
        from kgec.util import digest

        draft = {
            "status": "UNREVIEWED_ANNOTATION_SUGGESTIONS",
            "source_sha256": digest(self.src.read_bytes()),
            "annotations": self.notes,
            "instructions": "review",
        }
        with self.assertRaises(KGECError):
            ingest(self.src, draft)
        self.src.write_text("Version two.")
        with self.assertRaises(KGECError):
            review_annotations(self.src, draft, "Alice")

    def test_graph_policy_cannot_enable_bare_span(self):
        raw = ingest(self.src).raw
        raw["nodes"][1].update(policy="EDIT_CANDIDATE", protected=False)
        with self.assertRaises(KGECError):
            Graph(raw)

    def test_reviewer_label_variants(self):
        from kgec.compiler import approvals_for, compile_document

        self.compilation()
        p = load(self.d / "p")
        rows = approvals_for(p, "Alice", "author", [A]) + approvals_for(
            p, " ALICE ", "technical", [A]
        )
        with self.assertRaises(KGECError):
            compile_document(
                Graph.read(self.d / "g"), self.src, p, self.d / "final.txt", rows
            )
