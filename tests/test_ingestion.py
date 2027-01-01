import copy
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import fitz
from docx import Document

from kgec.compiler import compile_document, plan
from kgec.graph import Graph, ingest, review_annotations, verify_source
from kgec.providers import Replay
from kgec.research import extract
from kgec.util import KGECError

TEX = r"""\documentclass{article}
\begin{document}
\section{Methods}
\subsection{Pilot}
A used 10 kg.

See \cite{alpha,beta} and \ref{fig:one}.
\begin{equation}a=b\end{equation}
\begin{proof}A used 10 kg.

Never edit this.\end{proof}
\begin{figure}
\caption{A {nested} caption}\label{fig:one}
\end{figure}
\begin{table}\caption{Data}\end{table}
\end{document}
"""


class Documents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "paper.tex"
        self.src.write_bytes(TEX.replace("\n", "\r\n").encode())

    def approved(self, text):
        g = ingest(self.src)
        sid = next(s["id"] for s in g.spans if s["text"].strip() == text)
        review = review_annotations(
            self.src, {sid: {"claims": ["Retain the measurement."]}}, "fixture"
        )
        return ingest(self.src, review), sid

    def preview(self, text, new):
        g, sid = self.approved(text)
        p = plan(g, self.src, Replay({"candidates": {sid: {"html": new}}}))
        self.assertEqual(len(p["patches"]), 1)
        out = self.root / ("preview" + self.src.suffix)
        compile_document(g, self.src, p, out, preview=True)
        return out

    def test_tex_structure(self):
        g = ingest(self.src)
        kinds = {n["type"] for n in g.nodes.values()}
        self.assertTrue(
            {
                "equation",
                "proof",
                "table",
                "figure",
                "caption",
                "citation",
                "label",
                "reference",
            }
            <= kinds
        )
        self.assertIn("CAPTION_OF", {e["type"] for e in g.raw["edges"]})
        self.assertIn("REFERS_TO", {e["type"] for e in g.raw["edges"]})
        self.assertEqual(
            next(n for n in g.nodes.values() if n["type"] == "citation")["keys"],
            ["alpha", "beta"],
        )
        sections = [n["id"] for n in g.nodes.values() if n["type"] == "section"]
        self.assertIn(
            {"from": sections[1], "type": "PART_OF", "to": sections[0]}, g.raw["edges"]
        )
        for n in g.spans:
            self.assertEqual(
                self.src.read_bytes().decode()[n["start"] : n["end"]], n["text"]
            )

    def test_no_formal_edits(self):
        g = ingest(self.src)
        self.assertEqual(len(extract(g)["annotations"]), 1)
        for s in g.spans:
            if s["kind"] == "prose":
                continue
            with self.subTest(text=s["text"]), self.assertRaises(KGECError):
                review_annotations(self.src, {s["id"]: {"claims": ["x"]}}, "fixture")

    def test_roundtrip(self):
        before = self.src.read_bytes()
        out = self.preview("A used 10 kg.", "A used 10 kg. Details follow.")
        self.assertEqual(
            out.read_bytes(),
            before.replace(b"A used 10 kg.", b"A used 10 kg. Details follow.", 1),
        )
        self.assertEqual(before, self.src.read_bytes())

    def test_command_injection(self):
        g, sid = self.approved("A used 10 kg.")
        for addition in [r"\input{foo}", "% hidden", "$x$", "{xx}", "& x", "^^41"]:
            with self.subTest(addition=addition):
                self.assertFalse(
                    plan(
                        g,
                        self.src,
                        Replay(
                            {"candidates": {sid: {"html": "A used 10 kg. " + addition}}}
                        ),
                    )["patches"]
                )

    def test_unclosed_environment(self):
        self.src.write_text(r"\begin{proof}Not closed")
        with self.assertRaises(KGECError):
            ingest(self.src)

    def test_bib(self):
        self.src = self.root / "refs.bib"
        self.src.write_text(
            "@article{alpha,\n title={A {Nested} Title},year={2020}}\n@book{beta,title={Text}}"
        )
        g = ingest(self.src)
        self.assertEqual(len(g.spans), 2)
        self.assertFalse(g.eligible)
        self.assertEqual(
            len([n for n in g.nodes.values() if n["type"] == "bibliography_entry"]), 2
        )
        with self.assertRaises(KGECError):
            self.approved(g.spans[0]["text"])

    def test_markdown(self):
        self.src = self.root / "p.md"
        self.src.write_text(
            "# Head\n## Sub\nA used 10 kg.\n\n~~~py\nx\n\nC used 10 kg.\n~~~\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
        )
        g = ingest(self.src)
        self.assertEqual(
            [s["kind"] for s in g.spans],
            ["section", "section", "prose", "code", "table"],
        )
        self.assertEqual(len(extract(g)["annotations"]), 1)
        with self.assertRaises(KGECError):
            self.approved(g.spans[3]["text"])

    def test_docx(self):
        self.src = self.root / "p.docx"
        doc = Document()
        doc.add_heading("Results", 1)
        doc.add_paragraph("A used 10 kg.")
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "Original"
        p = doc.add_paragraph("Several ")
        p.add_run("styles").add_break()
        doc.save(self.src)
        g = ingest(self.src)
        self.assertEqual(
            [s["kind"] for s in g.spans], ["section", "prose", "table", "protected"]
        )
        with self.assertRaises(KGECError):
            self.approved(g.spans[-1]["text"])
        out = self.preview("A used 10 kg.", "A used 10 kg. Details follow.")
        self.assertEqual(
            Document(out).paragraphs[1].text, "A used 10 kg. Details follow."
        )
        self.assertEqual(Document(out).tables[0].cell(0, 0).text, "Original")
        with ZipFile(out) as new, ZipFile(self.src) as old:
            for name in old.namelist():
                if name != "word/document.xml":
                    self.assertEqual(old.read(name), new.read(name))

    def test_columns(self):
        self.src = self.root / "p.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=600, height=800)
            for x, y, t in [
                (340, 100, "Right first"),
                (40, 100, "Left first"),
                (340, 180, "Right next"),
                (40, 180, "Left next"),
            ]:
                page.insert_text((x, y), t)
            doc.save(self.src)
        g = ingest(self.src)
        self.assertEqual(
            [n["text"].strip() for n in g.spans],
            ["Left first", "Left next", "Right first", "Right next"],
        )
        verify_source(g, self.src)

    def test_altered_structure(self):
        raw = copy.deepcopy(ingest(self.src).raw)
        next(n for n in raw["nodes"] if n["type"] == "source_block")["kind"] = "prose"
        with self.assertRaises(KGECError):
            verify_source(Graph(raw), self.src)

    def test_bibliography_report(self):
        from kgec.cli import main
        from kgec.util import load, save

        bib = self.root / "refs.bib"
        bib.write_text(
            "@book{alpha,title={Nested {title}}}\n@misc{unused,title={Test}}"
        )
        graph = self.root / "graph.json"
        save(graph, ingest(self.src).raw)
        output = self.root / "result.json"
        self.assertEqual(
            main(["bibliography", str(self.src), str(graph), str(bib), str(output)]), 0
        )
        self.assertEqual(load(output)["missing"], ["beta"])
        self.assertEqual(load(output)["unused"], ["unused"])
        self.assertEqual(ingest(bib).spans[0]["fields"]["title"], "Nested {title}")

    def test_invalid_bib(self):
        self.src = self.root / "bad.bib"
        for content in [
            "@book{x,title={Not closed}",
            "@book{x,title={X}}\n@misc{x,title={Y}}",
        ]:
            self.src.write_text(content)
            with self.assertRaises(KGECError):
                ingest(self.src)

    def test_math_comments_and_code(self):
        self.src.write_text(
            "The value $x$ is fixed.\n\n% "
            + r"\cite{fake}"
            + "\n\n"
            + r"\begin{verbatim}\cite{fake}\end{verbatim}"
        )
        g = ingest(self.src)
        self.assertTrue(all(s["protected"] for s in g.spans))
        self.assertFalse(any(n["type"] == "citation" for n in g.nodes.values()))
        self.assertTrue(any(n["type"] == "equation" for n in g.nodes.values()))

    def test_duplicate_label(self):
        self.src.write_text(r"\section{Two}\label{x}\label{x}")
        with self.assertRaises(KGECError):
            ingest(self.src)

    def test_disclosures(self):
        self.src.write_text(
            r"\section*{Acknowledgments}"
            + "\nA used 10 kg.\n"
            + r"\section{Results}"
            + "\nB used 20 kg."
        )
        g = ingest(self.src)
        self.assertEqual(
            [s["kind"] for s in g.spans], ["section", "protected", "section", "prose"]
        )
        with self.assertRaises(KGECError):
            self.approved("A used 10 kg.")

    def test_approval_is_format_bound(self):
        self.src.write_text("A used 10 kg.")
        approved = review_annotations(
            self.src, {"b:01:00": {"claims": ["A"]}}, "fixture"
        )
        other = self.root / "same.txt"
        other.write_bytes(self.src.read_bytes())
        with self.assertRaises(KGECError):
            ingest(other, approved)

    def test_markdown_citation_and_caption(self):
        self.src = self.root / "p.md"
        self.src.write_text("Evidence [@one; @two].\n\n![Plot of x](plot.svg)")
        g = ingest(self.src)
        self.assertEqual(
            next(n for n in g.nodes.values() if n["type"] == "citation")["keys"],
            ["one", "two"],
        )
        self.assertTrue(any(e["type"] == "CAPTION_OF" for e in g.raw["edges"]))
        self.approved("Evidence [@one; @two].")
        block = next(s for s in g.spans if s["kind"] == "prose")
        self.assertEqual(block["locked"], [{"start": 9, "end": 21}])

    def test_subgraph_for_tex(self):
        from kgec.subgraphs import brief, build

        initial = ingest(self.src)
        draft = extract(initial)
        sid = next(iter(draft["annotations"]))
        fig = next(s for s in initial.spans if s["kind"] == "figure")
        draft["annotations"][sid]["claims"][0]["evidence"] = [
            {"span": fig["id"], "quote": "A {nested} caption"}
        ]
        g = ingest(self.src, review_annotations(self.src, draft, "fixture"))
        p = build(g, self.src, sid)
        self.assertEqual(p["section"], r"\subsection{Pilot}")
        self.assertIn("A {nested} caption", brief(g, self.src, p))

    def test_docx_invalid(self):
        self.src = self.root / "bad.docx"
        self.src.write_bytes(b"invalid")
        with self.assertRaises(KGECError):
            ingest(self.src)

    def test_pdf_edit_preserves_other_column(self):
        import os

        if not (
            Path(
                os.environ.get("KGEC_FONT_DIR", "/usr/share/fonts/opentype/urw-base35")
            )
            / "NimbusRoman-Regular.otf"
        ).exists():
            self.skipTest("Nimbus Roman unavailable")
        self.src = self.root / "paper.pdf"
        with fitz.open() as doc:
            pg = doc.new_page(width=600, height=800)
            for x, t in [
                (340, "Right side text remains unchanged."),
                (40, "The sample contained 10 kg of material."),
            ]:
                pg.insert_text((x, 75), t, fontsize=12, fontname="Times-Roman")
            doc.save(self.src)
        out = self.preview(
            "The sample contained 10 kg of material.", "Sample mass was 10 kg."
        )
        with fitz.open(out) as doc:
            self.assertIn("Right side text remains unchanged.", doc[0].get_text())
