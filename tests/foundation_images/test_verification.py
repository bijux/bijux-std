"""Actual maintained verification with represented CLI output, never live signatures."""
import copy
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
from foundation_image import contracts, evidence, verification
from tests.foundation_images import test_evidence as evidence_fixtures
from tests.ci_provenance import test_attestation as attestation_fixtures
ATTESTATION = importlib.import_module('bijux_ci.provenance.attestation')


class CandidateVerificationTests(unittest.TestCase):
    def setUp(self):
        fixture = evidence_fixtures.CandidateEvidenceTests();fixture.setUp()
        self.request = fixture.request;self.value = fixture.value
        raw = evidence.canonical(self.value)
        self.files = {name: fixture.files[key] for key, name in verification.ARTIFACT_FILES.items()}
        self.files['candidate.json'] = raw
        storage = ROOT / 'artifacts/tests/image-origin';storage.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=storage);self.addCleanup(temporary.cleanup)
        self.storage = Path(temporary.name)
        self.source_inputs = {'images/standards/Dockerfile': 'f' * 64}
        self.paths = {name: self.storage / name for name in verification.ORIGIN_FILES}
        self.paths['candidate.json'].write_bytes(raw)
        self.paths['candidate.sigstore.json'].write_bytes(b'represented signature bundle')
        self.paths['source-inputs.json'].write_bytes(evidence.canonical(
            {'schema_version': 1, 'source_revision': 'a' * 40, 'files': self.source_inputs}))
        self.trust = self.storage / 'trust.json';self.trust.write_bytes(b'represented accepted roots')
        repository = dict(id=1212849789, full_name='bijux/bijux-std', owner=dict(id=222414480),
                          default_branch='main', archived=False, disabled=False)
        run = dict(id=71, run_attempt=2, workflow_id=91, check_suite_id=81,
                   repository=dict(id=1212849789), head_sha='a' * 40, head_branch='main',
                   event='workflow_dispatch', path='.github/workflows/release-foundation-image.yml',
                   status='completed', conclusion='success', referenced_workflows=[],
                   run_started_at='2026-12-28T16:00:00Z')
        jobs = [];checks = []
        for index, name in enumerate(verification.JOBS):
            conclusion = 'success' if name in verification.CANDIDATE_JOBS else 'skipped'
            url = 'https://api.github.com/repos/bijux/bijux-std/check-runs/' + str(100 + index)
            jobs.append(dict(id=10 + index, name=name, run_id=71, run_attempt=2, head_sha='a' * 40,
                check_run_url=url, status='completed', conclusion=conclusion,
                created_at='2026-12-28T16:00:00Z', started_at='2026-12-28T16:00:01Z' if conclusion == 'success' else None,
                completed_at='2026-12-28T16:00:02Z' if conclusion == 'success' else None))
            checks.append(dict(id=100 + index, name=name, url=url, head_sha='a' * 40,
                app=dict(id=15368, slug='github-actions'), check_suite=dict(id=81),
                status='completed', conclusion=conclusion))
        self.native = dict(repository=repository, run=run, attempt=copy.deepcopy(run),
                           jobs=dict(total_count=7, jobs=jobs), checks=dict(total_count=7, check_runs=checks))
        checkout = {'uses': 'actions/checkout@' + 'b' * 40,
                    'with': {'ref': '${{ github.sha }}', 'persist-credentials': False}}
        root = json.dumps({'jobs': {str(index): {'name': name, 'steps': [checkout, {'run': 'true'}]}
                                   for index, name in enumerate(verification.JOBS)}}).encode()
        action = json.dumps({'runs': {'using': 'composite', 'steps': [{'run': 'true'}]}}).encode()
        self.sources = {('bijux/bijux-std', 'a' * 40, run['path']): root,
                        ('actions/checkout', 'b' * 40, 'action.yml'): action}
        digest = hashlib.sha256(root).hexdigest()
        self.policy = dict(repository='bijux/bijux-std', repository_id=1212849789, owner_id=222414480,
            workflow_id=91, root_path=run['path'], root_sha256=digest, signer_mode='inline-root',
            signer_repository='bijux/bijux-std', signer_repository_id=1212849789, signer_owner_id=222414480,
            signer_path=run['path'], signer_revision='a' * 40, signer_sha256=digest,
            signer_job_name='image / candidate origin', context_source_revision='a' * 40,
            source_ref='refs/heads/main', role='existing-main', accepted_policy_revision='c' * 40,
            trusted_root_sha256=hashlib.sha256(self.trust.read_bytes()).hexdigest(),
            tested_source=dict(repository='bijux/bijux-std', repository_id=1212849789,
                               owner_id=222414480, revision='a' * 40),
            closure={'nodes': [dict(kind='root', repository='bijux/bijux-std', revision='a' * 40,
                path=run['path'], sha256=digest), dict(kind='action', repository='actions/checkout',
                revision='b' * 40, path='action.yml', sha256=hashlib.sha256(action).hexdigest())],
                'edges': [['$root', 'actions/checkout@' + 'b' * 40 + ':action.yml']]})
        data, _, _ = attestation_fixtures.VerifiedCertificatePolicyTests().fixture()
        self.output = data['verification'];cert = self.output[0]['verificationResult']['signature']['certificate']
        uri = 'https://github.com/bijux/bijux-std/' + run['path'] + '@refs/heads/main'
        cert.update(sourceRepositoryDigest='a' * 40, buildConfigDigest='a' * 40,
            sourceRepositoryURI='https://github.com/bijux/bijux-std', sourceRepositoryIdentifier='1212849789',
            sourceRepositoryOwnerIdentifier='222414480', sourceRepositoryOwnerURI='https://github.com/bijux',
            sourceRepositoryRef='refs/heads/main', buildTrigger='workflow_dispatch',
            buildSignerURI=uri, subjectAlternativeName=uri, buildSignerDigest='a' * 40,
            buildConfigURI=uri, runInvocationURI='https://github.com/bijux/bijux-std/actions/runs/71/attempts/2')
        self.output[0]['verificationResult']['statement']['subject'][0]['digest']['sha256'] = hashlib.sha256(raw).hexdigest()
        self.verifier_status = 0

    def invoke(self, **changes):
        arguments = dict(policy=self.policy, native=self.native, evidence_files=self.files, origin_paths=self.paths,
            expected_source_inputs=self.source_inputs, verify_origin=ATTESTATION.verify,
            source_bytes=lambda repository, revision, path: self.sources[(repository, revision, path)],
            metadata=lambda name: dict(full_name=name, id=1212849789, owner=dict(id=222414480)),
            trusted_root=self.trust, reobserve=lambda: copy.deepcopy(self.native), parser=json.loads)
        request = changes.pop('request', self.request);arguments.update(changes)
        with patch.object(ATTESTATION.subprocess, 'check_output', return_value='gh version 2.107.0 (2026-12-01)\n'), \
                patch.object(ATTESTATION.subprocess, 'run', return_value=SimpleNamespace(
                    returncode=self.verifier_status, stdout=json.dumps(self.output).encode())) as process:
            result = verification.candidate(request, **arguments)
        return result, process

    def test_complete_candidate_calls_actual_maintained_verifier_and_checks_full_closure(self):
        result, process = self.invoke()
        self.assertEqual(result['status'], 'verified-candidate')
        self.assertEqual(len(result['native_jobs']), 7)
        self.assertFalse(result['publication_authorization'])
        self.assertIn('not a signed subject', result['source_inputs_scope'])
        self.assertEqual(result['origin']['closure']['status'], 'verified')
        process.assert_called_once()
        for flag in ('--bundle', '--signer-digest', '--source-digest', '--custom-trusted-root', '--deny-self-hosted-runners'):
            self.assertIn(flag, process.call_args.args[0])

    def test_exact_promotion_request_uses_its_bound_candidate_run_attempt_and_semantic_subject(self):
        raw = {name: '' for name in contracts.FIELDS}
        raw.update(operation='promote', accepted_commit='a' * 40, release_tag='v0.1.0', candidate_run='71',
            candidate_attempt='2', image_digest=self.value['image_digest'],
            platform_manifests_json=json.dumps(self.value['platform_manifests']),
            candidate_evidence_sha256=hashlib.sha256(self.files['candidate.json']).hexdigest())
        for operation in ('bootstrap', 'promote'):
            request = contracts.inputs({**raw, 'operation': operation}, 'bijux/bijux-std')
            self.assertEqual(self.invoke(request=request)[0]['status'], 'verified-candidate')
        for field, value in [('candidate_attempt', '3'), ('image_digest', 'sha256:' + 'f' * 64),
                             ('candidate_evidence_sha256', 'f' * 64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.invoke(request=contracts.inputs({**raw, field: value}, 'bijux/bijux-std'))

    def test_saved_verdict_or_wrong_callback_cannot_replace_live_maintained_verification(self):
        with self.assertRaisesRegex(ValueError, 'fresh maintained'):
            self.invoke(verify_origin=lambda *args, **kwargs: {'status': 'verified'})
        with self.assertRaises(ValueError): self.invoke(verify_origin=None)
        self.verifier_status = 1
        with self.assertRaisesRegex(ValueError, 'Maintained execution-origin'): self.invoke()

    def test_wrong_policy_namespace_context_role_or_inline_mode_refuses(self):
        for key, value in [('repository_id', 1223469411), ('signer_revision', 'f' * 40),
                           ('signer_mode', 'reusable-workflow'), ('role', 'accepted-pull-request'),
                           ('signer_path', '.github/workflows/other.yml'), ('tested_source', {})]:
            policy = copy.deepcopy(self.policy);policy[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.invoke(policy=policy)

    def test_missing_failed_duplicate_or_inapplicable_success_jobs_refuse(self):
        for corruption in ('missing', 'duplicate', 'failed', 'skipped-success', 'old-attempt', 'wrong-name'):
            native = copy.deepcopy(self.native)
            if corruption == 'missing': native['jobs']['jobs'].pop()
            elif corruption == 'duplicate': native['jobs']['jobs'][0]['id'] = native['jobs']['jobs'][1]['id']
            elif corruption == 'failed': native['jobs']['jobs'][0]['conclusion'] = 'failure'
            elif corruption == 'skipped-success': native['jobs']['jobs'][-1]['conclusion'] = 'success'
            elif corruption == 'old-attempt': native['jobs']['jobs'][0]['run_attempt'] = 1
            else: native['jobs']['jobs'][0]['name'] = 'unexpected'
            with self.subTest(corruption=corruption), self.assertRaises(ValueError): self.invoke(native=native)

    def test_independent_app_suite_check_url_and_boolean_attempt_cannot_be_borrowed(self):
        for corruption in ('app', 'suite', 'url', 'count', 'boolean'):
            native = copy.deepcopy(self.native)
            if corruption == 'app': native['checks']['check_runs'][0]['app']['id'] = 1
            elif corruption == 'suite': native['checks']['check_runs'][0]['check_suite']['id'] = 1
            elif corruption == 'url': native['checks']['check_runs'][0]['url'] += '0'
            elif corruption == 'count': native['checks']['total_count'] += 1
            else: native['jobs']['jobs'][0]['run_attempt'] = True
            with self.subTest(corruption=corruption), self.assertRaises(ValueError): self.invoke(native=native)

    def test_old_projected_success_lifecycle_cannot_qualify_current_attempt(self):
        native = copy.deepcopy(self.native)
        native['jobs']['jobs'][0]['started_at'] = '2026-12-27T16:00:01Z'
        with self.assertRaisesRegex(ValueError, 'earlier attempt'): self.invoke(native=native)

    def test_missing_extra_or_changed_subject_artifact_cannot_borrow_an_origin(self):
        for corruption in ('missing', 'extra', 'different', 'noncanonical'):
            files = dict(self.files)
            if corruption == 'missing': files.pop('context.tar')
            elif corruption == 'extra': files['unrelated'] = b'additional'
            elif corruption == 'different': files['candidate.json'] = evidence.canonical({**self.value, 'kind': 'unrelated'})
            else: files['candidate.json'] = json.dumps(self.value, indent=4).encode()
            with self.subTest(corruption=corruption), self.assertRaises(ValueError): self.invoke(evidence_files=files)

    def test_unsigned_supporting_map_requires_independent_exact_source_census(self):
        for value in ({}, {**self.source_inputs, 'unlisted': 'a' * 64},
                      {'images/standards/Dockerfile': 'a' * 64}):
            with self.subTest(value=value), self.assertRaises(ValueError): self.invoke(expected_source_inputs=value)

    def test_candidate_reported_producer_does_not_replace_actual_verified_native_identity(self):
        self.value['producer']['run_id'] = 72
        raw = evidence.canonical(self.value);self.files['candidate.json'] = raw;self.paths['candidate.json'].write_bytes(raw)
        self.output[0]['verificationResult']['statement']['subject'][0]['digest']['sha256'] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, 'independently verified'): self.invoke()

    def test_final_fresh_frame_catches_changed_attempt_or_unavailable_current_source(self):
        calls = 0
        def changed():
            nonlocal calls
            calls += 1;current = copy.deepcopy(self.native)
            if calls == 2: current['run']['run_attempt'] += 1
            return current
        with self.assertRaisesRegex(ValueError, 'highest attempt'): self.invoke(reobserve=changed)
        self.assertEqual(calls, 2)
        def unavailable(): raise ValueError('actual current source observation unavailable')
        with self.assertRaisesRegex(ValueError, 'current source observation'): self.invoke(reobserve=unavailable)

    def test_source_or_artifact_change_after_verification_refuses(self):
        key = ('bijux/bijux-std', 'a' * 40, self.policy['root_path']);self.sources[key] += b' '
        with self.assertRaisesRegex(ValueError, 'Executed root or signer'): self.invoke()
        self.sources[key] = self.sources[key][:-1]
        def changed(*args, **kwargs):
            result = ATTESTATION.verify(*args, **kwargs)
            self.paths['source-inputs.json'].write_bytes(b'changed')
            return result
        with self.assertRaisesRegex(ValueError, 'changed after verification'): self.invoke(verify_origin=changed)

    def test_hardlinked_or_aliased_origin_files_refuse(self):
        alias = self.storage / 'linked';alias.hardlink_to(self.paths['candidate.json'])
        with self.assertRaisesRegex(ValueError, 'single-link'): self.invoke()
        alias.unlink();alias.symlink_to(self.paths['candidate.json'])
        paths = dict(self.paths);paths['candidate.json'] = alias
        with self.assertRaisesRegex(ValueError, 'aliases'): self.invoke(origin_paths=paths)


if __name__ == '__main__':
    unittest.main()
