import tempfile
import unittest
from pathlib import Path

from kgec.assembly import build, inspect
from kgec.cli import main
from kgec.compiler import approvals_for, compile_document, validate_plan
from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.subgraphs import build as snapshot
from kgec.technical import assess, decide
from kgec.util import KGECError, digest, fingerprint, load, save
from kgec.writing import Workspace

A, B = "b:01:01", "b:01:02"
TEXT = [
    "Under dry conditions, Method A used 10% fewer tokens than Method B [7].",
    "Under dry conditions, Trial A lasted 20 ms [8].",
]


class Assembly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / "source.md"
        self.src.write_bytes(Path("examples/paragraphs.md").read_bytes())
        self.outline = load("examples/outline.json")
        notes = extract(ingest(self.src))
        for sid, target, quote in (
            (
                A,
                "b:01:03",
                "Dry run token counts were 90 for Method A and 100 for Method B.",
            ),
            (B, "b:01:04", "Trial A elapsed time was 20 ms in the dry run."),
        ):
            notes["annotations"][sid]["claims"][0]["evidence"] = [
                {"span": target, "quote": quote}
            ]
        self.g = ingest(self.src, review_annotations(self.src, notes, "fixture"))

    def items(self, outline=None):
        result = []
        for i, sid in enumerate([A, B]):
            p = snapshot(
                self.g,
                self.src,
                sid if outline is None else f"P{i + 1}",
                outline=outline,
            )
            w = Workspace(self.g, self.src, p, f"author-{i}", outline=outline)
            s = w.draft(w.draft(w.start(), "Private early draft."), TEXT[i])
            result.append((p, s, w.submit(s)))
        return result

    def approvals(self, plan):
        rows = []
        for case in assess(self.g, self.src, plan)["patches"]:
            sid = case["span"]
            p = next(p for p in plan["patches"] if p["span"] == sid)
            rows += approvals_for(plan, p["writing"]["author_id"], "author", [sid])
            for c in case["claims"]:
                rows = decide(
                    self.g,
                    self.src,
                    plan,
                    rows,
                    span=sid,
                    claim=c["obligation"]["id"],
                    reviewer="specialist",
                    decision="approve",
                    reason="Checked against the dry run table.",
                    quote=p["text"],
                    evidence=[n["id"] for n in c["evidence"]],
                )
        return rows

    def test_source_approved(self):
        items = self.items()
        before = self.src.read_bytes()
        rows = self.approvals(items[1][2]) + self.approvals(items[0][2])
        plan = build(self.g, self.src, items[::-1])
        self.assertEqual(list(validate_plan(self.g, self.src, plan)), [A, B])
        self.assertNotIn("Private early draft", str(plan))
        out = self.d / "final.md"
        report = compile_document(self.g, self.src, plan, out, rows)
        self.assertEqual(report["assembly"]["assembly_hash"], plan["assembly_hash"])
        self.assertEqual(report["assembly"]["paragraphs"][0]["revision"], 2)
        expected = before.decode()
        for sid, t in zip((A, B), TEXT, strict=True):
            expected = expected.replace(self.g.nodes[sid]["text"], t)
        self.assertEqual(out.read_text(), expected)
        self.assertEqual(before, self.src.read_bytes())

    def test_partial_keep(self):
        plan = build(self.g, self.src, self.items()[:1])
        audit = inspect(self.g, self.src, plan, [])
        self.assertIn(B, audit["retained"])
        self.assertIn("b:01:03", audit["retained"])
        self.assertEqual(audit["technical_status"], "PENDING")
        compile_document(self.g, self.src, plan, self.d / "preview.md", preview=True)
        self.assertIn(self.g.nodes[B]["text"], (self.d / "preview.md").read_text())

    def test_missing_approval(self):
        items = self.items()
        plan = build(self.g, self.src, items)
        with self.assertRaises(KGECError):
            compile_document(
                self.g, self.src, plan, self.d / "final.md", self.approvals(items[0][2])
            )
        self.assertFalse((self.d / "final.md").exists())

    def test_bad_selection(self):
        x, y = self.items()
        for items in ([], [x, x], [(x[0], y[1], x[2])], [(x[0], x[1], y[2])]):
            with self.assertRaises(KGECError):
                build(self.g, self.src, items)
        with self.assertRaises(KGECError):
            build(self.g, self.src, [x, y], max_spans=1)

    def test_session_tampering(self):
        items = self.items()
        items[0][1]["revisions"][0]["text"] = "modified"
        with self.assertRaises(KGECError):
            build(self.g, self.src, items)

    def test_new_revision_requires_resubmission(self):
        p, s, plan = self.items()[0]
        w = Workspace(self.g, self.src, p, "author-0")
        with self.assertRaises(KGECError):
            build(self.g, self.src, [(p, w.draft(s, "more"), plan)])

    def test_changed_source(self):
        plan = build(self.g, self.src, self.items())
        self.src.write_text("Replaced")
        with self.assertRaises(KGECError):
            validate_plan(self.g, self.src, plan)

    def test_reordered(self):
        plan = build(self.g, self.src, self.items())
        for key in ("patches", "decisions", "items"):
            plan[key].reverse()
        plan.pop("assembly_hash")
        plan["assembly_hash"] = fingerprint(plan)
        with self.assertRaises(KGECError):
            validate_plan(self.g, self.src, plan)

    def test_outline(self):
        items = self.items(self.outline)
        plan = build(self.g, self.src, items[::-1], outline=self.outline)
        self.assertEqual([p["span"] for p in plan["patches"]], ["b:00:01", "b:00:02"])
        cases = assess(self.g, self.src, plan)["patches"]
        self.assertIn(TEXT[0], cases[1]["dependencies"].values())
        out = self.d / "final.md"
        with self.assertRaises(KGECError):
            compile_document(self.g, self.src, plan, out)
        rows = self.approvals(plan)
        compile_document(self.g, self.src, plan, out, rows)
        self.assertEqual(
            out.read_text(), "# Pilot results\n\n" + "\n\n".join(TEXT) + "\n"
        )
        self.assertNotIn("Table 1.", out.read_text())

    def test_outline_coverage(self):
        items = self.items(self.outline)
        for bad in (items[:1], items + [items[0]], items[:1] + self.items()[1:]):
            with self.assertRaises(KGECError):
                build(self.g, self.src, bad, outline=self.outline)

    def test_bad_order(self):
        self.outline["paragraphs"].reverse()
        with self.assertRaises(KGECError):
            build(self.g, self.src, self.items(self.outline), outline=self.outline)

    def test_stale_outline(self):
        items = self.items(self.outline)
        self.outline["paragraphs"][0]["objective"] = "changed"
        with self.assertRaises(KGECError):
            build(self.g, self.src, items, outline=self.outline)

    def test_outline_format(self):
        from docx import Document

        items = self.items(self.outline)
        for fmt in ("txt", "tex", "docx"):
            plan = build(self.g, self.src, items, outline=self.outline, fmt=fmt)
            out = self.d / ("preview." + fmt)
            result = compile_document(self.g, self.src, plan, out, preview=True)
            self.assertEqual(result["sha256"], digest(out.read_bytes()))
            self.assertTrue(result["structure_verified"])
            if fmt == "docx":
                self.assertEqual(
                    [p.text for p in Document(out).paragraphs], ["Pilot results", *TEXT]
                )
            if fmt == "tex":
                self.assertIn(r"10\%", out.read_text())
            if fmt == "txt":
                self.assertIn(TEXT[1], out.read_text())
            with self.assertRaises(KGECError):
                compile_document(
                    self.g, self.src, plan, self.d / "preview.md", preview=True
                )

    def test_cli(self):
        save(self.d / "graph", self.g.raw)
        args = []
        for i, item in enumerate(self.items()):
            args.append("--item")
            for j, data in enumerate(item):
                path = self.d / f"item{i}{j}"
                save(path, data)
                args.append(str(path))
        context = [str(self.src), str(self.d / "graph"), str(self.d / "plan")]
        self.assertEqual(main(["assembly", "build", *context, *args]), 0)
        self.assertEqual(
            main(["assembly", "inspect", *context, "--report", str(self.d / "report")]),
            0,
        )
        self.assertEqual(load(self.d / "report")["technical_status"], "PENDING")
        self.assertEqual(main(["assembly", "build", *context, *args]), 2)

    def test_updated_prerequisite_changes_child_patch(self):
        items = self.items(self.outline)
        old = build(self.g, self.src, items, outline=self.outline)
        rows = self.approvals(old)
        p, s, _ = items[0]
        w = Workspace(self.g, self.src, p, "author-0", outline=self.outline)
        s = w.draft(s, TEXT[0] + " Details follow.")
        items[0] = (p, s, w.submit(s))
        revised = build(self.g, self.src, items, outline=self.outline)
        self.assertNotEqual(
            old["patches"][1]["patch_hash"], revised["patches"][1]["patch_hash"]
        )
        with self.assertRaises(KGECError):
            assess(self.g, self.src, revised, rows)

    def test_review_gate_status(self):
        plan = build(self.g, self.src, self.items())
        all_rows = self.approvals(plan)
        self.assertEqual(
            inspect(self.g, self.src, plan, all_rows)["status"], "READY_TO_COMPILE"
        )
        tech = [r for r in all_rows if r["role"] == "technical"]
        self.assertEqual(
            inspect(self.g, self.src, plan, tech)["status"], "REVIEW_REQUIRED"
        )
        with self.assertRaises(KGECError):
            compile_document(self.g, self.src, plan, self.d / "bad.md", tech)

    def test_invalid_meta(self):
        p, s, plan = self.items()[0]
        with self.assertRaises(KGECError):
            build(self.g, self.src, [(p, [], plan)])
        with self.assertRaises(KGECError):
            build(self.g, self.src, [(p, s, plan)], fmt="tex")

    def test_source_snapshot_history(self):
        p, s, plan = self.items()[0]
        revised = snapshot(self.g, self.src, A, previous=p, objective="Clarify result.")
        w = Workspace(self.g, self.src, revised, "author-0")
        new = w.draft(w.start(), TEXT[0])
        data = build(self.g, self.src, [(revised, new, w.submit(new))])
        self.assertEqual(data["items"][0]["history"], [p["version_hash"]])
        with self.assertRaises(KGECError):
            build(self.g, self.src, [(revised, s, plan)])

    def test_format_changes_require_review(self):
        items = self.items(self.outline)
        md = build(self.g, self.src, items, outline=self.outline)
        tex = build(self.g, self.src, items, outline=self.outline, fmt="tex")
        with self.assertRaises(KGECError):
            compile_document(
                self.g, self.src, tex, self.d / "final.tex", self.approvals(md)
            )

    def test_unsafe_heading(self):
        self.outline["paragraphs"][0]["section"] = r"Data & 50% \input{other} <script>"
        items = self.items(self.outline)
        for fmt in ["md", "tex"]:
            plan = build(self.g, self.src, items, outline=self.outline, fmt=fmt)
            out = self.d / ("preview." + fmt)
            compile_document(self.g, self.src, plan, out, preview=True)
            if fmt == "tex":
                self.assertNotIn(r"\input{other}", out.read_text())
            else:
                self.assertNotIn("<script>", out.read_text())

    def test_outline_mutation(self):
        plan = build(self.g, self.src, self.items(self.outline), outline=self.outline)
        plan["outline"]["paragraphs"][0]["section"] = "Different"
        plan.pop("assembly_hash")
        plan["assembly_hash"] = fingerprint(plan)
        with self.assertRaises(KGECError):
            validate_plan(self.g, self.src, plan)

    def native(self, path, original, replacement, quote):
        spans = ingest(path).spans
        sid = next(s["id"] for s in spans if s["text"].strip() == original)
        evidence = next(s["id"] for s in spans if quote in s["text"] and s["id"] != sid)
        notes = {
            sid: {
                "claims": [
                    {
                        "assertion": original,
                        "evidence": [{"span": evidence, "quote": quote}],
                    }
                ]
            }
        }
        graph = ingest(path, review_annotations(path, notes, "fixture"))
        p = snapshot(graph, path, sid)
        w = Workspace(graph, path, p, "fixture")
        session = w.draft(w.start(), replacement)
        data = build(graph, path, [(p, session, w.submit(session))])
        out = self.d / ("preview" + path.suffix)
        report = compile_document(graph, path, data, out, preview=True)
        self.assertIn(evidence, report["assembly"]["retained"])
        return out, report

    def test_latex_reconstruction(self):
        src = self.d / "paper.tex"
        src.write_bytes(Path("examples/paper.tex").read_bytes().replace(b"\n", b"\r\n"))
        before = "Trial A lasted 20 ms under dry conditions. Further details follow."
        after = "Under dry conditions, Trial A lasted 20 ms. Details follow."
        out, _ = self.native(src, before, after, "A & 20 ms")
        self.assertEqual(
            out.read_bytes(), src.read_bytes().replace(before.encode(), after.encode())
        )

    def test_docx_reconstruction(self):
        from docx import Document

        doc = Document()
        doc.add_heading("Results", level=1)
        doc.add_paragraph("The sample contained 10 kg of material.")
        doc.add_table(1, 1).cell(0, 0).text = "Measured mass 10 kg"
        path = self.d / "src.docx"
        doc.save(path)
        out, _ = self.native(
            path,
            "The sample contained 10 kg of material.",
            "Sample mass was 10 kg.",
            "Measured mass 10 kg",
        )
        self.assertEqual(Document(out).tables[0].cell(0, 0).text, "Measured mass 10 kg")

    def test_pdf_reconstruction(self):
        import fitz

        path = self.d / "src.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text(
                (72, 72),
                "The sample contained 10 kg of material.",
                fontsize=12,
                fontname="Times-Roman",
            )
            page.insert_text(
                (72, 160), "Measured mass 10 kg.", fontsize=12, fontname="Times-Roman"
            )
            doc.save(path)
        _, report = self.native(
            path,
            "The sample contained 10 kg of material.",
            "Sample mass was 10 kg.",
            "Measured mass 10 kg.",
        )
        self.assertEqual(report["raster_outside_diff_pixels"], 0)
