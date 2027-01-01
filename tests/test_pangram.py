import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kgec.cli import main
from kgec.external import (
    compare_reports,
    import_result,
    manifest,
    measure,
    preflight,
    verify_lock,
)
from kgec.util import KGECError, digest, fingerprint, load, save

TEXT = "Alpha\n\nBeta"


def locked(variant="source", second="Beta"):
    return manifest(
        [("a", "Alpha"), ("b", second)], variant, digest("src"), digest("plan")
    )


def response(text=TEXT):
    return {
        "stage": "STAGE_SUCCESS",
        "version": "4.1",
        "text": text,
        "fraction_ai": 0.3,
        "fraction_ai_assisted": 0.1,
        "fraction_human": 0.6,
        "windows": [
            {
                "start_index": 0,
                "end_index": len(text),
                "text": text,
                "label": "AI-Assisted",
                "confidence": "Low",
            }
        ],
    }


class External(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.lock = locked()
        self.path = self.d / "locked.json"
        save(self.path, self.lock)
        self.calls = []
        self.answers = {
            "models": {"models": ["default"]},
            "balance": {"available_balance_usd": "1.00"},
            "limits": {"qps_limit": 1.5},
            "task": {"task_id": "id"},
            "id": response(),
        }

    def request(self, url, method, headers, payload=None, **kwargs):
        self.calls.append((url, method, payload))
        return self.answers[url.split("/")[-1]]

    def run_measure(self, **kw):
        opts = {
            "allowed": True,
            "confirm": self.lock["lock_hash"],
            "request": self.request,
            "api_key": "fake-key",
            "max_polls": 1,
        }
        return measure(self.path, **{**opts, **kw})

    def test_tamper(self):
        for k, v in [
            ("text", "new"),
            ("variant", "candidate"),
            ("binding", digest("new")),
            ("source_sha256", digest("changed")),
            ("extra", 0),
        ]:
            with self.subTest(k=k), self.assertRaises(KGECError):
                verify_lock({**self.lock, k: v})
        for field, value in [("start", 1), ("end", 100), ("span", "b")]:
            m = copy.deepcopy(self.lock)
            m["offsets"][0][field] = value
            m.pop("lock_hash")
            m["lock_hash"] = fingerprint(m)
            with self.assertRaises(KGECError):
                verify_lock(m)

    def test_preflight(self):
        result = preflight(self.lock)
        self.assertEqual(result["characters"], len(TEXT))
        self.assertEqual(result["words"], 2)
        self.assertNotIn("Alpha", str(result))

    def test_consent(self):
        for opts in (
            {"allowed": False},
            {"allowed": 1},
            {"confirm": "wrong"},
            {"max_chars": 5},
            {"max_words": 1},
            {"max_polls": 0},
            {"timeout": 0},
            {"min_balance": "nan"},
        ):
            with self.subTest(opts=opts), self.assertRaises(KGECError):
                self.run_measure(**opts)
        self.assertFalse(self.calls)

    def test_capabilities(self):
        for key, bad in [
            ("models", {"models": "default"}),
            ("models", {"models": []}),
            ("balance", {"available_balance_usd": "0"}),
            ("limits", {"qps_limit": 0}),
        ]:
            original = self.answers[key]
            self.answers[key] = bad
            with self.assertRaises(KGECError):
                self.run_measure()
            self.answers[key] = original
        with self.assertRaises(KGECError):
            self.run_measure(min_balance="2")
        self.assertFalse(any(c[1] == "POST" for c in self.calls))

    def test_minimized(self):
        r = self.run_measure()
        self.assertEqual(
            [c[2] for c in self.calls if c[1] == "POST"],
            [{"model": "default", "text": TEXT, "public_dashboard_link": False}],
        )
        self.assertNotIn("Alpha", str(r))
        self.assertNotIn("fake-key", str(r))
        self.assertEqual(r["paragraphs"][1]["windows"], [0])
        self.assertEqual(r["review_queue"][0]["spans"], ["a", "b"])
        self.assertEqual(r["measurement"]["version"], "4.1")
        self.assertEqual(r["audit"]["submissions"], 1)

    def test_duplicate(self):
        self.run_measure()
        with self.assertRaises(KGECError):
            self.run_measure()
        self.assertEqual(sum(c[1] == "POST" for c in self.calls), 1)

    def test_resume(self):
        self.answers["id"] = {"stage": "STAGE_PREPROCESSING", "task_id": "id"}
        with self.assertRaises(KGECError):
            self.run_measure()
        self.answers["id"] = response()
        self.calls.clear()
        r = self.run_measure(resume=True)
        self.assertEqual(r["audit"]["submissions"], 0)
        self.assertEqual([c[1] for c in self.calls], ["GET"])
        self.assertTrue(self.calls[0][0].endswith("/task/id"))

    def test_no_unbound_resume(self):
        with self.assertRaises(KGECError):
            self.run_measure(resume=True)
        self.assertFalse(self.calls)

    def test_bad_task(self):
        self.answers["id"] = {**response(), "task_id": "other"}
        with self.assertRaises(KGECError):
            self.run_measure()

    def test_failure(self):
        self.answers["id"] = {"stage": "STAGE_FAILED", "message": "sensitive"}
        with self.assertRaises(KGECError) as e:
            self.run_measure()
        self.assertNotIn("sensitive", str(e.exception))
        self.assertEqual(sum(c[1] == "POST" for c in self.calls), 1)

    def test_normalization(self):
        r = import_result(self.lock, response("Alpha Beta"), "id", "default")
        self.assertFalse(r["review_queue"])
        self.assertFalse(r["measurement"]["exact_text"])
        self.assertEqual(r["paragraphs"][0]["windows"], [])
        with self.assertRaises(KGECError):
            import_result(self.lock, response("Alpha Delta"), "id", "default")

    def test_unverified(self):
        r = response()
        r["windows"][0]["start_index"] = False
        result = import_result(self.lock, r, "id", "default")
        self.assertFalse(result["review_queue"])
        self.assertEqual(result["unmapped_windows"], [0])

    def test_invalid_response(self):
        for field, value in [
            ("fraction_ai", True),
            ("fraction_ai", float("nan")),
            ("fraction_ai", 0.9),
            ("windows", {}),
            ("windows", [None]),
            ("version", None),
            ("stage", "STAGE_FAILED"),
        ]:
            with self.subTest(field=field), self.assertRaises(KGECError):
                import_result(self.lock, {**response(), field: value}, "id", "default")

    def test_comparison(self):
        other = locked("candidate", "Gamma")
        a = import_result(self.lock, response(), "id", "default")
        b = import_result(other, response(other["text"]), "second", "default")
        r = compare_reports(a, b, self.lock, other)
        self.assertEqual(r["difference_percentage_points"], 0)
        self.assertEqual(r["origin"], "imported")
        b["measurement"]["fraction_ai"] = 0
        with self.assertRaises(KGECError):
            compare_reports(a, b, self.lock, other)

    def test_pair_validation(self):
        a = import_result(self.lock, response(), "id", "default")
        for m in (
            manifest([("a", "Alpha")], "candidate", digest("src"), digest("plan")),
            manifest(
                [("a", "Alpha"), ("b", "Beta")],
                "candidate",
                digest("src"),
                digest("other"),
            ),
        ):
            with self.assertRaises(KGECError):
                compare_reports(
                    a,
                    import_result(m, response(m["text"]), "second", "default"),
                    self.lock,
                    m,
                )
        other = locked("candidate")
        for r in (
            import_result(other, {**response(), "version": "4.0"}, "b", "default"),
            import_result(other, response(), "b", "other"),
            self.run_measure(),
        ):
            with self.assertRaises(KGECError):
                compare_reports(a, r, self.lock, other)

    def test_cli_offline(self):
        save(self.d / "raw", response())
        with patch("urllib.request.build_opener", side_effect=AssertionError):
            self.assertEqual(main(["pangram-check", str(self.path)]), 0)
            args = [
                "pangram-import",
                str(self.path),
                str(self.d / "raw"),
                str(self.d / "report"),
                "--task-id",
                "id",
            ]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 2)
            self.assertEqual(load(self.d / "report")["origin"], "imported")
            self.assertEqual(
                main(["pangram", str(self.path), str(self.d / "missing")]), 2
            )

    def test_reservation_after_ambiguous_post(self):
        self.answers["task"] = {}
        with self.assertRaises(KGECError):
            self.run_measure()
        with self.assertRaises(KGECError):
            self.run_measure()
        with self.assertRaises(KGECError):
            self.run_measure(resume=True)
        self.assertEqual(sum(c[1] == "POST" for c in self.calls), 1)

    def test_bad_task_id(self):
        self.answers["task"] = {"task_id": "../task?secret"}
        with self.assertRaises(KGECError):
            self.run_measure()
        self.assertEqual(self.calls[-1][1], "POST")

    def test_overlapping_and_gap(self):
        data = response()
        for a, b in [(0, 5), (5, 7), (7, 11)]:
            data["windows"].append(
                {
                    "start_index": a,
                    "end_index": b,
                    "text": TEXT[a:b],
                    "label": "Human Written",
                    "confidence": "High",
                }
            )
        result = import_result(self.lock, data, "id", "default")
        self.assertEqual([p["windows"] for p in result["paragraphs"]], [[0, 1], [0, 3]])
        self.assertEqual(result["unmapped_windows"], [2])

    def test_mcp_scoped(self):
        from kgec.pangram_mcp import Bridge

        bridge = Bridge([str(self.path), str(self.d / "report")])

        def rpc(method, params):
            return bridge.handle(
                {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
            )

        self.assertIn("error", rpc("tools/list", {}))
        self.assertIn(
            "capabilities",
            rpc("initialize", {"protocolVersion": "2025-06-18"})["result"],
        )
        bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = rpc("tools/list", {})["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["pangram_preflight"])
        result = rpc("tools/call", {"name": "pangram_preflight", "arguments": {}})
        self.assertIn(self.lock["lock_hash"], str(result))
        self.assertNotIn("Alpha", str(result))
        self.assertIn(
            "error",
            rpc(
                "tools/call",
                {"name": "pangram_preflight", "arguments": {"manifest": "bad"}},
            ),
        )
        self.assertIn(
            "error", rpc("tools/call", {"name": "pangram_measure", "arguments": {}})
        )

    def test_mcp_measure(self):
        from kgec.pangram_mcp import Bridge

        bridge = Bridge(
            [
                str(self.path),
                str(self.d / "report"),
                "--confirm-hash",
                self.lock["lock_hash"],
                "--allow-pangram-upload",
            ]
        )
        bridge.handle(
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {"protocolVersion": "2025-06-18"},
            }
        )
        bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        call = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "pangram_measure", "arguments": {}},
        }
        with (
            patch("kgec.pangram.http_json", side_effect=self.request),
            patch.dict("os.environ", {"PANGRAM_API_KEY": "fixture"}),
        ):
            result = bridge.handle(call)
            self.assertFalse(result["result"].get("isError", False))
            self.assertNotIn("Alpha", str(result))
            self.assertNotIn("fraction_ai", str(result))
            self.assertTrue(bridge.handle(call)["result"]["isError"])
        self.assertEqual(sum(c[1] == "POST" for c in self.calls), 1)
        self.assertEqual(load(self.d / "report")["origin"], "pangram-rest")

    def test_selected_lock(self):
        from kgec.compiler import plan
        from kgec.graph import ingest, review_annotations
        from kgec.providers import Replay

        src = "examples/source.txt"
        g = ingest(
            src, review_annotations(src, load("examples/annotations.json"), "fixture")
        )
        save(self.d / "g", g.raw)
        save(self.d / "p", plan(g, src, Replay(load("examples/candidates.json"))))
        args = [
            "lock",
            src,
            str(self.d / "g"),
            str(self.d / "p"),
            str(self.d / "selected"),
            "--variant",
            "candidate",
            "--span",
            "b:01:00",
        ]
        self.assertEqual(main(args + ["--span", "b:01:00"]), 2)
        self.assertEqual(main(args), 0)
        m = verify_lock(load(self.d / "selected"))
        self.assertEqual(len(m["offsets"]), 1)
        self.assertNotIn("Theorem", m["text"])

    def test_brief(self):
        from kgec.external import brief

        r = import_result(self.lock, response(), "id", "default")
        text = brief(self.lock, r)
        self.assertIn("imported", text)
        self.assertNotIn("Alpha", text)
        self.assertIn("AI-Assisted", text)
        r["paragraphs"][0]["windows"] = []
        with self.assertRaises(KGECError):
            brief(self.lock, r)

    def test_normalized_brief(self):
        from kgec.external import brief

        r = import_result(self.lock, response("Alpha Beta"), "id", "default")
        text = brief(self.lock, r)
        self.assertIn("normalized", text)
        self.assertIn("No verified window", text)

    def test_receipt_change(self):
        self.run_measure()
        receipt = next((self.d / ".kgec-pangram").glob("*.task.json"))
        receipt.write_text(
            receipt.read_text().replace('"task_id": "id"', '"task_id": "new"')
        )
        self.calls.clear()
        with self.assertRaises(KGECError):
            self.run_measure(resume=True)
        self.assertFalse(self.calls)

    def test_window_mismatch(self):
        data = response()
        data["windows"][0]["text"] = "Altered"
        r = import_result(self.lock, data, "id", "default")
        self.assertFalse(r["review_queue"])
        self.assertEqual(r["unmapped_windows"], [0])

    def test_timeout(self):
        from kgec.pangram import Pangram

        self.answers["id"] = {"task_id": "id", "stage": "STAGE_PENDING"}
        clock = [0]
        client = Pangram(
            "fixture",
            allowed=True,
            timeout=2,
            clock=lambda: clock[0],
            sleep=lambda delay: clock.__setitem__(0, clock[0] + delay),
            request=self.request,
        )
        with self.assertRaises(KGECError):
            client.poll(TEXT, "id")
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all(method == "GET" for _, method, _ in self.calls))

    def test_live_cli_no_clobber(self):
        save(self.d / "report", {"existing": True})
        with patch("kgec.pangram.http_json", side_effect=AssertionError):
            self.assertEqual(
                main(
                    [
                        "pangram",
                        str(self.path),
                        str(self.d / "report"),
                        "--allow-pangram-upload",
                        "--confirm-hash",
                        self.lock["lock_hash"],
                    ]
                ),
                2,
            )

    def test_wrong_returned_model(self):
        with self.assertRaises(KGECError):
            import_result(
                self.lock, {**response(), "model": "other"}, "id", "requested"
            )

    def test_offline_transport_failure(self):
        def broken(*args, **kwargs):
            raise OSError("fixture-private")

        with self.assertRaises(KGECError) as error:
            self.run_measure(request=broken)
        self.assertNotIn("fixture-private", str(error.exception))

    def test_changed_lock_before_resume(self):
        self.run_measure()
        second = locked("candidate")
        path = self.d / "second.json"
        save(path, second)
        self.calls.clear()
        with self.assertRaises(KGECError):
            measure(
                path,
                allowed=True,
                confirm=second["lock_hash"],
                resume=True,
                request=self.request,
                api_key="fake",
            )
        self.assertFalse(self.calls)

    def test_no_resume_after_corrupted_receipt(self):
        self.run_measure()
        next((self.d / ".kgec-pangram").glob("*.task.json")).write_text("[]")
        self.calls.clear()
        with self.assertRaises(KGECError):
            self.run_measure(resume=True)
        self.assertFalse(self.calls)
