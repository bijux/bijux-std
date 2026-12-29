"""Represented GitHub responses exercise immutable mapping publication ordering."""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import evidence, mapping, release
from tests.foundation_images import test_promotion as fixtures


class RepresentedProvider:
    def __init__(self, owner):
        self.owner = owner
        self.tag_sha = owner.request['source_revision']
        self.assets = []

    def request(self, path):
        if path.startswith('/git/matching-refs/tags/'):
            return [{'ref': 'refs/tags/' + self.owner.tag, 'object': {'type': 'commit', 'sha': self.tag_sha}}]
        if path.startswith('/releases?'):
            return [{'id': 42, 'tag_name': self.owner.tag, 'draft': False, 'prerelease': False, 'target_commitish': self.tag_sha}]
        if path == '/releases/42':
            return {'id': 42, 'tag_name': self.owner.tag, 'draft': False, 'prerelease': False, 'target_commitish': self.tag_sha}
        if path.startswith('/releases/42/assets?'):
            return list(self.assets)
        raise AssertionError('unexpected represented provider route: ' + path)

    def asset(self, name, body, *, digest=None):
        self.assets.append({'id': len(self.assets) + 1, 'name': name, 'size': len(body),
                            'digest': digest or 'sha256:' + hashlib.sha256(body).hexdigest()})


class ReleaseMappingTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/release-mapping-controls';parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name);self.shared = self.root / 'shared';self.shared.mkdir()
        fixture = fixtures.PromotionTests();fixture.setUp()
        self.request = fixture.request
        self.tag = mapping.release_tag(self.request['version'])
        self.names = mapping.asset_names(self.request['version'], run=81, attempt=2)
        self.guarded = {'request': self.request, 'publisher_run_id': 81, 'publisher_attempt': 2}
        value = {'kind': mapping.KIND, 'image_digest': self.request['image_digest'],
                 'candidate_evidence_sha256': self.request['candidate_evidence_sha256'],
                 'subject': {key: self.request[key] for key in evidence.SUBJECT_FIELDS}}
        self.subject = evidence.canonical(value);self.bundle = b'represented signed mapping bundle'
        target = self.root / release.WORK / 'release';target.mkdir(parents=True)
        (target / 'mapping.json').write_bytes(self.subject)
        (target / 'mapping.sigstore.json').write_bytes(self.bundle)
        (target / 'source-inputs.json').write_bytes(b'{}')
        self.api = RepresentedProvider(self);self.writes = [];self.acknowledge = True
        for context in [
            patch.object(release, 'admission', return_value=self.guarded),
            patch.object(release, 'live_claim', return_value={'claim_sha256': 'e' * 64}),
            patch.object(release.build, 'admit_source', return_value=True),
            patch.object(release.provider, 'reader', return_value=self.api),
            patch.object(release.provider, 'current_source', return_value=True),
            patch.object(release, 'github_write', side_effect=self.write),
            patch.object(release.release_assets, '_observe', side_effect=self.observe),
        ]:
            context.start();self.addCleanup(context.stop)

    def write(self, guarded, environment, root, arguments):
        self.writes.append(list(arguments))
        self.assertEqual(arguments[:3], ['release', 'upload', self.tag])
        path = Path(arguments[3])
        self.assertNotIn('--clobber', arguments)
        if self.acknowledge:self.api.asset(path.name, path.read_bytes())
        return None

    def observe(self, callback, **_kwargs):
        for _ in range(5):
            value = callback()
            if value is not None:return value
        raise ValueError("acknowledged provider write remains unconfirmed; no automatic retry")

    def invoke(self):
        return release.publish_mapping(self.root, self.shared, {'GH_TOKEN': 'represented-job-token'})

    def test_existing_identical_mapping_and_signature_are_not_overwritten(self):
        self.api.asset(self.names['mapping'], self.subject);self.api.asset(self.names['bundle'], self.bundle)
        result = self.invoke()
        self.assertEqual(result['status'], 'published')
        self.assertTrue(result['old_assets_replaced'] is False)
        self.assertEqual(self.writes, [])

    def test_missing_signature_uploads_once_then_requires_exact_fresh_readback(self):
        self.api.asset(self.names['mapping'], self.subject)
        result = self.invoke()
        self.assertEqual(result['status'], 'published')
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(Path(self.writes[0][3]).name, self.names['bundle'])
        self.assertEqual({row['name'] for row in self.api.assets}, set(self.names.values()))

    def test_conflicting_existing_tag_or_mapping_refuses_without_write(self):
        self.api.tag_sha = 'f' * 40
        with self.assertRaisesRegex(ValueError, 'mapping tag belongs'):
            self.invoke()
        self.assertEqual(self.writes, [])
        self.api.tag_sha = self.request['source_revision']
        self.api.asset(self.names['mapping'], self.subject, digest='sha256:' + 'f' * 64)
        with self.assertRaisesRegex(ValueError, 'different or unverified bytes'):
            self.invoke()
        self.assertEqual(self.writes, [])

    def test_repair_uses_fixed_existing_release_and_current_code_claim(self):
        image=dict(self.request)
        self.request={**image,'operation':'repair-mapping','signer_revision':'b'*40}
        self.guarded['request']=self.request
        known={'original_request':image,'mapping_sha256':hashlib.sha256(self.subject).hexdigest(),'release_id':42}
        with patch.object(release.mapping_recovery,'recorded',return_value=known),\
             patch.object(release.mapping_recovery,'verify_report') as verify:
            result=self.invoke()
        self.assertEqual(result['release_id'],42)
        self.assertEqual(len(self.writes),2)
        self.assertTrue(all(arguments[:2]==['release','upload'] for arguments in self.writes))
        self.assertGreaterEqual(verify.call_count,4)

    def test_missing_upload_acknowledgment_refuses_without_retry(self):
        self.api.asset(self.names['mapping'], self.subject);self.acknowledge = False
        with self.assertRaisesRegex(ValueError, 'write remains unconfirmed'):
            self.invoke()
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(Path(self.writes[0][3]).name, self.names['bundle'])


if __name__ == '__main__':
    unittest.main()
