import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from kgec.kel import KelError, lexicon, main, parse, record, render

ROOT = Path(__file__).parents[1]
BENCH = ROOT / "benchmarks" / "kel"
spec = importlib.util.spec_from_file_location("kel_run", BENCH / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


class KelTests(unittest.TestCase):
    def setUp(self):
        self.data = run.read("lexicon.json")
        self.lex = lexicon(self.data)
        self.accept, self.reject = run.read("accept.json"), run.read("reject.json")

    def test_benchmark_and_recorded_results(self):
        r = run.gold(self.accept, self.reject, self.lex, run.Grammar(self.lex))
        for key in ("text_matches_gold", "record_matches_gold", "one_derivation"):
            self.assertEqual(r[key], r["documents"])
        self.assertEqual(r["rejected"], r["reject_cases"])
        self.assertEqual(r["right_reason"], r["reject_cases"])
        self.assertEqual(r, run.read("results.json")["gold"])

    def test_one_text_and_one_derivation_for_every_small_record(self):
        r = run.exhaustive(pairs=500)
        self.assertGreater(r["texts"], 12000)
        for key in ("shared_texts", "not_recovered", "not_one_derivation"):
            self.assertEqual(r[key], 0)

    def test_every_valid_edit_shows_in_the_text(self):
        r = run.single_edits(self.accept, self.lex)
        self.assertEqual(r["valid"], r["valid_and_round_trips"])
        self.assertEqual(r["valid"], r["valid_and_text_changes"])

    def test_damaged_text_is_rejected_or_is_another_record(self):
        r = run.damaged(self.accept, self.lex, 3000)
        self.assertGreater(r["rejected"], 2000)
        self.assertEqual((r["same_record_as_before"], r["not_reproduced"]), (0, 0))

    def test_careless_lexicons_are_refused_or_still_round_trip(self):
        r = run.random_lexicons(6000)
        self.assertGreater(r["texts"], 500)
        self.assertEqual(r["not_recovered"], 0)

    def test_lexicon_words_that_would_break_parsing(self):
        for path, value in (
            (("roles",), ["about"]),
            (("roles",), ["than"]),
            (("kinds", "pump opens"), "a"),
            (("kinds", "set of pumps"), "a"),
            (("states", "most active"), None),
            (("dimensions", "count", "units"), ["one"]),
            (("dimensions", "count", "units"), ["m."]),
            (("verbs", "open", "third"), "closes"),
            (("attributes", "gain", "dimension"), "power"),
        ):
            data = deepcopy(self.data)
            at = data
            for p in path[:-1]:
                at = at[p]
            at[path[-1]] = value
            with self.subTest(path=path, value=value):
                with self.assertRaises(KelError) as e:
                    lexicon(data)
                self.assertEqual(e.exception.code, "lexicon")

    def test_a_wrong_extraction_still_round_trips(self):
        # The limit of the method: KEL checks the record, not where it came from.
        wrong = deepcopy(run.body(self.accept[0]))
        wrong["statements"][1]["then"]["quantity"]["bound"] = "le"
        text = render(wrong, self.lex)
        self.assertEqual(parse(text, self.lex), record(wrong))
        self.assertIn("at most 12.5 L/min", text)

    def test_command_line(self):
        case = self.accept[0]
        with tempfile.TemporaryDirectory() as d:
            source, text = Path(d, "record.json"), Path(d, "text.txt")
            source.write_text(json.dumps(run.body(case)), encoding="utf-8")
            lex, out = str(BENCH / "lexicon.json"), io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["render", lex, str(source)]), 0)
            self.assertEqual(out.getvalue(), case["text"] + "\n")
            text.write_text(out.getvalue(), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["parse", lex, str(text)]), 0)
            self.assertEqual(record(json.loads(out.getvalue())), record(run.body(case)))
            text.write_text(case["text"].replace("pump P1 sh", "pump sh"))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(main(["parse", lex, str(text)]), 1)
            self.assertIn("bare-reference", err.getvalue())


if __name__ == "__main__":
    unittest.main()
