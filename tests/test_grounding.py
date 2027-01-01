import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from kgec.cli import main
from kgec.evidence import analyze, verify
from kgec.literature import Library, fetch
from kgec.neural import Encoder, unit
from kgec.util import KGECError, digest, load, save

CLAIM = "Caching may reduce network latency [7]."
ABSTRACT = (
    "Network latency decreased with caching. No benefit was found in the control group."
)
DOI = "10.1234/example"


class Fake:
    def __init__(self):
        self.identity = {"name": "synthetic-model"}

    def encode(self, text):
        return unit([1, 0] if "control" not in text else [0, 1])


class Grounding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source.md"
        self.src.write_text(CLAIM + "\n\nResponse times fell after enabling a buffer.")
        self.paper = {
            "doi": DOI,
            "title": "Synthetic timing study",
            "abstract": ABSTRACT,
        }
        self.refs = {
            "source_sha256": digest(self.src.read_bytes()),
            "keys": {"7": DOI.upper()},
        }

    def library(self, refs=True):
        return Library({"works": [self.paper]}, self.refs if refs else None)

    def test_grounded(self):
        d = analyze(self.src, library=self.library())
        row = d["claims"][0]
        ref = row["citations"][0]
        self.assertEqual(ref["doi"], DOI)
        hit = ref["passage"]
        self.assertEqual(hit["quote"], ABSTRACT[: hit["end"]])
        self.assertEqual(hit["status"], "UNREVIEWED")
        self.assertIn("modality", hit["flags"])
        self.assertFalse(row["linked"])
        self.assertTrue(verify(self.src, d, library=self.library()))

    def test_unmapped_not_promoted(self):
        row = analyze(self.src, library=self.library(False))["claims"][0]
        self.assertEqual(row["citations"][0]["status"], "UNMAPPED")
        self.assertEqual(row["discovery"][0]["doi"], DOI)

    def test_missing_record(self):
        self.refs["keys"]["7"] = "10.1234/absent"
        row = analyze(self.src, library=self.library())["claims"][0]
        self.assertEqual(row["citations"][0]["status"], "MISSING_RECORD")

    def test_title_is_not_evidence(self):
        self.paper["abstract"] = ""
        ref = analyze(self.src, library=self.library())["claims"][0]["citations"][0]
        self.assertEqual(ref["status"], "METADATA_ONLY")
        self.assertIsNone(ref["passage"])

    def test_no_match(self):
        self.paper["abstract"] = "Apples are grown in orchards."
        ref = analyze(self.src, library=self.library())["claims"][0]["citations"][0]
        self.assertEqual(ref["status"], "NO_MATCH")

    def test_duplicate_identifiers(self):
        with self.assertRaises(KGECError):
            Library({"works": [self.paper, {**self.paper, "doi": DOI.upper()}]})

    def test_stale_mapping(self):
        self.src.write_text(CLAIM + " Changed.")
        with self.assertRaises(KGECError):
            analyze(self.src, library=self.library())

    def test_changed_abstract(self):
        r = analyze(self.src, library=self.library())
        self.paper["abstract"] += " Updated."
        with self.assertRaises(KGECError):
            verify(self.src, r, library=self.library())

    def test_neural_recall(self):
        self.assertFalse(analyze(self.src)["claims"][0]["candidates"])
        r = analyze(self.src, encoder=Fake())
        self.assertEqual(r["claims"][0]["candidates"][0]["cosine"], 1)
        with self.assertRaises(KGECError):
            verify(self.src, r)

    def test_bad_vector(self):
        for v in ([0, 0], [np.nan, 0], [1, np.inf], [[2, 1]]):
            with self.assertRaises(KGECError):
                unit(v)

    def test_model_integrity(self):
        (self.root / "model.onnx").write_bytes(b"not a model")
        with self.assertRaises(KGECError):
            Encoder(self.root)

    @patch("kgec.literature.request")
    def test_consent(self, request):
        with self.assertRaises(KGECError):
            fetch("synthetic")
        request.assert_not_called()

    @patch("kgec.literature.request")
    def test_provider(self, request):
        request.return_value = {
            "resultList": {
                "result": [
                    {
                        "doi": DOI,
                        "title": "T",
                        "abstractText": "<b>Results</b> Testing.",
                        "id": "123",
                        "source": "MED",
                    }
                ]
            }
        }
        result = fetch("synthetic", allowed=True)
        self.assertEqual(result["works"][0]["abstract"], "Results Testing.")
        Library(result)
        result["works"][0]["title"] = "changed"
        with self.assertRaises(KGECError):
            Library(result)

    def test_cli(self):
        lib = self.root / "lib.json"
        refs = self.root / "refs.json"
        out = self.root / "out.json"
        save(lib, {"works": [self.paper]})
        save(refs, self.refs)
        args = [
            str(self.src),
            str(out),
            "--library",
            str(lib),
            "--references",
            str(refs),
        ]
        self.assertEqual(main(["evidence", *args]), 0)
        self.assertEqual(main(["verify-evidence", *args]), 0)
        self.assertEqual(load(out)["summary"]["citation_keys"], 1)

    def test_map_bibtex_exact_key(self):
        bib = self.root / "test.bib"
        bib.write_text(
            "@article{7, title={One}, doi={10.1234/Example}}\n@article{other, title={Two}}"
        )
        path = self.root / "map.json"
        self.assertEqual(main(["reference-map", str(self.src), str(bib), str(path)]), 0)
        self.assertEqual(load(path)["keys"], {"7": DOI})
        self.assertEqual(load(path)["source_sha256"], self.refs["source_sha256"])

    def test_bad_provider(self):
        with (
            patch("kgec.literature.request", return_value={"error": "no records"}),
            self.assertRaises(KGECError),
        ):
            fetch("synthetic", allowed=True)

    def test_download_consent(self):
        from kgec.neural import download

        with patch("urllib.request.urlopen") as request:
            with self.assertRaises(KGECError):
                download(self.root)
            request.assert_not_called()
