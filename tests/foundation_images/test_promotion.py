"""Controlled promotion transports never imply provider authentication or activation."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import contracts, evidence, promotion as MODULE


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.platforms = {'linux/arm64': 'sha256:' + 'c' * 64, 'linux/amd64': 'sha256:' + 'd' * 64}
        index = {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json', 'manifests': [
            {'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'digest': digest, 'size': 123,
             'platform': {'os': 'linux', 'architecture': name.split('/')[1]}} for name, digest in self.platforms.items()]}
        self.index_body = evidence.canonical(index).decode()
        self.digest = 'sha256:' + hashlib.sha256(self.index_body.encode()).hexdigest()
        raw = {name: '' for name in contracts.FIELDS}
        raw.update(operation='candidate', accepted_commit='a' * 40, release_tag='v0.1.0')
        base = contracts.inputs(raw, 'bijux/bijux-std')
        profile = contracts.profile('bijux/bijux-std')
        self.candidate = {'schema_version': 1, 'kind': evidence.KIND,
            'subject': {key: base[key] for key in evidence.SUBJECT_FIELDS},
            'producer': {'kind': 'github-actions', 'repository': base['repository'],
                         'repository_id': base['repository_id'], 'owner_id': base['owner_id'],
                         'source_revision': base['source_revision'], 'workflow': profile['workflow'],
                         'revision': base['source_revision'], 'run_id': 17, 'attempt': 1, 'app_id': 15368,
                         'event': 'workflow_dispatch', 'ref': 'refs/heads/main'},
            'image_digest': self.digest, 'platform_manifests': self.platforms,
            'artifacts': {name: {'path': name + '.retained', 'sha256': 'e' * 64, 'size': 10, 'media_type': media}
                          for name, media in evidence.ARTIFACTS.items()}}
        raw.update(operation='promote', candidate_run='17', candidate_attempt='1', image_digest=self.digest,
                   platform_manifests_json=json.dumps(self.platforms),
                   candidate_evidence_sha256=MODULE.hash_value(self.candidate))
        self.request = contracts.inputs(raw, base['repository'])
        self.target = self.request['destination'] + ':' + self.request['release_tag']
        self.registry = self.fact('absent')
        self.guard = {'status': 'unclaimed', 'dispatch_allowed': True,
                      'release_key': {'repository_id': base['repository_id'], 'destination': base['destination'], 'release_tag': base['release_tag']},
                      'image_request_sha256': contracts.request_sha256(self.request), 'acknowledged_run_ids': []}
        self.retained = [];self.copies = [];self.claimed = set();self.admissions = []

    def fact(self, state):
        present = state == 'present'
        return {'schema_version': 1, 'target': self.target, 'authenticated': True, 'complete': True,
                'state': state, 'digest': self.digest if present else None,
                'media_type': 'application/vnd.oci.image.index.v1+json' if present else None,
                'body': self.index_body if present else None}

    def history(self, request):
        self.assertEqual(request, self.request)
        return copy.deepcopy(self.guard)

    def plan(self):
        return MODULE.plan(self.request, self.candidate, registry=self.registry, history=self.history)

    def admit(self, proposal):
        self.admissions.append(proposal['plan_sha256'])
        return True

    def claim(self, proposal):
        key = (proposal['release_key']['destination'], proposal['release_key']['release_tag'])
        if key in self.claimed:
            return False
        self.claimed.add(key)
        return True

    def retain(self, record):
        self.retained.append(copy.deepcopy(record))
        return True

    def copy_digest(self, source, target, *, expected_before):
        self.assertEqual(source, 'oci-layout@' + self.digest)
        self.assertEqual(target, self.target)
        self.assertEqual(expected_before, self.registry)
        self.assertEqual(self.registry['state'], 'absent')
        self.assertTrue(self.retained and self.retained[0]['state'] == 'intent')
        self.copies.append((source, target))
        self.registry = self.fact('present')
        return True

    def execute(self, proposal, **overrides):
        callbacks = {'read_registry': lambda target: copy.deepcopy(self.registry), 'read_history': self.history,
                     'admit': self.admit, 'claim': self.claim, 'retain': self.retain, 'copy_digest': self.copy_digest}
        callbacks.update(overrides)
        return MODULE.execute(proposal, **callbacks)

    def test_exact_copy_is_claimed_retained_and_read_back_without_rebuild(self):
        proposal = self.plan();result = self.execute(proposal)
        self.assertEqual(result['status'], 'promoted')
        self.assertFalse(result['rebuilt'])
        self.assertEqual(len(self.copies), 1)
        self.assertEqual([r['state'] for r in self.retained], ['intent', 'acknowledged'])
        self.assertEqual(len(self.admissions), 2)
        self.assertEqual(result['registry_after']['digest'], self.digest)

    def test_both_profiles_have_deterministic_single_publisher_key(self):
        for repository in ('bijux/bijux-std', 'bijux/bijux-iac'):
            profile = contracts.profile(repository)
            request = copy.deepcopy(self.request);request.update(repository=repository, repository_id=profile['repository_id'],
                profile=profile['profile'], destination=profile['destination'])
            candidate = copy.deepcopy(self.candidate)
            candidate['subject'] = {k: request[k] for k in evidence.SUBJECT_FIELDS}
            for key in ('repository', 'repository_id'):
                candidate['producer'][key] = request[key]
            request['candidate_evidence_sha256'] = MODULE.hash_value(candidate)
            guard = copy.deepcopy(self.guard);guard['release_key'].update(repository_id=profile['repository_id'], destination=profile['destination'])
            guard['image_request_sha256'] = contracts.request_sha256(request)
            registry = copy.deepcopy(self.registry);registry['target'] = profile['destination'] + ':v0.1.0'
            first = MODULE.plan(request, candidate, registry=registry, history=lambda _: guard)
            self.assertEqual(first, MODULE.plan(request, candidate, registry=registry, history=lambda _: guard))
            self.assertEqual(first['release_key'], guard['release_key'])

    def test_existing_exact_image_requires_independent_successful_promotion_ack(self):
        self.registry = self.fact('present');self.guard.update(status='already-dispatched', dispatch_allowed=False, acknowledged_run_ids=[33])
        proposal = self.plan()
        for verifier in (None, lambda *_: False, lambda *_: 1):
            with self.subTest(verifier=verifier), self.assertRaises(ValueError):
                self.execute(proposal, verify_ack=verifier)
        self.assertEqual(self.execute(proposal, verify_ack=lambda *_: True)['status'], 'noop')
        self.assertEqual(self.copies, [])
        self.assertEqual(self.retained, [])
        self.assertEqual(self.claimed, set())

    def test_dispatch_ack_never_grants_publisher_admission(self):
        self.guard.update(status='already-dispatched', dispatch_allowed=False, acknowledged_run_ids=[33])
        proposal = self.plan()
        with self.assertRaisesRegex(ValueError, 'admission'):
            self.execute(proposal, admit=lambda _: False)
        self.assertEqual(self.copies, [])
        self.assertEqual(self.execute(proposal)['status'], 'promoted')

    def test_unavailable_unauthenticated_or_ambiguous_absence_refuses(self):
        for changes in ({'state': 'unavailable'}, {'authenticated': False}, {'complete': False},
                        {'state': '404'}, {'target': 'ghcr.io/bijux/bijux-cli:v0.1.0'}, {'digest': self.digest}):
            original = self.registry;self.registry = {**original, **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):self.plan()
            self.registry = original
        self.assertEqual(self.copies, [])

    def test_same_version_other_bytes_and_oras_archive_media_refuse(self):
        self.registry = self.fact('present')
        for changes in ({'digest': 'sha256:' + 'f' * 64}, {'media_type': 'application/vnd.oci.artifact.manifest.v1+json'},
                        {'media_type': 'application/vnd.oci.image.manifest.v1+json'}, {'body': '{}'}):
            original = self.registry;self.registry = {**original, **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):self.plan()
            self.registry = original

    def test_source_digest_attempt_evidence_and_version_candidate_conflicts_refuse(self):
        for key, value in (('source_revision', 'b' * 40), ('image_digest', 'sha256:' + 'f' * 64),
                           ('candidate_attempt', 2), ('candidate_evidence_sha256', 'f' * 64), ('release_tag', 'v0.2.0')):
            request = {**self.request, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                MODULE.plan(request, self.candidate, registry=self.registry, history=self.history)

    def test_stale_foreign_or_serialized_history_cannot_authorize(self):
        for changes in ({'image_request_sha256': 'f' * 64}, {'dispatch_allowed': 1}, {'acknowledged_run_ids': [True]},
                        {'status': 'unknown'}, {'release_key': {**self.guard['release_key'], 'release_tag': 'v9.0.0'}}):
            guard = {**self.guard, **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                MODULE.plan(self.request, self.candidate, registry=self.registry, history=lambda _: guard)
        with self.assertRaisesRegex(ValueError, 'live request-bound'):
            MODULE.plan(self.request, self.candidate, registry=self.registry, history=self.guard)
        def archive_history(_):raise ValueError('prior ORAS same-version acknowledgment or unknown attempt')
        with self.assertRaisesRegex(ValueError, 'prior ORAS'):
            MODULE.plan(self.request, self.candidate, registry=self.registry, history=archive_history)

    def test_changed_registry_after_claim_refuses_without_copy(self):
        proposal = self.plan()
        def admitted(_):
            self.registry = self.fact('present')
            return True
        with self.assertRaisesRegex(ValueError, 'after exclusive claim'):
            self.execute(proposal, admit=admitted)
        self.assertEqual(self.copies, [])
        self.assertEqual(self.retained[-1]['state'], 'unknown')

    def test_partial_push_or_lost_ack_is_retained_unknown_and_cannot_retry(self):
        proposal = self.plan()
        def partial(*args, **kwargs):
            self.copies.append(args)
            raise TimeoutError('copy outcome unknown after partial blob push')
        with self.assertRaises(TimeoutError):self.execute(proposal, copy_digest=partial)
        self.assertEqual(self.retained[-1]['state'], 'unknown')
        with self.assertRaisesRegex(ValueError, 'durable package/version intent'):
            self.execute(proposal, copy_digest=partial)
        self.assertEqual(len(self.copies), 1)
        self.assertFalse(self.retained[-1]['retry_allowed'])

    def test_copy_success_without_full_exact_readback_is_unknown(self):
        proposal = self.plan()
        with self.assertRaises(ValueError):self.execute(proposal, copy_digest=lambda *_, **__: True)
        self.assertEqual(self.retained[-1]['phase'], 'registry-readback')
        self.assertEqual(self.retained[-1]['state'], 'unknown')

    def test_admission_claim_and_intent_require_exact_true(self):
        for callback in ('admit', 'claim', 'retain'):
            for value in (False, None, 1):
                self.claimed.clear();self.retained.clear()
                with self.subTest(callback=callback, value=value), self.assertRaises(ValueError):
                    self.execute(self.plan(), **{callback: lambda *_, **__: value})
                self.assertEqual(self.copies, [])

    def test_admission_is_rechecked_immediately_before_copy(self):
        calls = []
        def admission(_):calls.append(None);return len(calls) == 1
        with self.assertRaisesRegex(ValueError, 'changed before the copy'):
            self.execute(self.plan(), admit=admission)
        self.assertEqual(self.copies, [])
        self.assertEqual(self.retained[-1]['state'], 'unknown')

    def test_partial_graph_and_failed_ack_retention_do_not_become_accepted_release(self):
        proposal = self.plan()
        def incomplete(*args, **kwargs):
            self.copy_digest(*args, **kwargs)
            self.registry['complete'] = False
            return True
        with self.assertRaises(ValueError):self.execute(proposal, copy_digest=incomplete)
        self.assertEqual(self.retained[-1]['state'], 'unknown')
        self.registry = self.fact('absent');self.claimed.clear();self.retained.clear()
        def retain(record):
            self.retained.append(copy.deepcopy(record))
            return record['state'] != 'acknowledged'
        with self.assertRaisesRegex(ValueError, 'retention is unconfirmed'):
            self.execute(self.plan(), retain=retain)
        self.assertEqual(self.retained[-1]['state'], 'unknown')
        with self.assertRaisesRegex(ValueError, 'successful promotion acknowledgment'):
            self.execute(self.plan())

    def test_history_change_after_claim_and_claim_timeout_are_retained_unknown(self):
        proposal = self.plan();calls = []
        def changed(request):
            calls.append(None)
            result = self.history(request)
            if len(calls) > 1:result['image_request_sha256'] = 'f' * 64
            return result
        with self.assertRaises(ValueError):self.execute(proposal, read_history=changed)
        self.assertEqual(self.copies, [])
        self.assertEqual(self.retained[-1]['phase'], 'final-before-image')
        self.claimed.clear();self.retained.clear()
        def uncertain(_):raise TimeoutError('exclusive claim outcome unknown')
        with self.assertRaises(TimeoutError):self.execute(self.plan(), claim=uncertain)
        self.assertEqual(self.retained[-1]['state'], 'unknown')
        self.assertEqual(self.retained[-1]['phase'], 'exclusive-claim')

    def test_plan_tampering_and_registry_race_during_noop_ack_refuse(self):
        proposal = self.plan();proposal['source_ref'] = 'oci-layout@sha256:' + 'f' * 64
        with self.assertRaisesRegex(ValueError, 'changed after review'):self.execute(proposal)
        self.registry = self.fact('present');proposal = self.plan()
        def ack(*_):self.registry = self.fact('absent');return True
        with self.assertRaisesRegex(ValueError, 'changed during acknowledgment'):
            self.execute(proposal, verify_ack=ack)


class PromotionReceiptTests(unittest.TestCase):
    def setUp(self):
        self.fixture=PromotionTests();self.fixture.setUp()
        self.request=self.fixture.request;self.registry=self.fixture.fact('present')
        self.publisher=MODULE.publisher(self.request,81,2)
        self.value={'schema_version':1,'kind':'foundation-image-promotion','status':'promoted',
            'request':self.request,'request_sha256':contracts.request_sha256(self.request),
            'candidate_sha256':self.request['candidate_evidence_sha256'],'claim_sha256':'f'*64,
            'publisher':self.publisher,'registry_after':self.registry,
            'result':{'status':'promoted','rebuilt':False,'image_digest':self.request['image_digest'],'target':self.fixture.target}}

    def verify(self,value):
        return MODULE.verify_receipt(value,request=self.request,expected_publisher=self.publisher,
            claim_sha256='f'*64,registry=self.registry)

    def test_confirmed_receipt_binds_independent_claim_native_publisher_and_fresh_registry(self):
        self.assertEqual(self.verify(self.value),self.value)

    def test_unknown_partial_wrong_claim_publisher_or_fresh_registry_refuses(self):
        mutations=[lambda v:v.update(status='unknown'),lambda v:v.update(claim_sha256='e'*64),
            lambda v:v['publisher'].update(attempt=3),lambda v:v['registry_after'].update(complete=False),
            lambda v:v['result'].update(rebuilt=0),lambda v:v['result'].update(image_digest='sha256:'+'f'*64)]
        for change in mutations:
            value=copy.deepcopy(self.value);change(value)
            with self.assertRaises(ValueError):self.verify(value)
