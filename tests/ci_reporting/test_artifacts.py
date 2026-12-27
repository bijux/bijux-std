"""Artifact names and case contents do not grant native provenance."""
import importlib
import io
from pathlib import Path
import stat
import sys
import unittest
import zipfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
ARTIFACTS=importlib.import_module('bijux_ci.reporting.artifacts')


def zipped(names):
    value=io.BytesIO()
    with zipfile.ZipFile(value,'w') as archive:
        for name in names:archive.writestr(name,b'{}')
    return value.getvalue()


class ReceiptArchiveTests(unittest.TestCase):
    def test_exact_bounded_receipt_members_have_physical_hashes(self):
        result=ARTIFACTS.archive_members(zipped(['runtime.json','cases.json']),allowed_members={'runtime.json','cases.json'})
        self.assertEqual(set(result['files_sha256']),{'runtime.json','cases.json'})

    def test_missing_extra_duplicate_traversal_and_symbolic_links_refuse(self):
        for names in (['runtime.json'],['runtime.json','cases.json','unowned.json'],['runtime.json','runtime.json'],
                      ['../runtime.json','cases.json'],['nested/../../runtime.json','cases.json']):
            with self.subTest(names=names),self.assertRaises(ValueError):
                ARTIFACTS.archive_members(zipped(names),allowed_members={'runtime.json','cases.json'})
        value=io.BytesIO()
        with zipfile.ZipFile(value,'w') as archive:
            info=zipfile.ZipInfo('runtime.json');info.external_attr=(stat.S_IFLNK|0o777)<<16;archive.writestr(info,b'outside')
        with self.assertRaises(ValueError):ARTIFACTS.archive_members(value.getvalue(),allowed_members={'runtime.json'})
