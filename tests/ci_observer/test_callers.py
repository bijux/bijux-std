from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .test_observation import ENVIRONMENT, RUN


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / 'fixtures/make-callers'


@contextmanager
def api_fixture(listing, detail=None, *, status=200):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            request = urllib.parse.urlparse(self.path)
            if (request.path == '/repos/bijux/example/actions/workflows/ci.yml/runs'
                    and urllib.parse.parse_qs(request.query) == {
                        'event': ['push'], 'head_sha': ['a' * 40], 'per_page': ['20']}):
                payload = listing
            elif request.path == '/repos/bijux/example/actions/runs/120' and not request.query:
                payload = detail if detail is not None else RUN
            else:
                self.send_error(400)
                return
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
    worker.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


class CallerBoundaryTests(unittest.TestCase):
    def invoke(self, api_url, *, caller=None, started=True, environment=None):
        process_root = ROOT / 'artifacts/ci-observer/process'
        process_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=process_root) as directory:
            work = Path(directory)
            script = work / '.github/scripts/wait_for_ci.py'
            script.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / 'shared/bijux-gh/scripts/wait_for_ci.py', script)
            env = {key: value for key, value in os.environ.items() if key in {'PATH', 'SYSTEMROOT'}}
            env.update(ENVIRONMENT | {'GITHUB_API_URL': api_url, 'PYTHONDONTWRITEBYTECODE': '1'})
            if started:
                env['CI_WAIT_STARTED_AT'] = '2026-08-10T12:00:00Z'
            env.update(environment or {})
            if caller:
                command = ['make', '--no-print-directory', '-f', str(FIXTURES / f'{caller}.mk'),
                           'gh-release-wait-for-ci']
            else:
                command = [sys.executable, str(script)]
            return subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=10)

    def test_public_entrypoint_accepts_only_complete_current_branch_success(self):
        with api_fixture({'total_count': 1, 'workflow_runs': [RUN]}) as (url, requests):
            result = self.invoke(url)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CI gate passed', result.stdout)
        self.assertEqual(len(requests), 2)

    def test_public_entrypoint_preserves_pending_exit_and_refuses_transport_failure(self):
        pending = RUN | {'status': 'in_progress', 'conclusion': None}
        with api_fixture({'total_count': 1, 'workflow_runs': [pending]}) as (url, requests):
            result = self.invoke(url)
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertEqual(len(requests), 1)
        with api_fixture({}, status=503) as (url, requests):
            result = self.invoke(url)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(len(requests), 1)

    def test_actual_make_recipes_require_start_time_before_observation(self):
        for caller in ['bijux-atlas', 'bijux-core', 'bijux-gnss']:
            with self.subTest(caller=caller):
                with api_fixture({'total_count': 1, 'workflow_runs': [RUN]}) as (url, requests):
                    result = self.invoke(url, caller=caller, started=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn('CI_WAIT_STARTED_AT', result.stderr)
                self.assertEqual(requests, [])

    def test_actual_make_recipes_accept_success_and_translate_pending_and_rejection(self):
        cases = [(RUN, 0, None), (RUN | {'run_attempt': 2, 'conclusion': 'failure'}, 2, 'Error 1'),
                 (RUN | {'run_attempt': 2, 'conclusion': 'cancelled'}, 2, 'Error 1'),
                 (RUN | {'run_attempt': 2, 'status': 'in_progress', 'conclusion': None}, 2, 'Error 75')]
        for caller in ['bijux-atlas', 'bijux-core', 'bijux-gnss']:
            for detail, expected, diagnostic in cases:
                with self.subTest(caller=caller, conclusion=detail['conclusion']):
                    with api_fixture({'total_count': 1, 'workflow_runs': [RUN]}, detail) as (url, requests):
                        result = self.invoke(url, caller=caller)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertEqual(len(requests), 2)
                    if diagnostic:
                        self.assertIn(diagnostic, result.stderr)


if __name__ == '__main__':
    unittest.main()
