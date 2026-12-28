import hashlib
import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-gh/scripts'))
from foundation_image import trust


class PublicTrustRootTests(unittest.TestCase):
    def test_exact_qualified_public_roots_materialize_without_replacement(self):
        owner=ROOT/'artifacts/foundation-images/trust-controls';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            output=trust.materialize(directory)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(),trust.ROOT_SHA256)
            with self.assertRaises(FileExistsError):trust.materialize(directory)

    def test_changed_or_aliased_roots_are_refused(self):
        owner=ROOT/'artifacts/foundation-images/trust-controls';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as name:
            directory=Path(name);changed=directory/'changed.json';changed.write_text('{}')
            with patch.object(trust,'ROOT',changed),self.assertRaises(ValueError):trust.materialize(directory)
            alias=directory/'alias';alias.symlink_to(trust.ROOT)
            with patch.object(trust,'ROOT',alias),self.assertRaises(ValueError):trust.materialize(directory)
