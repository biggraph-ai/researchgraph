import tempfile
import unittest
from pathlib import Path

from kgec.cli import main
from kgec.util import load


class Pilot(unittest.TestCase):
    def test_local_pilot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            cmd = ["pilot", "examples/paragraphs.md", str(path)]
            self.assertEqual(main(cmd), 0)
            result = load(path)
            self.assertEqual(result["status"], "UNREVIEWED")
            self.assertTrue(result["byte_identical"])
            self.assertGreater(result["suggested_claims"], 0)
            self.assertNotIn("Method A", path.read_text())
            self.assertEqual(main(cmd), 2)
