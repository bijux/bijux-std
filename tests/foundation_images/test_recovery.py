"""Exact-source classification is a technical fact, never a recovery capability."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import contracts, evidence, recovery
from tests.foundation_images import test_oci as oci_fixture
from tests.foundation_images import test_release as release_fixtures


class RecoveryClassificationTests(unittest.TestCase):
    def setUp(self):
        with patch.object(oci_fixture, 'REVISION', recovery.SOURCE_REVISION):
            fixture = release_fixtures.ReleaseOrderingTests();fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.layout = fixture.layout;self.request = fixture.request
        self.sources = {name: ('represented exact prior source ' + name).encode() for name in recovery.SOURCE_FILES}
        self.hashes = {name: evidence.sha256(body) for name,body in self.sources.items()}
        source_map = patch.object(recovery, 'SOURCE_FILES', self.hashes);source_map.start();self.addCleanup(source_map.stop)
        self.native = {'repository': self.request['repository'], 'repository_id': self.request['repository_id'],
            'owner_id': self.request['owner_id'], 'workflow': contracts.profile(self.request['repository'])['workflow'],
            'source_revision': recovery.SOURCE_REVISION, 'run_id': 81, 'attempt': 1,
            'status': 'completed', 'conclusion': 'failure', 'promote_job_id': 91, 'promote_check_id': 92}
        publisher = {key:self.native[key] for key in ('repository', 'repository_id', 'owner_id', 'workflow',
                     'source_revision', 'run_id', 'attempt')}
        self.claim = {'schema_version': 1, 'kind': 'foundation-image-publication-claim',
            'request': contracts.request_identity(self.request), 'request_sha256': contracts.request_sha256(self.request),
            'publisher': publisher}

    def invoke(self):
        return recovery.pre_copy_refusal(self.request, claim=self.claim, native=self.native,
            layout_root=self.layout, source_files=self.sources)

    def test_known_contract_with_complete_canonical_graph_has_no_grant_or_lease_release(self):
        result = self.invoke()
        self.assertEqual(result['status'], 'pre-copy-refusal')
        self.assertEqual(result['image_digest'], self.request['image_digest'])
        self.assertFalse(result['protected_copy_reachable'])
        self.assertFalse(result['provider_authenticated'])
        self.assertFalse(result['lease_release_authorized'])
        self.assertFalse(result['retry_authorized'])

    def test_modified_missing_or_extra_source_bytes_refuse(self):
        original = copy.deepcopy(self.sources)
        for change in ('modified', 'missing', 'extra'):
            self.sources = copy.deepcopy(original)
            name = next(iter(self.sources))
            if change == 'modified':self.sources[name] += b'\n'
            elif change == 'missing':self.sources.pop(name)
            else:self.sources['other.py'] = b'unverified'
            with self.subTest(change=change), self.assertRaises(ValueError):self.invoke()

    def test_another_source_run_attempt_claim_or_nonfailed_execution_refuses(self):
        original = copy.deepcopy(self.native)
        for key,value in [('source_revision','f'*40),('run_id',82),('attempt',2),('conclusion','success'),
                          ('promote_job_id',True),('repository_id',True)]:
            self.native = {**original,key:value}
            with self.subTest(key=key), self.assertRaises(ValueError):self.invoke()
        self.native = original;self.claim['request_sha256'] = 'f'*64
        with self.assertRaises(ValueError):self.invoke()

    def test_addressable_or_changed_candidate_is_outside_the_known_refusal(self):
        fixture = oci_fixture.LayoutTests()
        with patch.object(oci_fixture, 'REVISION', recovery.SOURCE_REVISION):
            fixture.setUp();digest = fixture.layout(nested=True)
        self.addCleanup(fixture.doCleanups)
        original = self.layout;self.layout = fixture.root
        # An already addressable wrapper cannot be classified from another graph's digest.
        with self.assertRaises(ValueError):self.invoke()
        self.layout = original
        blob = next((self.layout/'blobs/sha256').iterdir());blob.write_bytes(b'changed')
        with self.assertRaises(ValueError):self.invoke()


if __name__ == '__main__':
    unittest.main()
