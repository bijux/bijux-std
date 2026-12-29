"""Real OCI inputs and represented registry callbacks exercise release ordering."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import contracts, evidence, oci, promotion, release
from tests.foundation_images import test_oci as oci_fixture, test_promotion as promotion_fixture


class RepresentedRegistry:
    def __init__(self, owner, *, initial='absent'):
        self.owner = owner;self.state = initial;self.events = []
        self.after_content = 'absent';self.version_failure = False;self.content_failure = False

    def read(self, output):
        self.events.append('read:' + self.state)
        if self.state == 'unavailable':
            return {'schema_version': 1, 'target': self.owner.target, 'authenticated': True, 'complete': False,
                    'state': 'unavailable', 'digest': None, 'media_type': None, 'body': None}
        fact = {'schema_version': 1, 'target': self.owner.target, 'authenticated': True, 'complete': True,
                'state': self.state, 'digest': None, 'media_type': None, 'body': None}
        if self.state == 'present':
            fact.update(digest=self.owner.digest, media_type=oci_fixture.INDEX, body=self.owner.index_body)
        if self.state == 'conflict':
            fact.update(state='present', digest='sha256:' + 'f' * 64, media_type=oci_fixture.INDEX, body='{}')
        return fact

    def copy_content(self, directory, digest, *, authorize):
        self.assert_authorized(authorize, 'copy-content')
        self.events.append('content')
        if self.content_failure:
            raise TimeoutError('represented uncertain digest upload')
        self.state = self.after_content
        return True

    def copy_version(self, directory, digest, target, *, expected_before, authorize):
        self.owner.assertEqual(target, self.owner.target)
        self.owner.assertEqual(digest, self.owner.digest)
        self.owner.assertEqual(expected_before['state'], 'absent')
        self.assert_authorized(authorize, 'copy-version')
        self.events.append('version')
        if self.version_failure:
            raise TimeoutError('represented uncertain version copy')
        self.state = 'present'
        return True

    def assert_authorized(self, callback, operation):
        if callback({'operation': operation}) is not True:
            raise ValueError('represented admission refused')


class ReleaseOrderingTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/release-controls';parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        fixture = oci_fixture.LayoutTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.digest = fixture.layout(nested=False);self.layout = fixture.root
        graph = oci.inspect_layout(self.layout, **{**fixture.expect, 'expected_index': self.digest})
        self.graph = graph
        self.platforms = {name: row['manifest_digest'] for name, row in graph['platforms'].items()}
        self.index_body = (self.layout / 'index.json').read_text()
        prior = promotion_fixture.PromotionTests();prior.setUp()
        self.candidate = copy.deepcopy(prior.candidate)
        self.candidate.update(image_digest=self.digest, platform_manifests=self.platforms)
        raw = {name: '' for name in contracts.FIELDS}
        raw.update(operation='promote', accepted_commit=oci_fixture.REVISION, release_tag='v0.1.0',
                   candidate_run='17', candidate_attempt='1', image_digest=self.digest,
                   platform_manifests_json=json.dumps(self.platforms),
                   candidate_evidence_sha256=promotion.hash_value(self.candidate))
        self.request = contracts.inputs(raw, 'bijux/bijux-std')
        self.publisher = promotion.publisher(self.request, 81, 1)
        self.target = self.request['destination'] + ':' + self.request['release_tag']
        self.guard = {'status': 'already-dispatched', 'dispatch_allowed': False,
                      'release_key': {'repository_id': self.request['repository_id'],
                                      'destination': self.request['destination'], 'release_tag': self.request['release_tag']},
                      'image_request_sha256': contracts.request_sha256(self.request), 'acknowledged_run_ids': [81]}
        self.registry = RepresentedRegistry(self);self.admissions = []

    def history(self, request):
        self.assertEqual(request, self.request)
        return copy.deepcopy(self.guard)

    def admit(self, descriptor):
        self.admissions.append(copy.deepcopy(descriptor))
        return True

    def invoke(self, name, *, admit=None, history=None):
        return release.promote_verified(self.request, self.candidate, self.layout, registry_client=self.registry,
            admit=self.admit if admit is None else admit, history=self.history if history is None else history,
            claim_sha256='e' * 64, publisher=self.publisher, output=self.root / name,
            public_digest=self.public_digest)

    def public_digest(self):
        self.registry.events.append('public')
        return {'schema_version': 1, 'status': 'verified', 'authenticated': False, 'complete': True,
                'image_digest': self.digest, 'layout': str(self.layout), 'graph': copy.deepcopy(self.graph),
                'producer_approval': False, 'execution_performed': False}

    def test_exact_public_candidate_is_rechecked_before_version_assignment(self):
        receipt = self.invoke('accepted')
        self.assertEqual(receipt['status'], 'promoted')
        self.assertEqual(receipt['result']['image_digest'], self.digest)
        self.assertEqual(receipt['publisher'], self.publisher)
        self.assertEqual(receipt['claim_sha256'], 'e' * 64)
        events = self.registry.events
        self.assertNotIn('content', events)
        self.assertLess(events.index('read:absent'), events.index('public'))
        self.assertLess(events.index('public'), events.index('version'))
        self.assertIn('read:present', events[events.index('version') + 1:])
        self.assertEqual({p.name for p in (self.root / 'accepted').iterdir()}, {'promotion.json'})
        promotion.verify_receipt(receipt, request=self.request, expected_publisher=self.publisher,
                                 claim_sha256='e' * 64, registry=self.registry.read(self.root / 'fresh'))

    def test_first_namespace_unavailable_never_becomes_absence_without_fresh_read(self):
        self.registry.state = 'unavailable';self.registry.after_content = 'unavailable'
        with self.assertRaises(ValueError):self.invoke('unknown-namespace')
        self.assertEqual(self.registry.events[0], 'read:unavailable')
        self.assertNotIn('content', self.registry.events)
        self.assertNotIn('version', self.registry.events)
        self.assertFalse((self.root / 'unknown-namespace/promotion.json').exists())

    def test_private_or_unreadable_digest_never_assigns_a_version(self):
        for mode in ('private', 'authenticated', 'wrong-digest'):
            original = self.public_digest
            def observe():
                value = original()
                if mode == 'private':raise ValueError('public digest is unavailable')
                value['authenticated'] = mode == 'authenticated'
                if mode == 'wrong-digest':value['image_digest'] = 'sha256:' + 'f' * 64
                return value
            self.public_digest = observe
            with self.subTest(mode=mode), self.assertRaises(ValueError):self.invoke('not-public-' + mode)
            self.assertNotIn('version', self.registry.events)
            self.public_digest = original

    def test_conflicting_or_existing_tag_never_causes_a_new_copy(self):
        for state in ('conflict', 'present'):
            self.registry = RepresentedRegistry(self, initial=state)
            with self.subTest(state=state), self.assertRaises(ValueError):self.invoke('existing-' + state)
            self.assertNotIn('content', self.registry.events)
            self.assertNotIn('version', self.registry.events)
            self.assertFalse((self.root / ('existing-' + state) / 'promotion.json').exists())

    def test_lost_admission_and_uncertain_copies_never_create_success_receipt(self):
        self.registry = RepresentedRegistry(self)
        with self.assertRaises(ValueError):self.invoke('refused', admit=lambda _: False)
        self.assertNotIn('content', self.registry.events);self.assertNotIn('version', self.registry.events)
        for stage in ('version',):
            self.registry = RepresentedRegistry(self)
            setattr(self.registry, stage + '_failure', True)
            with self.subTest(stage=stage), self.assertRaises((TimeoutError, ValueError)):
                self.invoke('unknown-' + stage)
            self.assertFalse((self.root / ('unknown-' + stage) / 'promotion.json').exists())
            if stage == 'content':self.assertNotIn('version', self.registry.events)


if __name__ == '__main__':
    unittest.main()
