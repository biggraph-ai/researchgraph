import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kgec.cli import main
from kgec.compiler import approvals_for, compile_document, plan
from kgec.graph import ingest, review_annotations
from kgec.providers import Replay
from kgec.technical import assess, decide, semantic_findings
from kgec.util import KGECError, fingerprint, load, save

A = "b:01:00"
B = "b:01:01"
CLAIM = "claim:" + A + ":0"
SOURCE = "The pilot may reduce costs."
TEXT = "The pilot could reduce costs."
QUOTE = "Pilot records were checked."
EID = "evidence:b:01:01:0:27"


class TechnicalReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / "source.txt"
        self.src.write_text(SOURCE + "\n\n" + QUOTE)
        self.notes = {
            A: {
                "claims": [
                    {
                        "assertion": "Possible reduction",
                        "quote": SOURCE,
                        "evidence": [{"span": B, "quote": QUOTE}],
                    }
                ]
            }
        }
        self.prepare()

    def prepare(self, text=TEXT):
        self.g = ingest(self.src, review_annotations(self.src, self.notes, "fixture"))
        self.p = plan(self.g, self.src, Replay({"candidates": {A: {"html": text}}}))
        self.author = approvals_for(self.p, "Alice", "author", [A])
        self.base = (self.g, self.src, self.p)
        self.out = self.d / "out.txt"

    def record(self, prior=None, **kw):
        opts = {
            "reviewer": "Bob",
            "span": A,
            "claim": CLAIM,
            "decision": "approve",
            "reason": "The pilot remains tentative.",
            "quote": TEXT,
            "evidence": [EID],
        }
        return decide(
            *self.base, self.author if prior is None else prior, **{**opts, **kw}
        )

    def test_context(self):
        r = assess(*self.base, self.author)
        case = r["patches"][0]
        self.assertEqual(case["status"], "PENDING")
        self.assertEqual(case["source"], SOURCE)
        self.assertEqual(case["candidate"], TEXT)
        claim = case["claims"][0]
        self.assertEqual(claim["evidence"][0]["text"], QUOTE)
        self.assertEqual(claim["evidence"][0]["id"], EID)
        self.assertFalse(claim["findings"])
        self.assertNotIn("voice_measure", str(r))

    def test_semantic_changes(self):
        for text, code in [
            ("The pilot reduces costs.", "modality"),
            ("The pilot may not reduce costs.", "negation"),
            ("The pilot may cause lower costs.", "causality"),
            ("The pilot may always reduce costs.", "scope"),
            ("The pilot may significantly reduce costs.", "significance"),
            (TEXT + " Benefits follow.", "added_sentence"),
        ]:
            with self.subTest(code=code):
                self.prepare(text)
                findings = assess(*self.base)["patches"][0]["claims"][0]["findings"]
                self.assertIn(code, [f["code"] for f in findings])
                with self.assertRaises(KGECError):
                    self.record(quote=text)

    def test_meaning_changes_raise_questions(self):
        for source, text, code in [
            ("The pilot outperformed the trial.", "The trial outperformed the pilot.", "reordered_terms"),
            ("Method A outperformed Method B.", "Method B outperformed Method A.", "reordered_terms"),
            ("The effect held (p < 0.05).", "The effect held (p > 0.05).", "comparison_operator"),
            ("We enrolled three cohorts.", "We enrolled five cohorts.", "number_word"),
            ("Aspirin inhibits aggregation.", "Ibuprofen inhibits aggregation.", "changed_terms"),
            ("The drug is effective.", "The drug is ineffective.", "opposite_term"),
            ("The dose was 5 mM daily.", "The dose was 5 nM daily.", "changed_terms"),
            ("A ran hot under dry air. B ran cold.", "A ran hot. B ran cold under dry air.", "reordered_terms"),
        ]:  # fmt: skip
            with self.subTest(text=text):
                self.assertIn(code, [f["code"] for f in semantic_findings(source, text)])

    def test_harmless_edits_raise_no_question(self):
        for source, text in [
            ("The drug is effective.", "This drug was effective."),
            (
                "Method A used 10 kg under dry conditions [7].",
                "Under dry conditions, Method A used 10 kg [7].",
            ),
            (SOURCE, TEXT),
        ]:
            with self.subTest(text=text):
                self.assertEqual(semantic_findings(source, text), [])

    def test_role_swap_needs_acknowledgment(self):
        self.src.write_text("The pilot outperformed the trial.\n\n" + QUOTE)
        self.notes[A]["claims"][0]["quote"] = "The pilot outperformed the trial."
        text = "The trial outperformed the pilot."
        self.prepare(text)
        with self.assertRaises(KGECError):
            self.record(quote=text)
        rows = self.record(quote=text, acknowledge=["reordered_terms"])
        self.assertEqual(assess(*self.base, rows)["status"], "APPROVED")

    def test_approved(self):
        rows = self.record()
        self.assertEqual(len(self.author), 1)
        result = compile_document(*self.base, self.out, rows)
        self.assertEqual(result["technical_review"]["status"], "APPROVED")
        self.assertEqual(result["technical_review"]["reviews_hash"], fingerprint(rows))
        self.assertIn(TEXT, self.out.read_text())

    def test_uncertainty_resolution(self):
        rows = self.record(
            decision="uncertain", reason="Does the evidence support this?", quote=None
        )
        self.assertEqual(assess(*self.base, rows)["status"], "UNCERTAIN")
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, rows)
        with self.assertRaises(KGECError):
            self.record(rows, reviewer="other")
        done = self.record(rows)
        self.assertEqual(done[-1]["previous_hash"], rows[-1]["record_hash"])
        self.assertEqual(assess(*self.base, done)["status"], "APPROVED")
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, done[:1] + done[2:])

    def test_terminal_rejection(self):
        rows = self.record(decision="reject", reason="Unsupported generalization")
        self.assertEqual(assess(*self.base, rows)["status"], "REJECTED")
        with self.assertRaises(KGECError):
            self.record(rows)
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, rows)

    def test_identity(self):
        for name in (" Alice ", "ＡＬＩＣＥ", "alice", "  "):
            with self.subTest(name=name), self.assertRaises(KGECError):
                self.record(reviewer=name)
        rows = self.record([])
        with self.assertRaises(KGECError):
            compile_document(
                *self.base, self.out, rows + approvals_for(self.p, "Bob", "author", [A])
            )

    def test_bad_decisions(self):
        for kw in (
            {"quote": None},
            {"quote": "invented"},
            {"reason": " "},
            {"evidence": []},
            {"evidence": [EID, EID]},
            {"evidence": ["bogus"]},
            {"claim": "unknown"},
            {"span": B},
            {"acknowledge": ["made-up"]},
        ):
            with self.subTest(kw=kw), self.assertRaises(KGECError):
                self.record(**kw)

    def test_no_evidence(self):
        self.notes[A]["claims"][0].pop("evidence")
        self.prepare()
        with self.assertRaises(KGECError):
            self.record(evidence=[])
        rows = self.record(evidence=[], acknowledge=["source_only"])
        self.assertEqual(assess(*self.base, rows)["status"], "APPROVED")

    def test_legacy_cannot_approve(self):
        legacy = {**self.author[0], "role": "technical", "reviewer": "Bob"}
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, self.author + [legacy])

    def test_tamper(self):
        for key, value in [
            ("reason", "Modified"),
            ("claim", "other"),
            ("patch_hash", "0" * 64),
            ("decision", "uncertain"),
            ("reviewer", "Eve"),
            ("evidence", []),
            ("detector_score", 1),
        ]:
            rows = self.record()
            rows[-1][key] = value
            with self.subTest(key=key), self.assertRaises(KGECError):
                compile_document(*self.base, self.out, rows)
        self.assertFalse(self.out.exists())

    def test_stale_candidate(self):
        rows = self.record()
        self.prepare("The pilot might reduce costs.")
        with self.assertRaises(KGECError):
            assess(*self.base, rows)
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            assess(*self.base)

    def test_all_claims(self):
        self.notes[A]["claims"].append(
            {"assertion": "Pilot scope", "must_contain": ["pilot"]}
        )
        self.prepare()
        rows = self.record()
        self.assertEqual(assess(*self.base, rows)["status"], "PENDING")
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, rows)
        done = self.record(
            rows, claim="claim:" + A + ":1", evidence=[], acknowledge=["source_only"]
        )
        compile_document(*self.base, self.out, done)

    def test_preview(self):
        report = compile_document(
            *self.base,
            self.d / "preview.txt",
            self.record(decision="uncertain"),
            preview=True,
        )
        self.assertEqual(report["status"], "UNAPPROVED_PREVIEW")
        self.assertEqual(report["technical_review"]["status"], "UNCERTAIN")

    def test_cli(self):
        save(self.d / "g", self.g.raw)
        save(self.d / "p", self.p)

        def run(action, output, *args):
            return main(
                [
                    "technical",
                    action,
                    str(self.src),
                    str(self.d / "g"),
                    str(self.d / "p"),
                    str(self.d / output),
                    *args,
                ]
            )

        with patch("urllib.request.build_opener", side_effect=AssertionError):
            self.assertEqual(run("inspect", "r"), 0)
            self.assertEqual(run("inspect", "r"), 2)
            self.assertEqual(
                run(
                    "decide",
                    "rows",
                    "--span",
                    A,
                    "--claim",
                    CLAIM,
                    "--decision",
                    "approve",
                    "--reviewer",
                    "Bob",
                    "--reason",
                    "Compared text",
                    "--quote",
                    TEXT,
                    "--evidence",
                    EID,
                ),
                0,
            )
            self.assertEqual(
                run("inspect", "r2", "--previous", str(self.d / "rows")), 0
            )
            self.assertEqual(load(self.d / "r2")["status"], "APPROVED")

    def test_reopen(self):
        rows = self.record()
        revised = self.record(
            rows, decision="uncertain", reason="Check the population again."
        )
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, revised)
        self.assertEqual(assess(*self.base, revised)["status"], "UNCERTAIN")

    def test_flag_resolution(self):
        text = "The pilot may reduce costs. Details follow."
        self.prepare(text)
        result = self.record(
            quote=text,
            acknowledge=["changed_terms", "added_sentence"],
            reason="The second sentence is a transition.",
        )
        self.assertEqual(assess(*self.base, result)["status"], "APPROVED")

    def test_rehashed_missing_evidence(self):
        rows = self.record()
        rows[-1]["evidence"] = []
        rows[-1].pop("record_hash")
        rows[-1]["record_hash"] = fingerprint(rows[-1])
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, rows)

    def test_budget(self):
        with self.assertRaises(KGECError):
            assess(*self.base, max_chars=5)

    def test_condition(self):
        self.prepare("Under wet conditions, the pilot could reduce costs.")
        case = assess(*self.base)["patches"][0]
        self.assertIn("condition", [r["code"] for r in case["claims"][0]["findings"]])

    def test_markdown(self):
        from kgec.technical import brief

        rows = self.record(decision="uncertain", reason="Review.\n<img src=x>")
        report = brief(assess(*self.base, rows))
        for s in (
            SOURCE,
            TEXT,
            QUOTE,
            EID,
            CLAIM,
            "UNCERTAIN",
            "Bob",
            "    <img src=x>",
        ):
            self.assertIn(s, report)
        self.assertNotIn("\n<img", report)

    def test_two_patches(self):
        self.notes[B] = {"claims": [{"assertion": "Records checked"}]}
        self.notes[A]["claims"][0].pop("evidence")
        self.prepare()
        p = plan(
            self.g,
            self.src,
            Replay(
                {
                    "candidates": {
                        A: {"html": TEXT},
                        B: {"html": "Records were checked."},
                    }
                }
            ),
        )
        self.assertEqual(len(p["patches"]), 2)
        rows = approvals_for(p, "Alice", "author", [A, B])
        for i, (sid, text) in enumerate(((A, TEXT), (B, "Records were checked."))):
            rows = decide(
                self.g,
                self.src,
                p,
                rows,
                claim="claim:" + sid + ":0",
                span=sid,
                reviewer="Bob",
                quote=text,
                decision="approve",
                reason="Reviewed source.",
                acknowledge=["source_only"] + ["changed_terms"] * (sid == B),
            )
            if not i:
                with self.assertRaises(KGECError):
                    compile_document(self.g, self.src, p, self.out, rows)
        self.assertEqual(
            compile_document(self.g, self.src, p, self.out, rows)["patches"], 2
        )

    def test_private_cli_inputs(self):
        save(self.d / "g", self.g.raw)
        save(self.d / "p", self.p)
        (self.d / "quote").write_text(TEXT + "\n")
        (self.d / "note").write_text("Verified.\nSecond line.\n")
        args = [
            "technical",
            "decide",
            str(self.src),
            str(self.d / "g"),
            str(self.d / "p"),
            str(self.d / "rows"),
            "--span",
            A,
            "--claim",
            CLAIM,
            "--decision",
            "approve",
            "--reviewer",
            "Bob",
            "--reason-file",
            str(self.d / "note"),
            "--quote-file",
            str(self.d / "quote"),
            "--evidence",
            EID,
        ]
        with patch.dict("os.environ", {"KGEC_MAX_CHARS": "10"}):
            self.assertEqual(main(args), 2)
        self.assertFalse((self.d / "rows").exists())
        self.assertEqual(main(args), 0)
        row = load(self.d / "rows")[0]
        self.assertEqual(row["quote"], TEXT)
        self.assertEqual(row["reason"], "Verified.\nSecond line.")

    def test_author_rejection(self):
        rows = self.record() + approvals_for(self.p, "Alice", "author", [A], "reject")
        self.assertEqual(assess(*self.base, rows)["status"], "REJECTED")
        with self.assertRaises(KGECError):
            compile_document(*self.base, self.out, rows)

    def test_stale_evidence(self):
        rows = self.record()
        self.notes[A]["claims"][0]["evidence"][0]["quote"] = "records were checked."
        self.prepare()
        with self.assertRaises(KGECError):
            assess(*self.base, rows)
