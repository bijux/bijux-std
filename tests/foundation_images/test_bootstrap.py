"""Real OCI fixtures and represented transport keep namespace creation tag-free."""
from __future__ import annotations

import copy
import unittest

from tests.foundation_images import test_release as release_fixture
from foundation_image import bootstrap, contracts, promotion, release


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        release_fixture.ReleaseOrderingTests.setUp(self)
        raw = contracts.request_identity(self.request)['inputs']
        raw['operation'] = 'bootstrap'
        self.request = contracts.inputs(raw, self.request['repository'])
        self.guard['image_request_sha256'] = contracts.request_sha256(self.request)

    def history(self, request):
        self.assertEqual(request, self.request)
        return copy.deepcopy(self.guard)

    def admit(self, value):
        self.admissions.append(copy.deepcopy(value))
        return True

    def invoke(self, name, *, admit=None):
        return release.bootstrap_verified(self.request, self.candidate, self.layout,
            registry_client=self.registry, admit=self.admit if admit is None else admit,
            history=self.history, claim_sha256='e' * 64, publisher=self.publisher,
            output=self.root / name)

    def test_first_namespace_finishes_with_only_digest_and_no_publicity_claim(self):
        self.registry.state = 'unavailable'
        result = self.invoke('initialized')
        self.assertEqual(result['status'], 'awaiting-public-visibility')
        self.assertFalse(result['version_tag_written'])
        self.assertFalse(result['release_mapping_written'])
        self.assertFalse(result['public_visibility_verified'])
        self.assertEqual(self.registry.events, ['read:unavailable', 'content', 'read:absent'])
        self.assertEqual({p.name for p in (self.root / 'initialized').iterdir()}, {'bootstrap.json'})
        self.assertIn('/bijux-std/settings', result['settings_url'])
        bootstrap.verify_receipt(result, request=self.request, expected_publisher=self.publisher,
            claim_sha256='e' * 64, registry=self.registry.read(self.root / 'fresh'))

    def test_present_or_conflicting_version_is_never_bootstrapped(self):
        for state in ('present', 'conflict'):
            self.registry = release_fixture.RepresentedRegistry(self, initial=state)
            with self.subTest(state=state), self.assertRaises(ValueError):self.invoke(state)
            self.assertNotIn('content', self.registry.events)
            self.assertNotIn('version', self.registry.events)

    def test_unknown_copy_or_missing_final_census_retains_no_success_receipt(self):
        for mode in ('copy', 'census'):
            self.registry = release_fixture.RepresentedRegistry(self, initial='unavailable')
            self.registry.content_failure = mode == 'copy'
            self.registry.after_content = 'unavailable' if mode == 'census' else 'absent'
            with self.subTest(mode=mode), self.assertRaises((ValueError, TimeoutError)):self.invoke(mode)
            self.assertNotIn('version', self.registry.events)
            self.assertFalse((self.root / mode / 'bootstrap.json').exists())

    def test_missing_claim_or_foreign_history_refuses_before_copy(self):
        with self.assertRaises(ValueError):self.invoke('no-claim', admit=lambda _: False)
        self.assertNotIn('content', self.registry.events)
        self.guard['image_request_sha256'] = 'f' * 64
        with self.assertRaises(ValueError):self.invoke('foreign-history')
        self.assertNotIn('content', self.registry.events)

    def test_bootstrap_receipt_rejects_borrowed_claim_publisher_and_version_effect(self):
        value = self.invoke('receipt')
        registry = self.registry.read(self.root / 'fresh')
        for field, changed in [('claim_sha256', 'f' * 64), ('version_tag_written', True),
                               ('version_tag_written', 0), ('public_visibility_verified', True),
                               ('release_mapping_written', True), ('request_sha256', 'f' * 64)]:
            other = copy.deepcopy(value);other[field] = changed
            with self.subTest(field=field, changed=changed), self.assertRaises(ValueError):
                bootstrap.verify_receipt(other, request=self.request, expected_publisher=self.publisher,
                    claim_sha256='e' * 64, registry=registry)
        other = copy.deepcopy(value);other['publisher']['attempt'] += 1
        with self.assertRaises(ValueError):
            bootstrap.verify_receipt(other, request=self.request, expected_publisher=self.publisher,
                claim_sha256='e' * 64, registry=registry)

    def test_bootstrap_and_promotion_are_distinct_request_identities(self):
        original = contracts.request_identity(self.request)['inputs']
        original['operation'] = 'promote'
        promoted = contracts.inputs(original, self.request['repository'])
        self.assertNotEqual(contracts.request_sha256(promoted), contracts.request_sha256(self.request))
        with self.assertRaises(ValueError):promotion.normalized_request(self.request)

    def test_public_graph_requires_complete_exact_platform_population(self):
        value = release_fixture.ReleaseOrderingTests.public_digest(self)
        bootstrap.verify_public_digest(value, self.request)
        for mode in ('omitted', 'foreign', 'nonobject'):
            other = copy.deepcopy(value)
            if mode == 'omitted':other['graph']['platforms'].pop('linux/arm64')
            if mode == 'foreign':other['graph']['platforms']['linux/foreign'] = {}
            if mode == 'nonobject':other['graph']['platforms']['linux/arm64'] = None
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                bootstrap.verify_public_digest(other, self.request)
