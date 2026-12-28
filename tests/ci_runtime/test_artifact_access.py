"""Represented token reads; actual cross-repository access requires hosted evidence."""
from __future__ import annotations

import hashlib
from http.client import IncompleteRead
import io
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
from bijux_ci.runtime import artifact_access as probe


class Response(io.BytesIO):
    status = 200


class ArtifactAccessTests(unittest.TestCase):
    def setUp(self):
        self.body = b'controlled-artifact-zip'
        self.digest = hashlib.sha256(self.body).hexdigest()
        self.size_patch = mock.patch.object(probe, 'SIZE', len(self.body));self.size_patch.start();self.addCleanup(self.size_patch.stop)
        self.digest_patch = mock.patch.object(probe, 'SHA256', self.digest);self.digest_patch.start();self.addCleanup(self.digest_patch.stop)
        self.metadata = {'id': probe.ARTIFACT_ID, 'name': probe.NAME, 'size_in_bytes': len(self.body),
                         'expired': False, 'digest': 'sha256:' + self.digest,
                         'workflow_run': {'id': probe.RUN_ID, 'repository_id': probe.REPOSITORY_ID,
                                          'head_repository_id': probe.REPOSITORY_ID, 'head_sha': probe.HEAD}}

    def opener(self, request, *, timeout):
        self.assertEqual(timeout, 10)
        self.assertEqual(request.get_header('Authorization'), 'Bearer secret-fixture-token')
        return Response(self.body if request.full_url.endswith('/zip') else json.dumps(self.metadata).encode())

    def test_exact_job_token_metadata_and_zip_must_both_match(self):
        result = probe.observe('secret-fixture-token', opener=self.opener)
        self.assertEqual(result['status'], 'verified')
        self.assertTrue(result['metadata_identity_verified'])
        self.assertEqual(result['observed_bytes'], len(self.body))
        self.assertEqual(result['observed_sha256'], self.digest)
        self.assertNotIn('secret-fixture-token', json.dumps(result))

    def test_hidden_or_denied_download_is_not_reported_as_artifact_absence(self):
        def denied(request, *, timeout):
            if request.full_url.endswith('/zip'):
                raise HTTPError(request.full_url, 404, 'hidden', {}, None)
            return self.opener(request, timeout=timeout)
        result = probe.observe('secret-fixture-token', opener=denied)
        self.assertEqual(result['status'], 'not-verified')
        self.assertTrue(result['metadata_identity_verified'])
        self.assertEqual(result['download_http_status'], 404)
        self.assertEqual(result['reason'], 'http-access-not-established')

    def test_expired_or_wrong_metadata_stops_before_downloading(self):
        for field, value in [('expired', True), ('id', True), ('digest', 'sha256:' + 'f' * 64)]:
            original = self.metadata[field];self.metadata[field] = value
            with self.subTest(field=field):
                result = probe.observe('secret-fixture-token', opener=self.opener)
                self.assertEqual(result['status'], 'not-verified')
                self.assertEqual(result['reason'], 'metadata-identity-unavailable')
                self.assertIsNone(result['download_http_status'])
            self.metadata[field] = original

    def test_bad_bytes_missing_token_and_network_failure_remain_unverified(self):
        def changed(request, *, timeout):
            return Response(b'bad') if request.full_url.endswith('/zip') else self.opener(request, timeout=timeout)
        self.assertEqual(probe.observe('secret-fixture-token', opener=changed)['reason'], 'download-size-or-digest-mismatch')
        self.assertEqual(probe.observe(None, opener=self.opener)['reason'], 'job-token-unavailable')
        def unavailable(request, *, timeout):
            raise URLError('private detail must not be retained')
        result = probe.observe('secret-fixture-token', opener=unavailable)
        self.assertEqual(result['reason'], 'read-or-identity-not-established')
        self.assertNotIn('private detail', json.dumps(result))

    def test_truncated_http_response_is_non_gating_and_sanitized(self):
        def truncated(request, *, timeout):
            raise IncompleteRead(b'private detail')
        result = probe.observe('secret-fixture-token', opener=truncated)
        self.assertEqual(result['status'], 'not-verified')
        self.assertEqual(result['reason'], 'read-or-identity-not-established')
        self.assertNotIn('private detail', json.dumps(result))

    def test_slow_worker_is_stopped_by_whole_probe_deadline(self):
        def slow_worker(argv, **kwargs):
            return subprocess.run([sys.executable, '-c', 'import time; time.sleep(3)'], **kwargs)
        started = time.monotonic()
        result = probe.bounded_observe('secret-fixture-token', deadline=0.1, runner=slow_worker)
        self.assertEqual(result['status'], 'not-verified')
        self.assertEqual(result['reason'], 'probe-deadline-exceeded')
        self.assertLess(time.monotonic() - started, 2)
        self.assertNotIn('secret-fixture-token', json.dumps(result))

    def test_bounded_worker_result_preserves_only_verified_matching_observation(self):
        value = probe.blank()
        value.update(status='verified', metadata_http_status=200, download_http_status=200,
                     metadata_identity_verified=True, observed_bytes=len(self.body), observed_sha256=self.digest)
        def worker(argv, **kwargs):
            self.assertEqual(kwargs['env']['GH_TOKEN'], 'secret-fixture-token')
            self.assertNotIn('ACTIONS_RUNTIME_TOKEN', kwargs['env'])
            return subprocess.CompletedProcess(argv, 0, json.dumps(value).encode())
        self.assertEqual(probe.bounded_observe('secret-fixture-token', runner=worker)['status'], 'verified')
        value['metadata_http_status'] = 403
        result = probe.bounded_observe('secret-fixture-token', runner=worker)
        self.assertEqual(result['status'], 'not-verified')
        self.assertEqual(result['reason'], 'probe-worker-not-established')

    def test_redirect_strips_token_and_refuses_untrusted_storage(self):
        initial = probe.request(probe.API + '/zip', 'secret-fixture-token')
        redirect = probe.SafeRedirect()
        follow = redirect.redirect_request(initial, None, 302, 'Found', {}, 'https://account.blob.core.windows.net/a?signed=redacted')
        self.assertIsNone(follow.get_header('Authorization'))
        for destination in ('http://account.blob.core.windows.net/a', 'https://evil.example/a',
                            'https://api.github.com.evil.example/a', 'https://user@github.com/a'):
            with self.subTest(destination=destination), self.assertRaises(ValueError):
                redirect.redirect_request(initial, None, 302, 'Found', {}, destination)


if __name__ == '__main__':
    unittest.main()
