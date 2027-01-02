import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from kgec import paper_files, papers
from kgec.feedback import review
from kgec.papers import Papers, user_folder
from kgec.util import KGECError

MD = """# Results

Method A used 42 ms in every run [1].

The cache **may** reduce latency.

| a | b |
| - | - |
| 1 | 2 |

Final remarks close the paper.
"""


def word_file():
    from docx import Document

    doc = Document()
    doc.add_heading("Results", 1)
    doc.add_paragraph("Plain words describe the cache.")
    p = doc.add_paragraph("The method is ")
    p.add_run("very").bold = True
    p.add_run(" fast in every test we ran.")
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def pdf_file(pages=1):
    import fitz

    with fitz.open() as doc:
        for _ in range(pages):
            page = doc.new_page()
            page.insert_text((72, 90), "The cache sys-\ntem is state-\nof-the-art here.")
            page.insert_text((72, 200), "A state-of-the-art baseline used 42 ms.")
        return doc.tobytes()


class PapersCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.p = Papers.for_user(self.root, "ana")

    def add(self, data=MD, name="paper.md", owner=None):
        owner = owner or self.p
        paper = owner.create("My paper")["paper"]
        owner.upload(paper, name, data.encode() if isinstance(data, str) else data)
        return paper

    def find(self, paper, start, owner=None):
        rows = (owner or self.p).outline(paper)["paragraphs"]
        return next(r["paragraph"] for r in rows if r["preview"].startswith(start))

    def exported(self, *args, **kwargs):
        made = self.p.export(*args, **kwargs)
        return made, self.p.exported(made["export"])[1]


class EditTest(PapersCase):
    def test_changed_facts_warn_but_still_save(self):
        paper = self.add()
        key = self.find(paper, "Method A")
        text = "Method A used 45 ms in every run [1], as others found [2]."
        saved = self.p.save(paper, key, text, 0)
        self.assertTrue(saved["saved"])
        codes = {f["code"] for f in saved["feedback"] if f["severity"] == "warning"}
        self.assertLessEqual({"numeric_sequence", "citation_sequence"}, codes)
        _, data = self.exported(paper)
        self.assertEqual(
            data.decode(), MD.replace("Method A used 42 ms in every run [1].", text)
        )

    def test_stale_save_is_refused(self):
        paper = self.add()
        key = self.find(paper, "Final")
        self.p.save(paper, key, "First edit.", 0)
        with self.assertRaisesRegex(KGECError, "changed after you opened"):
            self.p.save(paper, key, "Second edit.", 0)
        self.assertEqual(self.p.paragraph(paper, key)["text"], "First edit.")

    def test_edit_that_breaks_structure_is_refused(self):
        paper = self.add()
        key = self.find(paper, "Final")
        for text in ("One.\n\nTwo.", "# Heading", "", "a\x00b", "x" * 20_001):
            with self.subTest(text=text[:10]), self.assertRaises(KGECError):
                self.p.save(paper, key, text, 0)
        self.assertEqual(self.p.outline(paper)["revision"], 0)

    def test_tables_and_headings_are_not_editable(self):
        paper = self.add()
        for start in ("# Results", "| a"):
            with self.assertRaisesRegex(KGECError, "cannot be edited"):
                self.p.save(paper, self.find(paper, start), "New text.", 0)

    def test_unchanged_text_adds_no_revision(self):
        paper = self.add()
        key = self.find(paper, "Final")
        text = self.p.paragraph(paper, key)["text"]
        self.assertFalse(self.p.save(paper, key, text, 0)["saved"])

    def test_formatting_and_latex_citations_can_change(self):
        paper = self.add()
        self.p.save(paper, self.find(paper, "The cache"), "The cache cuts latency.", 0)
        tex = "\\section{A}\n\nOne claim \\cite{a}.\n\nOther text.\n"
        paper = self.add(tex, "p.tex")
        saved = self.p.save(
            paper, self.find(paper, "One"), "One claim \\cite{a,b}.", 0
        )
        self.assertIn("citation_sequence", {f["code"] for f in saved["feedback"]})
        self.assertEqual(
            self.exported(paper)[1].decode(), tex.replace("{a}.", "{a,b}.")
        )

    def test_word_keeps_formatted_words(self):
        paper = self.add(word_file(), "p.docx")
        key = self.find(paper, "The method")
        with self.assertRaisesRegex(KGECError, "formatted words.*very"):
            self.p.save(paper, key, "The method is fast in every test.", 0)
        self.p.save(paper, key, "Our method is very fast in all tests.", 0)
        made, data = self.exported(paper)
        from docx import Document

        last = Document(BytesIO(data)).paragraphs[-1]
        self.assertEqual(last.text, "Our method is very fast in all tests.")
        self.assertEqual([r.text for r in last.runs if r.bold], ["very"])
        self.assertEqual(made["filename"], "my-paper-author-approved.docx")

    def test_pdf_text_is_joined_and_rebuilt(self):
        paper = self.add(pdf_file(), "p.pdf")
        key = self.find(paper, "The cache")
        self.assertEqual(
            self.p.paragraph(paper, key)["text"],
            "The cache system is state-of-the-art here.",
        )
        self.p.save(paper, key, "The cache is fast.\nIt is small.", 0)
        for fmt in ("docx", "md", "tex", "txt"):
            made, data = self.exported(paper, fmt)
            self.assertIn("layout", made["note"])
            self.assertEqual(made["approval"], "author approved")
            self.assertFalse(made["independently_reviewed"])
            if fmt != "docx":
                self.assertIn(b"The cache is fast. It is small.", data)
        with self.assertRaisesRegex(KGECError, "Export this paper as"):
            self.p.export(paper, "pdf")

    def test_feedback_reads_markup_literally(self):
        items = review("p", "If a<b then stop.", "If a<b & c then stop, 3 times.")
        self.assertIn("numeric_sequence", {i["code"] for i in items})
        self.assertEqual(review("p", "Same.", "Same."), [])


