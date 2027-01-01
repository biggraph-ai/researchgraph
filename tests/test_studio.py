import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kgec.graph import ingest, review_annotations
from kgec.research import extract
from kgec.studio import Studio
from kgec.util import KGECError, load

A, B = "b:01:01", "b:01:02"
TEXT = "Under dry conditions, Method A used 10% fewer tokens than Method B [7]."
SECOND = "Under dry conditions, Trial A lasted 20 ms [8]."


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "pilot.md"
        self.src.write_bytes(Path("examples/paragraphs.md").read_bytes())
        notes = extract(ingest(self.src))
        for sid, target, quote in [
            (
                A,
                "b:01:03",
                "Dry run token counts were 90 for Method A and 100 for Method B.",
            ),
            (B, "b:01:04", "Trial A elapsed time was 20 ms in the dry run."),
        ]:
            notes["annotations"][sid]["claims"][0]["evidence"] = [
                {"span": target, "quote": quote}
            ]
        self.g = ingest(self.src, review_annotations(self.src, notes, "fixture"))
        self.app = self.open()

    def open(self, **kw):
        return Studio(self.src, self.g, self.root / "project", "Ada", **kw)

    def act(self, action, key=A, **kw):
        return self.app.run(
            dict(action=action, key=key, version=self.app.version, **kw)
        )

    def submit(self, key=A, text=TEXT):
        self.act("draft", key, text=text)
        self.act("submit", key)

    def review(self, key=A, name="Rae"):
        c = self.act("author", key, reviewer="Ada")["case"]["claims"][0]
        return self.act(
            "technical",
            key,
            reviewer=name,
            claim=c["obligation"]["id"],
            decision="approve",
            quote=TEXT,
            reason="Compared token counts against the dry run table.",
            evidence=[x["id"] for x in c["evidence"]],
            acknowledge=[],
        )

    def test_release_and_reopen(self):
        self.submit()
        self.act("assemble")
        self.act("preview")
        with self.assertRaises(KGECError):
            self.act("release")
        self.assertEqual(self.review()["audit"]["status"], "READY_TO_COMPILE")
        self.app = self.open()
        folder = self.root / "project" / self.act("release")["output"]
        self.assertIn(TEXT, (folder / "manuscript.md").read_text())
        self.assertEqual(load(folder / "report.json")["status"], "REVIEW_APPROVED")
        self.assertNotIn(TEXT, self.src.read_text())

    def test_reopen_after_screening_update(self):
        self.submit()
        self.act("assemble")
        with patch("kgec.technical._term_findings", return_value=[]):
            self.review()
        extra = {"code": "new", "question": "New?", "before": [], "after": []}
        with patch("kgec.technical._term_findings", return_value=[extra]):
            self.app = self.open()
            view = self.act("view")
            self.assertEqual(view["case"]["status"], "PENDING")
            self.assertTrue(view["audit"]["paragraphs"][0]["author_approved"])
            with self.assertRaises(KGECError):
                self.act("release")

    def test_rejection_survives_screening_update(self):
        self.submit()
        self.act("assemble")
        claim = self.act("view")["case"]["claims"][0]["obligation"]["id"]
        fields = dict(reviewer="Rae", claim=claim, quote=None, evidence=[])
        for decision in ("uncertain", "reject"):
            self.act("technical", decision=decision, reason="No.", acknowledge=[], **fields)
        extra = {"code": "new", "question": "New?", "before": [], "after": []}
        with patch("kgec.technical._term_findings", return_value=[extra]):
            self.app = self.open()
            self.assertEqual(self.act("view")["case"]["status"], "REJECTED")

    def test_stale_tab(self):
        other = self.open()
        self.submit()
        with self.assertRaises(KGECError):
            other.run({"action": "draft", "version": 0, "key": A, "text": "lost"})

    def test_wrong_author(self):
        self.submit()
        with self.assertRaises(KGECError):
            Studio(self.src, self.g, self.root / "project", "Other")

    def test_changed_source(self):
        self.submit()
        self.src.write_text("changed")
        with self.assertRaises(KGECError):
            self.act("assemble")

    def test_protected(self):
        with self.assertRaises(KGECError):
            self.act("draft", "b:01:03", text=TEXT)

    def test_guard(self):
        self.act("draft", text=TEXT.replace("10%", "99%"))
        with self.assertRaises(KGECError):
            self.act("submit")

    def test_no_self_review(self):
        self.submit()
        self.act("assemble")
        with self.assertRaises(KGECError):
            self.review(name="Ada")

    def test_revision(self):
        self.submit()
        self.act("assemble")
        self.review()
        self.assertIsNone(self.act("draft", text=TEXT + " Details follow.")["audit"])
        with self.assertRaises(KGECError):
            self.act("release")
        self.act("submit")
        self.assertFalse(
            self.act("assemble")["audit"]["paragraphs"][0]["author_approved"]
        )

    def test_outline(self):
        self.app = Studio(
            self.src,
            self.g,
            self.root / "outline",
            "Ada",
            outline=load("examples/outline.json"),
            fmt="docx",
        )
        self.submit("P1")
        with self.assertRaises(KGECError):
            self.act("assemble", "P1")
        self.submit("P2", SECOND)
        self.act("assemble", "P1")
        self.assertEqual(self.act("preview", "P1")["audit"]["format"], "docx")

    @patch("kgec.studio.external.measure")
    def test_offline(self, measure):
        self.submit()
        lock = self.act("lock")["lock"]
        with self.assertRaises(KGECError):
            self.act("measure", confirm=lock["lock_hash"])
        measure.assert_not_called()

    @patch("kgec.studio.external.measure")
    def test_wrong_consent(self, measure):
        self.app = self.open(allow_pangram=True)
        self.submit()
        self.act("lock")
        with self.assertRaises(KGECError):
            self.act("measure", confirm="old")
        measure.assert_not_called()

    def test_keep_original_after_draft(self):
        self.submit()
        self.act("draft", B, text="unfinished")
        with self.assertRaises(KGECError):
            self.act("assemble")
        self.act("keep", B)
        report = self.act("assemble")["audit"]
        self.assertIn(B, report["retained"])
        self.assertEqual(self.act("view", B)["revisions"][0]["text"], "unfinished")

    def test_unrelated_approval_reused(self):
        self.submit()
        self.act("assemble")
        self.review()
        self.submit(B, SECOND)
        report = self.act("assemble")["audit"]
        self.assertTrue(report["paragraphs"][0]["author_approved"])
        self.assertEqual(report["paragraphs"][0]["technical_status"], "APPROVED")
        self.assertEqual(report["status"], "REVIEW_REQUIRED")

    def test_altered_checkpoint(self):
        self.submit()
        path = self.app.path(self.app.version)
        path.write_text(path.read_text().replace("Ada", "Eve"))
        with self.assertRaises(KGECError):
            self.open()

    @patch("kgec.studio.external.measure")
    def test_confirmed_evaluation_isolated(self, measure):
        from kgec.external import import_result

        self.app = self.open(allow_pangram=True)
        self.submit()
        before = self.act("assemble")["audit"]
        lock = self.act("lock")["lock"]

        def result(path, **kw):
            self.assertTrue(kw["allowed"])
            self.assertEqual(kw["confirm"], lock["lock_hash"])
            self.assertEqual(load(path)["text"], TEXT)
            return import_result(
                load(path),
                {
                    "stage": "STAGE_SUCCESS",
                    "version": "4.1",
                    "text": TEXT,
                    "fraction_ai": 0.3,
                    "fraction_ai_assisted": 0.1,
                    "fraction_human": 0.6,
                    "windows": [],
                },
                "fixture",
                "default",
            )

        measure.side_effect = result
        outcome = self.act("measure", confirm=lock["lock_hash"])
        self.assertTrue(outcome["evaluation"])
        self.assertEqual(outcome["audit"], before)
        self.act("measure", confirm=lock["lock_hash"])
        measure.assert_called_once()

    def http(self):
        import json
        from http.client import HTTPConnection
        from threading import Thread

        from kgec.workspace import server

        h = server(self.app)
        t = Thread(target=h.serve_forever, args=(0.01,), daemon=True)
        t.start()
        self.addCleanup(h.server_close)
        self.addCleanup(h.shutdown)

        def send(data=None, path="/api", **kwargs):
            headers = {
                "Origin": h.origin,
                "Content-Type": "application/json",
                "Authorization": "Bearer " + h.token,
            }
            conn = HTTPConnection(*h.server_address, timeout=3)
            try:
                conn.request(
                    "GET" if data is None else "POST",
                    path,
                    json.dumps(data) if data else None,
                    headers | kwargs,
                )
                r = conn.getresponse()
                return r.status, r.read()
            finally:
                conn.close()

        return send

    def test_access_control(self):
        send = self.http()
        for path in ["/", "/app.css", "/app.js"]:
            self.assertEqual(send(path=path)[0], 200)
        self.assertEqual(send(path="/00000000.json")[0], 404)
        for kw in [
            {"Origin": "https://example.org"},
            {"Authorization": "Bearer wrong"},
            {"Host": "example.org"},
        ]:
            self.assertEqual(send({"action": "open"}, **kw)[0], 403)
        self.assertEqual(send({"action": "open"})[0], 200)

    def test_download_only_verified_artifact(self):
        send = self.http()
        self.submit()
        self.act("assemble")
        folder = self.act("preview")["output"]
        self.assertEqual(send({"action": "download", "folder": "../"})[0], 400)
        self.assertIn(TEXT.encode(), send({"action": "download", "folder": folder})[1])
        (self.app.root / folder / "preview.md").write_text("tamper")
        self.assertEqual(send({"action": "download", "folder": folder})[0], 400)

    def secure(self):
        from kgec.access import Access, create

        self.vault = self.root / "private.json"
        create(
            self.vault,
            "Ada",
            "first example passphrase",
            "Rae",
            "other example passphrase",
        )
        self.auth = Access(self.vault)
        self.app = self.open_secure()
        self.a = self.auth.login("Ada", "first example passphrase")
        self.t = self.auth.login("Rae", "other example passphrase")

    def open_secure(self):
        return Studio(self.src, self.g, self.root / "secure", "Ada", access=self.auth)

    def request(self, session, action, **kw):
        return self.app.run(
            {"key": A, "action": action, "version": self.app.version, **kw},
            session=session,
        )

    def secure_plan(self):
        self.secure()
        self.request(self.a, "draft", text="Earlier private notes")
        self.request(self.a, "draft", text=TEXT)
        self.request(self.a, "submit")
        self.request(self.a, "assemble")
        return self.request(self.a, "author")["case"]["claims"][0]

    def test_authenticated_release(self):
        from kgec.access import verify_release

        c = self.secure_plan()
        with self.assertRaises(KGECError):
            self.request(self.a, "release")
        self.request(
            self.t,
            "technical",
            claim=c["obligation"]["id"],
            decision="approve",
            quote=TEXT,
            reason="Compared amounts to the linked table.",
            evidence=[x["id"] for x in c["evidence"]],
            acknowledge=[],
        )
        self.app = self.open_secure()
        folder = self.app.root / self.request(self.a, "release")["output"]
        self.assertTrue(verify_release(folder, self.auth))
        send = self.http()
        query = {"action": "download", "folder": folder.name}
        auth = {"X-KGEC-Session": self.a}
        self.assertEqual(send(query, **auth)[0], 200)
        self.assertEqual(send(query, **{"X-KGEC-Session": self.t})[0], 400)
        (folder / "reviews.json").write_text("[]")
        self.assertEqual(send(query, **auth)[0], 400)
        with self.assertRaises(KGECError):
            verify_release(folder, self.auth)

    def test_roles(self):
        self.secure_plan()
        for session, action in [
            (self.t, "author"),
            (self.t, "release"),
            (self.a, "technical"),
            (self.t, "draft"),
            (self.t, "lock"),
            (None, "view"),
        ]:
            with self.assertRaises(KGECError):
                self.request(session, action)
        with self.assertRaises(KGECError):
            self.request(self.a, "author", reviewer="Rae")
        result = self.request(self.t, "view")
        self.assertNotIn("Earlier private notes", str(result))
        self.assertEqual(result["case"]["candidate"], TEXT)

    def test_expiry_and_logout(self):
        self.secure()
        self.auth.logout(self.a)
        with self.assertRaises(KGECError):
            self.request(self.a, "view")
        with (
            patch("kgec.access.monotonic", return_value=1e12),
            self.assertRaises(KGECError),
        ):
            self.request(self.t, "view")

    def test_login_limit(self):
        self.secure()
        for _ in range(5):
            with self.assertRaises(KGECError):
                self.auth.login("Ada", "invalid")
        with self.assertRaises(KGECError):
            self.auth.login("Ada", "first example passphrase")

    def test_account_boundaries(self):
        from kgec.access import create

        for name, password in [
            (" ada ", "other example passphrase"),
            ("ADA", "other example passphrase"),
            ("Rae", "first example passphrase"),
            ("Rae", "short"),
        ]:
            with self.assertRaises(KGECError):
                create(
                    self.root / "bad", "Ada", "first example passphrase", name, password
                )

    def test_checkpoint_rehash(self):
        import json

        from kgec.util import fingerprint

        self.secure_plan()
        path = self.app.path(self.app.version)
        data = load(path)
        data["state"]["rows"] = []
        data["hash"] = fingerprint(data["state"])
        path.write_text(json.dumps(data))
        with self.assertRaises(KGECError):
            self.open_secure()

    def test_preview_is_not_release(self):
        from kgec.access import verify_release

        self.secure_plan()
        folder = self.app.root / self.request(self.a, "preview")["output"]
        with self.assertRaises(KGECError):
            verify_release(folder, self.auth)

    def test_http_session(self):
        import json

        self.secure()
        send = self.http()
        query = {"action": "open"}
        self.assertEqual(json.loads(send(query)[1]), {"login": True})
        self.assertEqual(
            send({"action": "draft", "text": TEXT, "key": A, "version": 0})[0], 400
        )
        status, response = send(
            {"action": "login", "name": "Ada", "password": "first example passphrase"}
        )
        self.assertEqual(status, 200)
        headers = {"X-KGEC-Session": json.loads(response)["session"]}
        self.assertEqual(json.loads(send(query, **headers)[1])["role"], "author")
        self.assertEqual(send({"action": "logout"}, **headers)[0], 200)
        self.assertEqual(send(query, **headers)[0], 400)

    def test_secure_and_demo_are_separate(self):
        self.secure()
        with self.assertRaises(KGECError):
            Studio(self.src, self.g, self.root / "secure", "Ada")
        with self.assertRaises(KGECError):
            self.open(access=self.auth)

    def test_cli_provision(self):
        from kgec.access import Access
        from kgec.cli import main

        path = self.root / "vault.json"
        with patch(
            "kgec.access.getpass",
            side_effect=["secret phrase one"] * 2 + ["secret phrase two"] * 2,
        ):
            self.assertEqual(
                main(
                    [
                        "accounts-init",
                        str(path),
                        "--author",
                        "Ada",
                        "--specialist",
                        "Rae",
                    ]
                ),
                0,
            )
        self.assertNotIn("secret phrase", path.read_text())
        self.assertEqual(Access(path).names["technical"], "Rae")

    def test_consent_required_and_bound_to_revision(self):
        self.secure()
        self.request(self.a, "draft", text=TEXT)
        data = {"voice": 4, "fidelity": 5, "consent": True}
        for changes in [{"voice": 6}, {"fidelity": False}, {"consent": False}]:
            with self.assertRaises(KGECError):
                self.request(self.a, "rate", **(data | changes))
        with self.assertRaises(KGECError):
            self.request(self.t, "rate", **data)
        result = self.request(self.a, "rate", **data)
        self.assertEqual(result["rating"]["voice"], 4)
        self.assertNotIn("rating", self.request(self.t, "view"))
        self.assertIsNone(
            self.request(self.a, "draft", text=TEXT + " More details.")["rating"]
        )

    def test_validation_report_and_withdrawal(self):
        from kgec.validation import report

        self.secure_plan()
        self.request(self.a, "rate", voice=3, fidelity=4, consent=True)
        summary = report(self.app.root, self.auth)
        self.assertEqual(summary["rated"], 1)
        self.assertEqual(summary["voice_mean"], 3)
        self.assertNotIn("Ada", str(summary))
        self.assertNotIn(TEXT, str(summary))
        self.request(self.a, "withdraw")
        self.assertEqual(report(self.app.root, self.auth)["status"], "PENDING")
