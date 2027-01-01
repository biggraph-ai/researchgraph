import tempfile
import unittest
from pathlib import Path

from docx import Document

from kgec.compiler import compile_document, plan
from kgec.graph import ingest, review_annotations
from kgec.ingestion import inventory
from kgec.ingestion.locks import literals
from kgec.providers import Replay
from kgec.subgraphs import brief, build
from kgec.util import KGECError

TEX = r"""Gains of 5\% were seen by \citet[p.~3]{alpha}, as Fig.~\ref{fig:one}
shows. We set $n = 3$ at 10~kg for \emph{in vivo} runs."""
MD = "Gains were *very* large [@alpha] when `n` was $x = 3$, as [shown](http://a.b)."


class InlineLocks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, text, suffix):
        self.src = self.root / ("paper." + suffix)
        self.src.write_bytes(text.encode())

    def patches(self, new, sid="b:01:00"):
        notes = {sid: {"claims": ["Keep the finding."]}}
        self.g = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        self.plan = plan(
            self.g, self.src, Replay({"candidates": {sid: {"html": "<p>" + new + "</p>"}}})
        )
        return self.plan["patches"]

    def preview(self, new, sid="b:01:00"):
        self.assertEqual(len(self.patches(new, sid)), 1, self.plan["decisions"])
        out = self.root / ("preview" + self.src.suffix)
        out.unlink(missing_ok=True)
        compile_document(self.g, self.src, self.plan, out, preview=True)
        return out

    def locks(self, text, fmt):
        block = inventory(text.encode(), fmt)[0]
        return literals(block) if block["kind"] == "prose" else None

    def test_tex_ranges(self):
        self.assertEqual(
            self.locks(TEX, "tex"),
            [
                r"5\%",
                r"\citet[p.~3]{alpha}",
                r"~\ref{fig:one}",
                "$n = 3$",
                "10~kg",
                r"\emph{in vivo}",
            ],
        )
        self.assertEqual(self.locks(r"Use H\textsubscript{2}O now.", "tex"), [r"H\textsubscript{2}O"])
        self.assertEqual(self.locks("Lasted 3--5 days.", "tex"), ["3--5"])
        self.assertEqual(self.locks(r"Weighed 10\,kg here.", "tex"), [r"10\,kg"])
        self.assertEqual(
            self.locks(r"Took $10^{-3}$~M, 10$\mu$m, $5$ mg, $\pm$0.05 and $n$ runs.", "tex"),
            ["$10^{-3}$~M", r"10$\mu$m", "$5$ mg", r"$\pm$0.05", "$n$"],
        )
        self.assertEqual(
            self.locks(r"Took 10$\mu$m, $5$ mg and $\pm$0.05 here[^1].", "md"),
            [r"10$\mu$m", "$5$ mg", r"$\pm$0.05", "[^1]"],
        )

    def test_tex_edit(self):
        self.write("Before.\n\n" + TEX + "\n\nAfter \\cite{beta}.\n", "tex")
        new = TEX.replace("\n", " ").replace("were seen", "were reported")
        out = self.preview(new, "b:01:01")
        self.assertEqual(out.read_text(), self.src.read_text().replace(TEX, new))

    def test_tex_rejects_changed_syntax(self):
        self.write(TEX, "tex")
        flat = TEX.replace("\n", " ")
        for old, new in [
            (r"\citet[p.~3]{alpha}", r"\citet[p.~3]{beta}"),
            (r"\citet[p.~3]{alpha}", "the authors"),
            ("$n = 3$", "$n = 4$"),
            ("$n = 3$", "$m = 3$"),
            ("10~kg", "10~mg"),
            (r"\emph{in vivo}", "in vivo"),
            ("runs.", r"runs \cite{gamma}."),
            ("runs.", r"runs \input{secret}."),
            ("runs.", "runs. % hidden"),
            ("runs.", "runs {x}."),
            (r"5\% were seen by \citet[p.~3]{alpha}", r"\citet[p.~3]{alpha} saw 5\%"),
        ]:
            with self.subTest(new=new):
                self.assertNotEqual(flat, flat.replace(old, new))
                self.assertFalse(self.patches(flat.replace(old, new)))

    def test_tex_still_protected(self):
        for text in [
            r"A custom \mymacro{x} here.",
            "Hidden % comment\ntext.",
            "Display $$x$$ here.",
            r"A \footnote{Aside.} here.",
            r"Text {\em grouped} here.",
            r"Text \emph{with \mymacro{x}} here.",
            "Math $a % note\n+ b$ here.",
            r"Text \label{here} there.",
        ]:
            with self.subTest(text=text):
                self.assertIsNone(self.locks(text, "tex"))

    def test_markdown_edit(self):
        self.write("# Results\n\n" + MD + "\n\nAfter *that*.\n", "md")
        self.assertEqual(
            self.locks(MD, "md"),
            ["*very*", "[@alpha]", "`n`", "$x = 3$", "[shown](http://a.b)"],
        )
        new = MD.replace("Gains were", "The gains were")
        out = self.preview(new, "b:01:01")
        self.assertEqual(out.read_text(), self.src.read_text().replace(MD, new))

    def test_markdown_rejects_changed_syntax(self):
        self.write(MD, "md")
        for old, new in [
            ("[@alpha]", "[@beta]"),
            ("[@alpha]", ""),
            ("*very*", "very"),
            ("*very*", "**very**"),
            ("$x = 3$", "$y = 3$"),
            ("http://a.b", "http://c.d"),
            ("Gains", "*Gains*"),
            ("Gains", "&lt;b&gt;Gains&lt;/b&gt;"),
        ]:
            with self.subTest(new=new):
                self.assertFalse(self.patches(MD.replace(old, new)))

    def test_markdown_still_protected(self):
        for text in ["Raw <b>html</b> here.", "An *open star here.", "A snake_case name."]:
            with self.subTest(text=text):
                self.assertIsNone(self.locks(text, "md"))

    def word(self, *runs):
        self.src = self.root / "paper.docx"
        doc = Document()
        p = doc.add_paragraph()
        for text, style in runs:
            run = p.add_run(text)
            if style:
                setattr(run.font, style, True)
        doc.add_paragraph("Untouched.")
        doc.save(self.src)
        return inventory(self.src.read_bytes(), "docx")[0]

    def test_docx_split_runs_without_formatting(self):
        block = self.word(("The sample ", None), ("weighed 10", None), (" kg.", None))
        self.assertEqual((block["kind"], literals(block)), ("prose", []))
        out = self.preview("The sample weighed 10 kg. Details follow.")
        self.assertEqual(
            [p.text for p in Document(out).paragraphs],
            ["The sample weighed 10 kg. Details follow.", "Untouched."],
        )

    def test_docx_formatted_phrases(self):
        block = self.word(
            ("Growth of ", None),
            ("E. coli ", "italic"),
            ("in CO", None),
            ("2", "subscript"),
            (" was slow during the whole trial.", None),
        )
        self.assertEqual(literals(block), ["E. coli", "CO2"])
        out = self.preview("During the whole trial, growth of E. coli in CO2 was slow.")
        runs = [
            (r.text, bool(r.font.italic), bool(r.font.subscript))
            for r in Document(out).paragraphs[0].runs
        ]
        self.assertEqual(
            runs,
            [
                ("During the whole trial, growth of ", False, False),
                ("E. coli", True, False),
                (" in ", False, False),
                ("CO", False, False),
                ("2", False, True),
                (" was slow.", False, False),
            ],
        )
        for new in [
            "During the whole trial, growth in CO2 was slow.",
            "In CO2 the growth of E. coli was slow during the whole trial.",
            "Growth of E. coli in CO2 was slow, as E. coli is during the whole trial.",
        ]:
            with self.subTest(new=new):
                self.assertFalse(self.patches(new))

    def test_docx_ambiguous_or_complex_stays_protected(self):
        block = self.word(("The p value and the ", None), ("p", "italic"), (" label differ.", None))
        self.assertEqual(block["kind"], "protected")
        doc = Document()
        p = doc.add_paragraph("A line with ")
        p.add_run("a break").add_break()
        p.add_run(" inside it.")
        doc.save(self.src)
        self.assertEqual(
            inventory(self.src.read_bytes(), "docx")[0]["kind"], "protected"
        )

    def test_claim_citation_and_brief(self):
        quote = r"Losses fell after tuning \cite{alpha}."
        self.write(quote + "\n\nThe log lists the losses.", "tex")
        evidence = {"span": "b:01:01", "quote": "The log lists the losses."}
        claim = {"assertion": quote, "quote": quote, "evidence": [evidence]}
        notes = {"b:01:00": {"claims": [claim]}}
        g = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        cited = [e["to"] for e in g.out["claim:b:01:00:0"] if e["type"] == "CITES"]
        self.assertEqual([g.nodes[c]["keys"] for c in cited], [["alpha"]])
        text = brief(g, self.src, build(g, self.src, "b:01:00"))
        self.assertIn("Keep exactly as written", text)
        outline = {
            "schema": "KGEC-outline-3.3",
            "source_sha256": g.raw["source_sha256"],
            "paragraphs": [
                {
                    "id": "P1",
                    "section": "Results",
                    "objective": "Report it",
                    "role": "results",
                    "claims": ["claim:b:01:00:0"],
                }
            ],
        }
        with self.assertRaises(KGECError):
            build(g, self.src, "P1", outline=outline)

    def test_studio_release_keeps_citation(self):
        from kgec.studio import Studio

        source = r"Losses fell after tuning with $n$ workers \cite{alpha}."
        new = r"After tuning with $n$ workers \cite{alpha}, losses fell."
        self.write(source + "\n\nThe log lists the losses.\n", "tex")
        evidence = {"span": "b:01:01", "quote": "The log lists the losses."}
        claim = {"assertion": source, "quote": source, "evidence": [evidence]}
        key = "b:01:00"
        g = ingest(
            self.src,
            review_annotations(self.src, {key: {"claims": [claim]}}, "fixture"),
        )
        app = Studio(self.src, g, self.root / "project", "Ada")

        def act(action, **kw):
            return app.run(dict(action=action, key=key, version=app.version, **kw))

        act("draft", text=new.replace("{alpha}", "{beta}"))
        with self.assertRaises(KGECError):
            act("submit")
        act("draft", text=new)
        act("submit")
        act("assemble")
        c = act("author", reviewer="Ada")["case"]["claims"][0]
        act(
            "technical",
            reviewer="Rae",
            claim=c["obligation"]["id"],
            decision="approve",
            quote=new,
            reason="The reordered sentence keeps the citation and the variable.",
            evidence=[x["id"] for x in c["evidence"]],
            acknowledge=[f["code"] for f in c.get("findings", [])],
        )
        folder = self.root / "project" / act("release")["output"]
        self.assertEqual(
            (folder / "manuscript.tex").read_text(),
            self.src.read_text().replace(source, new),
        )


if __name__ == "__main__":
    unittest.main()