class SuggestionTest(PapersCase):
    def test_suggestion_changes_nothing_until_accepted(self):
        paper = self.add()
        key = self.find(paper, "Final")
        made = self.p.suggest(paper, key, "Closing remarks end the paper.")
        self.assertEqual(self.p.outline(paper)["revision"], 0)
        self.assertEqual(self.exported(paper)[1].decode(), MD)
        self.p.decide(made["suggestion"], True)
        row = self.p.paragraph(paper, key)
        self.assertEqual(row["text"], "Closing remarks end the paper.")
        self.assertEqual(row["history"][0]["origin"], "suggestion accepted by author")
        with self.assertRaises(KGECError):
            self.p.decide(made["suggestion"], True)

    def test_author_can_change_or_decline_a_suggestion(self):
        paper = self.add()
        key = self.find(paper, "Final")
        made = self.p.suggest(paper, key, "Proposed.")
        self.p.decide(made["suggestion"], False)
        self.assertEqual(self.p.outline(paper)["revision"], 0)
        made = self.p.suggest(paper, key, "Proposed.")
        self.p.decide(made["suggestion"], True, "My own words.")
        self.assertEqual(self.p.paragraph(paper, key)["history"][0]["origin"], "suggestion edited by author")

    def test_stale_suggestion_stays_pending(self):
        paper = self.add()
        key = self.find(paper, "Final")
        made = self.p.suggest(paper, key, "Proposed.")
        self.p.save(paper, key, "Newer text.", 0)
        with self.assertRaisesRegex(KGECError, "changed after"):
            self.p.decide(made["suggestion"], True)
        item = self.p.suggestion(made["suggestion"])
        self.assertTrue(item["stale"])
        self.assertEqual(item["status"], "pending")


