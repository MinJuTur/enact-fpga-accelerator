"""Exercise bundled evidence lookup and integrity checks without patch data."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .phase6 import Evidence


class EvidenceTest(unittest.TestCase):
    def test_hash_checked_bytes(self):
        with TemporaryDirectory(dir=Path.cwd()) as tmp:
            root = Path(tmp)
            payload = b'{"status":"ok"}\r\n'
            (root/"case.json").write_bytes(payload)
            logical = Path("results/tmp/historical/case.json")
            (root/"index.json").write_text(json.dumps({"files": {
                logical.as_posix(): {"path": "case.json", "sha256": sha256(payload).hexdigest()}
            }}), encoding="utf-8")
            evidence = Evidence(root)
            self.assertEqual(evidence.read(logical), payload)
            (root/"case.json").write_bytes(payload.replace(b"\r\n", b"\n"))
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                evidence.read(logical)

    def test_path_escape_is_rejected(self):
        with TemporaryDirectory(dir=Path.cwd()) as tmp:
            root = Path(tmp)
            logical = Path("case.json")
            (root/"index.json").write_text(json.dumps({"files": {
                "case.json": {"path": "../case.json", "sha256": "unneeded"}
            }}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "escapes"):
                Evidence(root).read(logical)
