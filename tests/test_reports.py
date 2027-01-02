import unittest
from unittest.mock import patch

from kgec import reports
from kgec.util import KGECError
from tests.test_papers import PapersCase


class StatementTest(PapersCase):
    def setUp(self):
        super().setUp()
        self.paper = self.add()
        self.a = self.find(self.paper, "Method A")
        self.b = self.find(self.paper, "Final")

    def counts(self):
        made = reports.statement(self.p, self.paper, "Model X 1.0")
        return made["statement"], tuple(made["paragraphs"].values())

    def accept(self, key, text, edited=None):
        made = self.p.suggest(self.paper, key, text)
        return self.p.decide(made["suggestion"], True, edited)["revision"]

    def test_counts_follow_who_wrote_the_current_text(self):
        text, counts = self.counts()
        self.assertEqual(counts, (0, 0, 0))
        self.assertIn("no AI-suggested wording", text)
        first = self.accept(self.a, "Method A was fast.")
        self.accept(self.b, "AI ending.", "My ending.")
        text, counts = self.counts()
        self.assertEqual(counts, (1, 1, 0))
        self.assertIn("Model X 1.0", text)
        self.assertIn("The sections are: Results.", text)
        self.p.save(self.paper, self.a, "Method A was faster.", first)
        self.assertEqual(self.counts()[1], (0, 2, 0))
        self.p.restore(self.paper, revision=first, paragraph=self.a)
        self.assertEqual(self.counts()[1], (1, 1, 0))
        self.p.restore(self.paper, pin="original")
        self.assertEqual(self.counts()[1], (0, 0, 0))

    def test_author_text_and_missing_system_are_plain(self):
        self.p.save(self.paper, self.a, "I wrote this.", 0)
        self.assertEqual(self.counts()[1], (0, 0, 1))
        self.accept(self.b, "AI ending.")
        made = reports.statement(self.p, self.paper)
        self.assertIn("[name and version of the AI system]", made["statement"])
        self.assertIn("pasted", made["add_yourself"])


class ReportTest(PapersCase):
    def setUp(self):
        super().setUp()
        self.paper = self.add()
        self.sent = []
        case = self

        class Client:
            def __init__(self, max_polls):
                pass

            def catalog(self):
                pass

            def submit(self, text):
                case.sent.append(text)
                raise KGECError("lost reply")

        self.client = Client

    def send(self, viewer="v", client=None):
        sha = reports.view(self.p, self.paper, viewer, client)["sha256"]
        reports.send(self.p, self.paper, viewer, sha, client)

    def test_off_unless_the_service_allows_it(self):
        self.assertFalse(reports.view(self.p, self.paper, "v", None)["available"])
        with self.assertRaisesRegex(KGECError, "not available"):
            self.send()

    def test_failed_sends_still_count(self):
        with patch.object(reports, "DAILY_REPORTS", 2):
            for message in ("lost reply", "lost reply", "limit is 2"):
                with self.assertRaisesRegex(KGECError, message):
                    self.send(client=self.client)
        self.assertEqual(len(self.sent), 2)
        item = reports.view(self.p, self.paper, "v", self.client)
        self.assertEqual(item["report"]["state"], "failed")
        # Deleting a paper does not reset the daily limit.
        self.p.delete(self.paper)
        self.paper = self.add()
        with patch.object(reports, "DAILY_REPORTS", 2):
            with self.assertRaisesRegex(KGECError, "limit is 2"):
                self.send(client=self.client)

    def test_text_changed_after_consent_is_not_sent(self):
        sha = reports.view(self.p, self.paper, "v", self.client)["sha256"]
        self.p.save(self.paper, self.find(self.paper, "Final"), "New end.", 0)
        with self.assertRaisesRegex(KGECError, "changed"):
            reports.send(self.p, self.paper, "v", sha, self.client)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
