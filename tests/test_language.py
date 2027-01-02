import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from kgec import language
from kgec.util import KGECError
from tests.test_papers import PapersCase


def codes(items):
    return [f["code"] for f in items]


class RuleTest(unittest.TestCase):
    def find(self, text, terms=None):
        return codes(language.check("p", text, terms))

    def test_each_example_shows_its_rule(self):
        for rule in language.RULES:
            if "avoid" in rule:
                with self.subTest(rule["code"]):
                    self.assertIn(rule["code"], self.find(rule["avoid"]))
                    self.assertEqual(self.find(rule["write"]), [])

    def test_ordinary_prose_passes(self):
        for text in (
            "These results show gains.",
            "We ran parsing, planning and testing the day after.",
            "Costs, including the setup, fell on pages 3–7.",
            "Smith et al. ran 3 tests, e.g. the one in Fig. 3.",
            "The cost $a, b, c, d, e$ is fixed \\cite{a,b,c,d,e}.",
            "The `very` flag is off.",
            "Runs took 20--22 s.",
            "The engine was tested by the vendor.",
            "The file is selected once.",
            "No real skills were tested.",
            "The effect was analyzed earlier \\cite{a}.",
            "The note said ``It is very odd.'' Nobody replied.",
            'One user wrote "This is extremely slow" twice.',
        ):
            with self.subTest(text):
                self.assertEqual(self.find(text), [])

    def test_length_and_breaks(self):
        self.assertEqual(self.find("word " * 30 + "."), [])
        self.assertEqual(self.find("word " * 31 + "."), ["sentence_length"])
        self.assertEqual(self.find("One, two, three, four, five."), ["sentence_breaks"])

    def test_even_sentences_are_flagged_once(self):
        even = "One two three four five six. " * 4
        self.assertEqual(self.find(even), ["sentence_rhythm"])
        self.assertEqual(self.find("Short one here. " + even[:84]), [])

    def test_findings_point_at_the_text(self):
        text = "Costs $x$ fell [@a]. It was very fast."
        found = language.check("p", text)
        self.assertEqual([text[slice(*f["at"])] for f in found], ["It", "very"])

    def test_terms(self):
        terms = language.terms_from_lines("result cache: cache, answer store\nengine\n")
        self.assertEqual(terms, {"result cache": ["cache", "answer store"], "engine": []})
        self.assertEqual(self.find("The result cache is full.", terms), [])
        self.assertEqual(self.find("The Answer store is full.", terms), ["term_variant"])
        for bad in ("a: b\nc: b", "a: a", "a\na", "x" * 81, "a: b\nb"):
            with self.subTest(bad), self.assertRaises(KGECError):
                language.terms_from_lines(bad)
        lines = language.terms_to_lines(terms)
        self.assertEqual(language.terms_from_lines(lines), terms)

    def test_meaning_survives_a_split_but_not_a_loss(self):
        def lost(a, b, intended=()):
            return codes(language.meaning("p", a, b, intended))

        source = "A may use 3 ms and B did not use 4 ms [1]."
        self.assertEqual(lost(source, "B did not use 4 ms [1]. A may use 3 ms."), [])
        self.assertEqual(lost(source, source.replace("may ", "")), ["modality"])
        self.assertEqual(lost(source, source.replace("not ", "")), ["negation"])
        self.assertIn("citation_sequence", lost(source, source.replace(" [1]", "")))
        self.assertIn("quantity_units", lost(source, source.replace("3 ms", "3 s")))
        self.assertEqual(lost(source, source.replace("may ", ""), ["modality"]), [])
        with self.assertRaises(KGECError):
            lost(source, source, ["anything"])


class PaperLanguageTest(PapersCase):
    BAD = "Moreover, it is very late."
    GOOD = "The closing remarks end the paper."

    def setUp(self):
        super().setUp()
        self.paper = self.add()
        self.key = self.find(self.paper, "Final")

    def test_off_by_default_behaves_as_before(self):
        self.p.propose_language(self.paper, {"remarks": ["notes"]})
        self.assertFalse(self.p.language(self.paper)["enabled"])
        self.assertIsNone(self.p.outline(self.paper)["language"])
        with patch.object(language, "check") as check:
            with patch.object(language, "meaning") as meaning:
                made = self.p.suggest(self.paper, self.key, self.BAD)
                self.p.check(self.paper, self.key, self.BAD)
                self.p.decide(made["suggestion"], True)
        check.assert_not_called()
        meaning.assert_not_called()
        self.assertEqual(made["status"], "pending")

    def test_ai_text_must_pass_first(self):
        self.p.set_language(self.paper, True)
        made = self.p.suggest(self.paper, self.key, self.BAD)
        self.assertEqual((made["status"], made["tries_left"]), ("needs changes", 4))
        self.assertIn("empty_emphasis", codes(made["feedback"]))
        self.assertEqual(self.p.outline(self.paper)["pending_suggestions"], [])
        made = self.p.suggest(self.paper, self.key, self.GOOD)
        self.assertEqual(made["status"], "pending")

    def test_ai_cannot_drop_a_citation_unless_asked(self):
        self.p.set_language(self.paper, True)
        key = self.find(self.paper, "Method A")
        text = "Method A used 42 ms in every run."
        made = self.p.suggest(self.paper, key, text)
        self.assertIn("citation_sequence", codes(made["feedback"]))
        allowed = ["citation_sequence", "numeric_sequence"]
        made = self.p.suggest(self.paper, key, text, intended_changes=allowed)
        self.assertEqual(made["status"], "pending")
        self.assertIn("citation_sequence", codes(made["feedback"]))

    def test_author_sees_failing_text_after_the_last_try(self):
        self.p.set_language(self.paper, True)
        states = [
            self.p.suggest(self.paper, self.key, self.BAD) for _ in range(language.TRIES)
        ]
        self.assertEqual(
            [s["status"] for s in states],
            ["needs changes"] * (language.TRIES - 1) + ["pending"],
        )
        item = self.p.suggestion(states[-1]["suggestion"])
        self.assertIn("empty_emphasis", codes(item["feedback"]))

    def test_author_edits_are_never_blocked(self):
        self.p.set_language(self.paper, True, {"remarks": ["notes"]})
        saved = self.p.save(self.paper, self.key, "It is very late for notes.", 0)
        self.assertTrue(saved["saved"])
        found = {f["code"] for f in saved["feedback"] if f["severity"] == "language"}
        self.assertEqual(found, {"unclear_subject", "empty_emphasis", "term_variant"})

    def test_turning_off_keeps_terms(self):
        self.p.set_language(self.paper, True, {"remarks": ["notes"]})
        self.assertEqual(self.p.outline(self.paper)["language"], "clear")
        off = self.p.set_language(self.paper, False)
        self.assertEqual((off["enabled"], off["terms"]), (False, {"remarks": ["notes"]}))

    def test_store_from_the_first_release_still_opens(self):
        with closing(sqlite3.connect(self.p.path)) as db, db:
            db.executescript(
                "DROP TABLE languages; DROP TABLE attempts; DROP TABLE reports; "
                "DROP TABLE report_log; DROP TABLE styles; PRAGMA user_version=0;"
            )
        self.assertFalse(self.p.language(self.paper)["enabled"])
        self.assertEqual(len(self.p.list()), 1)
        self.p.propose_language(self.paper, {})


if __name__ == "__main__":
    unittest.main()