class VersionTest(PapersCase):
    def test_pin_and_restore_keep_history(self):
        paper = self.add()
        a, b = self.find(paper, "Method A"), self.find(paper, "Final")
        self.p.save(paper, a, "Method A was fast.", 0)
        self.p.pin(paper, "v1")
        self.p.save(paper, a, "Method A was slow.", 1)
        self.p.save(paper, b, "The end.", 0)
        with self.assertRaisesRegex(KGECError, "already pinned"):
            self.p.pin(paper, "v1")
        pinned = self.exported(paper, pin="v1")[1].decode()
        self.assertIn("was fast", pinned)
        self.assertIn("Final remarks", pinned)
        done = self.p.restore(paper, pin="v1")
        self.assertEqual((done["previous_revision"], done["revision"]), (3, 5))
        self.assertEqual(self.exported(paper)[1].decode(), pinned)
        self.p.restore(paper, revision=3)
        self.assertEqual(self.p.paragraph(paper, b)["text"], "The end.")
        self.p.restore(paper, pin="original")
        self.assertEqual(self.exported(paper)[1].decode(), MD)

    def test_paragraph_pin_restores_only_that_paragraph(self):
        paper = self.add()
        a, b = self.find(paper, "Method A"), self.find(paper, "Final")
        self.p.pin(paper, "intro", a)
        self.p.save(paper, a, "Changed.", 0)
        self.p.save(paper, b, "Also changed.", 0)
        self.assertEqual(self.p.restore(paper, pin="intro")["paragraphs"], [a])
        self.assertEqual(self.p.paragraph(paper, b)["text"], "Also changed.")
        with self.assertRaisesRegex(KGECError, "one paragraph"):
            self.p.export(paper, pin="intro")

    def test_damaged_history_stops_export(self):
        paper = self.add()
        self.p.save(paper, self.find(paper, "Final"), "The end.", 0)
        with closing(sqlite3.connect(self.p.path)) as db, db:
            db.execute("UPDATE revisions SET text='Forged.'")
        with self.assertRaisesRegex(KGECError, "damaged"):
            self.p.export(paper)


class StoreTest(PapersCase):
    def test_users_cannot_reach_each_other(self):
        paper = self.add()
        made = self.p.suggest(paper, self.find(paper, "Final"), "The end.")
        export = self.p.export(paper)["export"]
        ben = Papers.for_user(self.root, "ben")
        self.assertEqual(ben.list(), [])
        for call in (
            lambda: ben.outline(paper),
            lambda: ben.export(paper),
            lambda: ben.delete(paper),
            lambda: ben.suggestion(made["suggestion"]),
            lambda: ben.exported(export),
        ):
            with self.assertRaises(KGECError):
                call()
        self.assertEqual(len(self.p.list()), 1)

    def test_user_id_never_becomes_a_path_or_a_shared_folder(self):
        for bad in ("", "../ana", "{{LIBRECHAT_USER_ID}}", "a b", None, "x" * 129):
            with self.subTest(bad=bad), self.assertRaises(KGECError):
                user_folder(bad)
        self.add()
        self.assertFalse([p for p in self.root.rglob("*") if "ana" in p.name])
        self.assertEqual(self.p.path.stat().st_mode & 0o77, 0)

    def test_uploads_are_checked(self):
        paper = self.p.create("x")["paper"]
        for name, data in (
            ("a.exe", b"x"),
            ("a.md", b""),
            ("a.md", b"\xff\xfe"),
            ("a.pdf", b"not a pdf"),
            ("a.docx", b"not a zip"),
        ):
            with self.subTest(name=name), self.assertRaises(KGECError):
                self.p.upload(paper, name, data)
        self.p.upload(paper, "a.md", MD.encode())
        with self.assertRaisesRegex(KGECError, "already has its file"):
            self.p.upload(paper, "a.md", b"Other")

    def test_limits(self):
        with patch.object(paper_files, "MAX_PAGES", 2), self.assertRaises(KGECError):
            paper_files.parse(pdf_file(3), "pdf")
        with patch.object(papers, "MAX_PAPERS", 1):
            self.p.create("one")
            with self.assertRaisesRegex(KGECError, "limit"):
                self.p.create("two")

    def test_hung_worker_is_stopped(self):
        with patch.object(paper_files, "TIMEOUT", 0.01):
            with self.assertRaisesRegex(KGECError, "too long"):
                paper_files.isolated("parse", MD.encode(), fmt="md")

    def test_delete_removes_text_from_disk(self):
        paper = self.add(MD.replace("Final", "Zebra-secret"))
        self.p.save(paper, self.find(paper, "Zebra"), "Zebra-edit stays private.", 0)
        self.p.delete(paper)
        self.assertEqual(self.p.list(), [])
        self.assertNotIn(b"Zebra", self.p.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
