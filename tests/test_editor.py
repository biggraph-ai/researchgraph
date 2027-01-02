"""Paragraph repair, joins, splits and the editing page's own web calls."""

import json
import textwrap
import unittest

import fitz

from kgec.paper_files import parse
from kgec.reports import statement
from kgec.util import KGECError
from kgec.wording import ai_wording

from tests.test_papers import MD, PapersCase

LINE = "the cache keeps every measured result so that a later run can reuse"
BODY = " ".join([LINE] * 5)

FIRST = "We built it. In every single test that we ran on two machines, and\n" + BODY


def write(page, top, text):
    """Lines of equal length, so that running text fills its last line."""
    rows = textwrap.wrap(text, len(LINE))
    page.insert_text((72, top), rows, fontsize=10, fontname="cour")


def paper_pdf(second="still agree with the first run. Then it stops.", first=None):
    """Two pages with a title, headings, a running header, page numbers and a table."""
    with fitz.open() as doc:
        for n in range(1, 4):
            page = doc.new_page()
            page.insert_text((72, 40), f"Ana and Ben: Caches {n}", fontsize=8)
            page.insert_text((300, 800), str(n), fontsize=10)
            if n == 1:
                page.insert_text((150, 90), "A Study of Caches", fontsize=18)
                page.insert_text((72, 130), "1 Introduction", fontsize=10, fontname="hebo")
                write(page, 150, first or FIRST)
            elif n == 2:
                page.insert_text((72, 80), "Runs 1 2 3 4 5 6 7 8", fontsize=10)
                write(page, 110, f"{second} {BODY} ends here.")
                page.insert_text((72, 300), "References", fontsize=10, fontname="hebo")
                page.insert_text((72, 330), "[1] B. Author. A paper about caches.", fontsize=10)
            else:
                page.insert_text((72, 90), "A Details", fontsize=10, fontname="hebo")
                write(page, 110, f"More text. {BODY} ends.")
        return doc.tobytes()


class RepairTest(unittest.TestCase):
    def rows(self, **kw):
        return parse(paper_pdf(**kw), "pdf")

    def test_paragraph_continues_past_page_marks_and_a_table(self):
        rows = self.rows()
        joined = [r for r in rows if r.get("joined")]
        self.assertEqual(len(joined), 1)
        text, part = joined[0]["text"], joined[0]["joined"][0]
        self.assertTrue(text.startswith("We built it."))
        self.assertEqual(part["page"], 2)
        self.assertTrue(text[part["at"] :].startswith(" still agree with"))
        self.assertNotIn("text", part)
        self.assertEqual(sum("still agree" in r["text"] for r in rows), 1)

    def test_headings_marks_references_and_appendix(self):
        kinds = {r["text"]: r["kind"] for r in self.rows()}
        for title in ("A Study of Caches", "1 Introduction", "References", "A Details"):
            self.assertEqual(kinds[title], "section", title)
        for mark in ("1", "2", "3", "Ana and Ben: Caches 2"):
            self.assertEqual(kinds[mark], "page mark", mark)
        self.assertEqual(kinds["[1] B. Author. A paper about caches."], "protected")
        self.assertEqual(kinds["Runs 1 2 3 4 5 6 7 8"], "protected")
        last = next(t for t in kinds if t.startswith("More text."))
        self.assertEqual(kinds[last], "prose")

    def test_uncertain_breaks_are_left_alone(self):
        for case in (
            {"first": BODY + " the end."},
            {"second": "(a) still agree with the first run."},
        ):
            with self.subTest(case):
                self.assertFalse([r for r in self.rows(**case) if r.get("joined")])


