import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from kgec.cli import main
from kgec.compiler import approvals_for, plan
from kgec.graph import ingest, review_annotations
from kgec.schemas import check_plan
from kgec.util import KGECError, fingerprint, load, save
from kgec.voice import (
    attach_preferences,
    build_profile,
    compare,
    evaluate_profile,
    forget,
    learn_preferences,
    retrieve,
    validate_profile,
)


def sample(doc, text, role="results", **kw):
    return dict(
        {
            "author_id": "alice",
            "document_id": doc,
            "role": role,
            "text": text,
            "provenance": "author_verified",
            "split": "train",
            "consent": True,
        },
        **kw,
    )


class AuthorVoice(unittest.TestCase):
    def setUp(self):
        self.rows = [
            sample("A", "We observed a change in speed."),
            sample(
                "B", "The response time may vary under load.", share_with_model=True
            ),
            sample("C", "The delay was short in this experiment."),
            sample("D", "We sampled the delay twice.", "methods"),
            sample("E", "Held-out private result.", split="heldout"),
            sample("F", "UNVERIFIED secret.", provenance="unverified"),
        ]
        self.rules = {
            "author_id": "alice",
            "roles": {
                "results": {
                    "preferred": {"latency": ["response time", "delay"]},
                    "avoid": ["obviously"],
                }
            },
        }
        self.profile = build_profile(self.rows, rules=self.rules)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.source = self.dir / "source.txt"
        self.source.write_text("We measured latency.")
        self.sid = "b:01:00"
        self.g = ingest(
            self.source,
            review_annotations(
                self.source,
                {self.sid: {"role": "results", "claims": ["latency"]}},
                "alice",
            ),
        )

    def test_isolation(self):
        mixed = self.rows + [sample("G", "Bob's data.", author_id="bob")]
        with self.assertRaises(KGECError):
            build_profile(mixed)
        self.assertEqual(
            build_profile(mixed, author="alice", rules=self.rules), self.profile
        )
        with self.assertRaises(KGECError):
            build_profile(mixed, author="bob", rules=self.rules)

    def test_exclusion(self):
        self.assertNotIn("UNVERIFIED", json.dumps(self.profile))
        self.assertNotIn("Held-out private", json.dumps(self.profile))
        profile = build_profile(self.rows[:3])
        self.assertEqual(
            profile["profiles"]["results"], self.profile["profiles"]["results"]
        )
        self.assertEqual(self.profile["profiles"]["methods"]["status"], "provisional")

    def test_explicit_consent(self):
        for value in (False, "yes", 1, None):
            with self.subTest(value=value), self.assertRaises(KGECError):
                build_profile([sample("a", "A.", consent=value)])

    def test_leakage(self):
        for row in (
            sample("A", "Another paragraph.", split="heldout"),
            sample("G", " WE  observed a change in speed. ", split="heldout"),
        ):
            with self.assertRaises(KGECError):
                build_profile([*self.rows, row])

    def test_retrieve_concepts(self):
        found = retrieve(self.profile, "results", "latency")
        self.assertEqual({r["document_id"] for r in found}, {"B", "C"})
        self.assertEqual(retrieve(self.profile, "discussion", "latency"), [])
        self.assertEqual(
            retrieve(self.profile, "results", "latency", exclude_document="B")[0][
                "document_id"
            ],
            "C",
        )

    def test_terminology(self):
        report = compare(
            self.profile, "results", "Obviously, delay varied.", "Latency varied."
        )
        self.assertEqual(report["source_terms"]["avoid"], ["obviously"])
        self.assertEqual(report["source_terms"]["alternatives"], {"delay": "latency"})
        self.assertFalse(report["candidate_terms"]["alternatives"])
        self.assertFalse(
            compare(self.profile, "methods", "delay", "latency")["source_terms"][
                "alternatives"
            ]
        )

    def test_heldout(self):
        r = evaluate_profile(self.profile)
        self.assertEqual(r["roles"]["results"]["documents"], 1)
        self.assertIsNone(r["roles"]["methods"]["mean_distance"])

    def test_version(self):
        p = build_profile(self.rows, previous=self.profile, rules=self.rules)
        self.assertEqual(p["revision"], 2)
        self.assertEqual(p["previous_hash"], self.profile["profile_hash"])
        p["profiles"]["results"]["centroid"]["mean_word_length"] = 90
        with self.assertRaises(KGECError):
            validate_profile(p)

    def test_forget(self):
        revised = forget(self.profile, ["B"])
        self.assertNotIn("response time may", json.dumps(revised))
        self.assertEqual(revised["profiles"]["results"]["verified_documents"], 2)
        self.assertEqual(self.profile["profiles"]["results"]["verified_documents"], 3)
        self.assertNotEqual(revised["heldout"], self.profile["heldout"])
        with self.assertRaises(KGECError):
            forget(self.profile, ["unknown"])

    def propose(self, share=False):
        provider = Mock()
        provider.propose.return_value = ["We measured the latency."]
        p = plan(self.g, self.source, provider, self.profile, allow_voice_upload=share)
        return p, provider.propose.call_args.args[-1]

    def test_provider_minimization(self):
        p, payload = self.propose()
        self.assertEqual(payload, {})
        p, payload = self.propose(True)
        self.assertEqual(payload["examples"], [self.rows[1]["text"]])
        for key in ["author_id", "document_id", "consent", "heldout", "centroid"]:
            self.assertNotIn(key, json.dumps(payload))
        self.assertNotIn(self.rows[1]["text"], json.dumps(p))

    def test_author_feedback(self):
        p, _ = self.propose()
        a = approvals_for(p, "alice", "author", [self.sid])[0]
        a["preference"] = "Keep the context."
        with self.assertRaises(KGECError):
            learn_preferences(p, [{**a, "reviewer": "bob"}])
        m = learn_preferences(p, [a])
        with self.assertRaises(KGECError):
            attach_preferences(self.profile, [{**m[0], "author": "bob"}])
        self.assertEqual(learn_preferences(p, [a], m), m)
        rejection = approvals_for(p, "reviewer", "technical", [self.sid], "reject")
        self.assertFalse(learn_preferences(p, [a, *rejection]))

    def test_delete_requires_exact_file_author_hash(self):
        path = self.dir / "profile.json"
        save(path, self.profile)
        link = self.dir / "link.json"
        link.symlink_to(path)
        key = self.profile["profile_hash"]

        def delete(target, author, confirm):
            return main(
                [
                    "voice",
                    "delete",
                    str(target),
                    "--author",
                    author,
                    "--confirm-hash",
                    confirm,
                ]
            )

        for args in (
            (link, "alice", key),
            (path, "bob", key),
            (path, "alice", "invalid"),
            (self.source, "alice", key),
        ):
            self.assertEqual(delete(*args), 2)
            self.assertTrue(path.exists())
        self.assertEqual(delete(path, "alice", key), 0)
        self.assertFalse(path.exists())
        self.assertEqual(self.source.read_text(), "We measured latency.")

    def test_document_balancing(self):
        rows = [
            sample("a", "First."),
            sample("a", "Three words here."),
            sample("b", "Here are six words in total."),
        ]
        p = build_profile(rows)
        self.assertEqual(p["profiles"]["results"]["centroid"]["mean_sentence_words"], 4)
        self.assertEqual(len(retrieve(p, "results", "words")), 2)

    def test_rehashed_statistics(self):
        self.profile["profiles"]["results"]["samples"] = 100
        self.profile.pop("profile_hash")
        self.profile["profile_hash"] = fingerprint(self.profile)
        with self.assertRaises(KGECError):
            validate_profile(self.profile)

    def test_ambiguous_rules(self):
        for terms in (
            {"preferred": {"time": ["delay"], "latency": ["Delay"]}},
            {"preferred": {"time": []}, "avoid": ["TIME"]},
        ):
            with self.assertRaises(KGECError):
                build_profile(
                    self.rows, rules={"author_id": "alice", "roles": {"results": terms}}
                )

    def test_feature_changes(self):
        report = compare(
            self.profile,
            "results",
            "It varied.",
            "However, it may vary because of load [1].\n\nSee also \\cite{test}.",
        )
        for key in (
            "citation_rate",
            "transition_rate",
            "hedge_rate",
            "subordinator_rate",
            "comma_rate",
        ):
            self.assertGreater(report["changes"][key], 0)

    def test_memory_rejection_and_scope(self):
        p, _ = self.propose()
        a = approvals_for(p, "alice", "author", [self.sid])[0]
        a["preference"] = "Keep context."
        m = learn_preferences(p, [a])
        revised = attach_preferences(self.profile, m)
        self.assertEqual(
            revised["profiles"]["results"]["approved_preferences"], ["Keep context."]
        )
        self.assertEqual(revised["profiles"]["methods"]["approved_preferences"], [])
        rejected = approvals_for(p, "technical", "technical", [self.sid], "reject")
        self.assertEqual(learn_preferences(p, rejected, m), [])
        with self.assertRaises(KGECError):
            learn_preferences(p, [{**rejected[0], "patch_hash": "0" * 64}], m)
        with self.assertRaises(KGECError):
            learn_preferences(p, [a], {})

    def test_plan_profile_binding(self):
        p, _ = self.propose()
        p["profile_sha256"] = "0" * 64
        with self.assertRaises(KGECError):
            check_plan(p)

    def test_roundtrip_profile(self):
        path = self.dir / "profile.json"
        save(path, self.profile)
        self.assertEqual(validate_profile(load(path)), self.profile)
        self.assertEqual(
            validate_profile(json.loads(json.dumps(self.profile, sort_keys=True))),
            self.profile,
        )
