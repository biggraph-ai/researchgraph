import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("deploy_service", ROOT / "deploy/service.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)

AGENT0 = """OPENAI_API_KEY="stand-in # model"
MONGO_URI=mongodb://127.0.0.1:27017
GOOGLE_CLIENT_ID=gid
GOOGLE_CLIENT_SECRET=gsecret
FACEBOOK_CLIENT_ID=replace-with-facebook-app-id
BIGGRAPH_AGENT0_OIDC_CLIENT_ID=oid
BIGGRAPH_AGENT0_OIDC_CLIENT_SECRET=osecret
BIGGRAPH_AGENT0_SESSION_SECRET=agent0-session
BIGGRAPH_AGENT0_STRIPE_WEBHOOK=agent0-hook
"""


class DeployTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.source = self.dir / "agent0.env"
        self.source.write_text(AGENT0)
        self.folder = self.dir / "secrets"

    def values(self):
        return [deploy.read(self.folder / n) for n in (deploy.SERVICE, deploy.RUNTIME)]

    def test_init_generates_and_copies_but_keeps_runtimes_apart(self):
        deploy.init(self.folder, self.source)
        service, runtime = self.values()
        self.assertEqual(len(service["KGEC_SERVICE_KEY"]), 64)
        self.assertEqual(service["KGEC_SERVICE_KEY"], runtime["KGEC_SERVICE_KEY"])
        self.assertEqual(runtime["OPENAI_API_KEY"], "stand-in # model")
        self.assertEqual(runtime["BIGGRAPH_KGEC_OIDC_CLIENT_ID"], "oid")
        self.assertRegex(runtime["BIGGRAPH_KGEC_CREDS_KEY"], r"^[0-9a-f]{64}$")
        self.assertRegex(runtime["BIGGRAPH_KGEC_CREDS_KEY_IV"], r"^[0-9a-f]{32}$")
        text = (self.folder / deploy.RUNTIME).read_text()
        self.assertNotIn("agent0-session", text)
        self.assertNotIn("agent0-hook", text)
        if os.name == "posix":
            mode = (self.folder / deploy.RUNTIME).stat().st_mode & 0o777
            self.assertEqual(mode, 0o600)

    def test_init_again_keeps_every_value(self):
        deploy.init(self.folder, self.source)
        path = self.folder / deploy.SERVICE
        path.write_text(
            path.read_text().replace("PANGRAM_API_KEY=", "PANGRAM_API_KEY=mine")
        )
        before = self.values()
        deploy.init(self.folder)
        self.assertEqual(self.values(), before)

    def test_check_names_what_is_missing_and_shows_no_value(self):
        deploy.init(self.folder, self.source)
        out = io.StringIO()
        argv = ["service.py", "check", "--secrets", str(self.folder)]
        with mock.patch("sys.argv", argv), contextlib.redirect_stdout(out):
            self.assertEqual(deploy.main(), 1)
        text = out.getvalue()
        self.assertIn("ALPHAXIV_API_KEY is empty", text)
        self.assertIn("optional kgec-service.env: PANGRAM_API_KEY", text)
        for value in (v for file in self.values() for v in file.values() if v):
            self.assertNotIn(value, text)

    def test_run_passes_only_what_the_service_needs(self):
        deploy.init(self.folder, self.source)
        with (
            mock.patch.dict(os.environ, {"PANGRAM_API_KEY": "from elsewhere"}),
            mock.patch("sys.argv", []),
            mock.patch("kgec.service.main") as serve,
        ):
            deploy.run(self.folder, 8790)
            serve.assert_called_once()
            self.assertNotIn("PANGRAM_API_KEY", os.environ)
            self.assertNotIn("OPENAI_API_KEY", os.environ)
            self.assertNotIn("--allow-pangram-upload", deploy.sys.argv)

    def test_run_stops_without_a_key(self):
        with self.assertRaises(SystemExit) as stop:
            deploy.run(self.folder, 8790)
        self.assertIn("Run init first", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