class StructureTest(PapersCase):
    def setUp(self):
        super().setUp()
        self.paper = self.add(paper_pdf(), "paper.pdf")

    def rows(self):
        return {
            r["paragraph"]: r
            for r in self.p.document(self.paper)["paragraphs"]
            if r["kind"] == "prose"
        }

    def texts(self):
        return [r["text"] for r in self.rows().values()]

    def split(self, key, at, revision=0):
        text = self.rows()[key]["text"]
        return self.p.split(self.paper, key, text[:at], text[at:], revision)

    def test_split_join_and_restore_lose_no_text(self):
        before = self.texts()
        key = next(iter(self.rows()))
        new = self.split(key, 12)["new_paragraph"]
        self.assertEqual(new, key + "+1")
        newer = self.split(key, 2, 1)["new_paragraph"]
        self.assertEqual([*self.rows()][:3], [key, newer, new])
        self.assertEqual(self.texts()[:2], ["We", "built it."])
        self.p.pin(self.paper, "three parts")
        self.assertEqual(self.p.check(self.paper, new)["feedback"], [])
        rows = self.rows()
        self.p.join(
            self.paper, key, newer, rows[key]["revision"], rows[newer]["revision"]
        )
        self.assertEqual(self.texts()[0], "We built it.")
        with self.assertRaisesRegex(KGECError, "joined or split"):
            self.p.save(self.paper, newer, "Lost text.", rows[newer]["revision"])
        # Bringing back one half must bring back the other half too.
        self.p.restore(self.paper, pin="three parts", paragraph=key)
        self.assertEqual(self.texts()[:2], ["We", "built it."])
        self.p.restore(self.paper, pin="original")
        self.assertEqual(self.texts(), before)
        self.split(key, 12, self.rows()[key]["revision"])
        self.assertIn(key + "+3", self.rows())

    def test_restore_of_one_paragraph_leaves_its_old_partner_alone(self):
        key = next(iter(self.rows()))
        new = self.split(key, 12)["new_paragraph"]
        self.p.pin(self.paper, "split")
        rows = self.rows()
        self.p.save(self.paper, key, "We made it.", rows[key]["revision"])
        self.p.save(self.paper, new, "New second part.", rows[new]["revision"])
        self.p.restore(self.paper, pin="split", paragraph=key)
        self.assertEqual(self.texts()[:2], ["We built it.", "New second part."])

    def test_bad_joins_and_splits_change_nothing(self):
        a, b = [*self.rows()][:2]
        text = self.rows()[a]["text"]
        for call, args in (
            (self.p.join, (b, a, 0, 0)),
            (self.p.join, (a, a, 0, 0)),
            (self.p.join, (a, b, 0, 9)),
            (self.p.join, (a, "b:99:99", 0, 0)),
            (self.p.split, (a, text[:5], "other words", 0)),
            (self.p.split, (a, text, " ", 0)),
        ):
            with self.subTest(args=args[:2]), self.assertRaises(KGECError):
                call(self.paper, *args)
        self.assertEqual(self.p.outline(self.paper)["revision"], 0)
        other = self.add(MD)
        x, y = self.find(other, "Method A"), self.find(other, "Final")
        with self.assertRaisesRegex(KGECError, "from a PDF"):
            self.p.join(other, x, y, 0, 0)

    def test_export_and_compare_follow_the_structure(self):
        a, b = [*self.rows()][:2]
        texts = self.texts()
        self.p.join(self.paper, a, b, 0, 0)
        _, data = self.exported(self.paper, "txt")
        lines = data.decode().split("\n\n")
        self.assertIn(f"{texts[0]} {texts[1]}", lines)
        self.assertNotIn("Ana and Ben: Caches 2", data.decode())
        self.assertIn("References", lines)
        changes = self.p.compare(self.paper, "original")["changes"]
        self.assertEqual([c["paragraph"] for c in changes], [a, b])
        self.assertEqual(changes[1]["after"], "")
        _, old = self.exported(self.paper, "txt", "original")
        self.assertIn(texts[1], old.decode().strip().split("\n\n"))

    def test_ai_wording_is_followed_through_joins_and_splits(self):
        a, b = [*self.rows()][:2]
        made = self.p.suggest(self.paper, a, "We use a cache. It is fast.")
        self.p.decide(made["suggestion"], True)
        self.split(a, 15, 1)
        count = statement(self.p, self.paper)["paragraphs"]
        self.assertEqual(count["ai_suggested"], 2)
        rows = self.rows()
        self.p.join(self.paper, a + "+1", b, rows[a + "+1"]["revision"], 0)
        count = statement(self.p, self.paper)["paragraphs"]
        self.assertEqual((count["ai_suggested"], count["ai_suggested_and_edited"]), (1, 1))

    def test_ai_sentence_keeps_its_flag_through_a_join_and_a_split(self):
        def flagged():
            return {
                p["paragraph"]: [s["text"] for s in p["sentences"]]
                for p in ai_wording(self.p, self.paper)["paragraphs"]
            }

        a, b = [*self.rows()][:2]
        new = "A warm cache answers most of these requests."
        made = self.p.suggest(self.paper, b, f"{new} {self.rows()[b]['text']}")
        self.p.decide(made["suggestion"], True)
        self.assertEqual(flagged(), {b: [new]})
        self.p.join(self.paper, a, b, 0, 1)
        self.assertEqual(flagged(), {a: [new]})
        row = self.rows()[a]
        part = self.split(a, row["text"].index(new), row["revision"])["new_paragraph"]
        self.assertEqual(flagged(), {part: [new]})

    def test_pdf_heading_can_be_edited_but_a_table_cannot(self):
        self.p.save(self.paper, self.find(self.paper, "A Study"), "A Study of Stores", 0)
        with self.assertRaisesRegex(KGECError, "cannot be edited"):
            self.p.save(self.paper, self.find(self.paper, "Runs 1"), "x", 0)

    def test_suggestion_for_a_joined_paragraph_disappears(self):
        a, b = [*self.rows()][:2]
        made = self.p.suggest(self.paper, b, "Other text.")
        self.p.join(self.paper, a, b, 0, 0)
        self.assertEqual(self.p.outline(self.paper)["pending_suggestions"], [])
        with self.assertRaises(KGECError):
            self.p.decide(made["suggestion"], True)
        json.dumps(self.p.document(self.paper))


if __name__ == "__main__":
    unittest.main()
