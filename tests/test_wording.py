import unittest

from kgec import wording
from kgec.papers import Papers
from tests.test_papers import PapersCase

TEXT = (
    "The cache stores each result once. Our tests ran on three machines. "
    "Nobody tested the fourth machine.\n"
)
AI = "Keeping one copy saves memory on busy servers."


class WordingTest(PapersCase):
    def setUp(self):
        super().setUp()
        self.paper = self.add(TEXT)
        self.key = self.find(self.paper, "The cache")
        self.text = TEXT.strip()

    def flags(self):
        found = wording.ai_wording(self.p, self.paper)["paragraphs"]
        text = self.p.paragraph(self.paper, self.key)["text"]
        marks = found[0]["sentences"] if found else []
        for m in marks:
            self.assertEqual(text[m["start"] : m["end"]], m["text"])
        return [(m["kind"], m["text"]) for m in marks]

    def accept(self, text, edited=None):
        made = self.p.suggest(self.paper, self.key, text)
        return self.p.decide(made["suggestion"], True, edited)["revision"]

    def save(self, text):
        at = self.p.paragraph(self.paper, self.key)["revision"]
        return self.p.save(self.paper, self.key, text, at)

    def test_only_the_sentence_ai_added_is_flagged(self):
        self.assertEqual(self.flags(), [])
        self.accept(f"{self.text} {AI}")
        self.assertEqual(self.flags(), [("ai", AI)])

    def test_flag_follows_light_edits_and_ends_with_own_words(self):
        self.accept(f"{self.text} {AI}")
        light = "Keeping one copy saves memory on very busy web servers."
        self.save(f"{self.text} {light}")
        self.assertEqual(self.flags(), [("ai_edited", light)])
        self.save(f"{self.text} We store a result once, so less RAM is used.")
        self.assertEqual(self.flags(), [])

    def test_small_ai_fix_to_an_author_sentence_is_mixed(self):
        fixed = "Our tests ran on three servers."
        self.accept(self.text.replace("Our tests ran on three machines.", fixed))
        self.assertEqual(self.flags(), [("ai_edited", fixed)])

    def test_author_sentences_kept_by_ai_are_not_flagged(self):
        own = "I added this sentence about cooling myself."
        self.save(f"{self.text} {own}")
        self.accept(f"{self.text} {own} {AI}")
        self.assertEqual(self.flags(), [("ai", AI)])

    def test_author_changes_made_while_accepting(self):
        self.accept(f"{self.text} {AI}", f"{self.text} My own closing thought.")
        self.assertEqual(self.flags(), [])

    def test_flag_stays_when_text_moves_to_another_paragraph(self):
        paper = self.add(TEXT + "\nThe second paragraph is mine.\n")
        first, second = (self.find(paper, s) for s in ("The cache", "The second"))
        made = self.p.suggest(paper, first, f"{self.text} {AI}")
        at = self.p.decide(made["suggestion"], True)["revision"]
        self.p.save(paper, first, self.text, at)
        moved = f"The second paragraph is mine. {AI}"
        self.p.save(paper, second, moved, self.p.paragraph(paper, second)["revision"])
        found = wording.ai_wording(self.p, paper)["paragraphs"]
        self.assertEqual([f["paragraph"] for f in found], [second])
        self.assertEqual([m["text"] for m in found[0]["sentences"]], [AI])

    def test_restoring_the_original_clears_flags(self):
        self.accept(f"{self.text} {AI}")
        self.p.restore(self.paper, pin="original")
        self.assertEqual(self.flags(), [])


class StyleTest(PapersCase):
    LONG = " ".join(["We wrote this long sentence about caches with many plain words"] * 2)

    def test_samples_are_per_user_and_use_the_uploaded_text(self):
        paper = self.add(f"{self.LONG}. Short end here.\n")
        self.assertIsNone(wording.style(self.p))
        wording.set_sample(self.p, paper, True)
        key = self.find(paper, "We wrote")
        made = self.p.suggest(paper, key, "AI text.")
        self.p.decide(made["suggestion"], True)
        own = wording.style(self.p)
        self.assertTrue(own["examples"][0].startswith("We wrote"))
        self.assertNotIn("AI text", str(own))
        self.assertIsNone(wording.style(Papers.for_user(self.root, "ben")))
        self.p.delete(paper)
        self.assertIsNone(wording.style(self.p))

    def test_style_is_a_note_and_never_blocks(self):
        paper = self.add(f"{self.LONG}. {self.LONG} again.\n\nFinal words.\n")
        wording.set_sample(self.p, paper, True)
        self.p.set_language(paper, True)
        key = self.find(paper, "Final")
        made = self.p.suggest(paper, key, "We ran it. The test passed after a while. Good.")
        self.assertEqual(made["status"], "pending")
        notes = [f for f in made["feedback"] if f["code"] == "author_style"]
        self.assertEqual([f["severity"] for f in notes], ["note"])


class PlaceTest(unittest.TestCase):
    def test_passages_land_in_their_paragraphs(self):
        text = "One two.\n\nThree four. Five."
        window = {"label": "AI-Assisted", "confidence": "High", "offset_verified": True}
        found, missed = wording.place(
            [
                {**window, "start": 4, "end": 21},
                {**window, "start": 0, "end": 3, "label": "Human Written"},
                {**window, "start": None, "end": None, "offset_verified": False},
            ],
            ["a", "b"],
            text,
        )
        self.assertEqual(missed, 1)
        self.assertEqual(
            [(p["paragraph"], p["start"], p["end"], p["text"]) for p in found],
            [("a", 4, 8, "two."), ("b", 0, 11, "Three four.")],
        )


if __name__ == "__main__":
    unittest.main()
