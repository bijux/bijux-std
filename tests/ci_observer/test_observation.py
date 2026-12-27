from __future__ import annotations

import copy
import io
import json
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from test_wait_for_ci import MODULE


RUN = json.loads((Path(__file__).parent / 'fixtures/successful-run.json').read_text())
ENVIRONMENT = {
    'GITHUB_TOKEN': 'fixture-token', 'GITHUB_REPOSITORY': 'bijux/example',
    'TARGET_SHA': 'a' * 40, 'TARGET_REF_NAME': 'main', 'GITHUB_REF_TYPE': 'branch',
}


class ObservationTests(unittest.TestCase):
    def observe(self, runs, *, detail=None, payload=None, environment=None):
        requests = []
        listing = {'total_count': len(runs), 'workflow_runs': runs} if payload is None else payload

        def transport(url, token):
            requests.append(url)
            if '/actions/workflows/ci.yml/runs?' in url:
                return listing
            if detail is not None:
                if isinstance(detail, Exception):
                    raise detail
                return detail
            run_id = int(url.rsplit('/', 1)[1])
            return max((run for run in runs if run['id'] == run_id), key=lambda run: run['run_attempt'])

        output = io.StringIO()
        with (mock.patch.dict(MODULE.os.environ, ENVIRONMENT | (environment or {}), clear=True),
              mock.patch.object(MODULE, 'github_get_json', side_effect=transport),
              redirect_stdout(output), redirect_stderr(output)):
            result = MODULE.main()
        self.assertLessEqual(len(requests), 2)
        return result, output.getvalue(), requests

    def test_missing_requested_branch_never_uses_another_success(self):
        run = RUN | {'head_branch': 'release'}
        self.assertEqual(self.observe([run])[0], 75)

    def test_equal_timestamps_select_later_run_in_either_response_order(self):
        failure = RUN | {'id': 121, 'run_number': 21, 'conclusion': 'failure'}
        for runs in ([RUN, failure], [failure, RUN]):
            with self.subTest(order=[row['id'] for row in runs]):
                result, output, _ = self.observe(runs)
                self.assertEqual(result, 1)
                self.assertIn('run_id=121', output)

    def test_run_id_resolves_remaining_timestamp_and_number_tie(self):
        failure = RUN | {'id': 121, 'conclusion': 'cancelled'}
        for runs in ([RUN, failure], [failure, RUN]):
            self.assertEqual(self.observe(runs)[0], 1)

    def test_latest_run_does_not_fall_back_to_older_success(self):
        for status, conclusion, expected in [('completed', 'failure', 1), ('completed', 'cancelled', 1),
                                              ('queued', None, 75), ('in_progress', None, 75)]:
            with self.subTest(status=status, conclusion=conclusion):
                later = RUN | {'id': 121, 'run_number': 21, 'created_at': '2026-08-10T12:01:00Z',
                               'status': status, 'conclusion': conclusion}
                self.assertEqual(self.observe([RUN, later])[0], expected)

    def test_selected_run_detail_observes_latest_attempt(self):
        for status, conclusion, expected in [('completed', 'failure', 1), ('completed', 'cancelled', 1),
                                              ('queued', None, 75), ('completed', 'success', 0)]:
            with self.subTest(status=status, conclusion=conclusion):
                detail = RUN | {'run_attempt': 2, 'updated_at': '2026-08-10T12:04:00Z',
                                'status': status, 'conclusion': conclusion}
                self.assertEqual(self.observe([RUN], detail=detail)[0], expected)

    def test_conflicting_attempt_rows_are_rejected_in_either_order(self):
        failed_retry = RUN | {'run_attempt': 2, 'conclusion': 'failure',
                              'updated_at': '2026-08-10T12:04:00Z'}
        for runs in ([RUN, failed_retry], [failed_retry, RUN]):
            self.assertEqual(self.observe(runs)[0], 1)

    def test_contradictory_duplicate_attempt_is_rejected_in_either_order(self):
        conflict = RUN | {'conclusion': 'failure'}
        for runs in ([RUN, conflict], [conflict, RUN]):
            self.assertEqual(self.observe(runs)[0], 1)

    def test_identical_duplicate_rows_do_not_establish_complete_visibility(self):
        self.assertEqual(self.observe([RUN, copy.deepcopy(RUN)])[0], 1)

    def test_response_identity_mismatch_is_rejected(self):
        for field, value in [('head_sha', 'b' * 40), ('event', 'pull_request'),
                             ('path', '.github/workflows/other.yml'), ('repository', {'full_name': 'bijux/other'}),
                             ('head_repository', {'full_name': 'bijux/other'})]:
            with self.subTest(field=field):
                self.assertEqual(self.observe([RUN | {field: value}])[0], 1)

    def test_detail_must_preserve_selected_identity_and_not_regress(self):
        for field, value in [('id', 122), ('head_sha', 'b' * 40), ('head_branch', 'release'),
                             ('workflow_id', 11), ('path', '.github/workflows/other.yml'),
                             ('path', '.github/workflows/ci.yml@other'),
                             ('run_number', 19), ('run_attempt', 0), ('event', 'pull_request'),
                             ('repository', {'full_name': 'bijux/other'}),
                             ('head_repository', {'full_name': 'bijux/other'}),
                             ('created_at', '2026-08-10T12:01:00Z'),
                             ('updated_at', '2026-08-10T12:01:00Z'), ('conclusion', 'failure')]:
            with self.subTest(field=field):
                self.assertEqual(self.observe([RUN], detail=RUN | {field: value})[0], 1)
        retry = RUN | {'run_attempt': 2}
        self.assertEqual(self.observe([retry], detail=RUN)[0], 1)

    def test_absent_ambiguous_tag_and_conflicting_ref_identity_cannot_pass(self):
        cases = [
            {'TARGET_REF_NAME': ''}, {'GITHUB_REF_TYPE': ''},
            {'GITHUB_REF_TYPE': 'tag'}, {'TARGET_REF_NAME': 'refs/tags/main'},
            {'GITHUB_REF': 'refs/tags/main'}, {'GITHUB_REF': 'refs/heads/other'},
            {'GITHUB_REF_TYPE': 'unknown'},
        ]
        for environment in cases:
            with self.subTest(environment=environment):
                self.assertEqual(self.observe([RUN], environment=environment)[0], 1)

    def test_explicit_branch_refs_and_github_branch_identity_are_supported(self):
        for environment in [
            {'TARGET_REF_NAME': 'refs/heads/main', 'GITHUB_REF_TYPE': ''},
            {'GITHUB_REF_TYPE': '', 'GITHUB_REF': 'refs/heads/main'},
            {'GITHUB_REF': 'refs/heads/main'},
        ]:
            self.assertEqual(self.observe([RUN], environment=environment)[0], 0)

    def test_workflow_display_name_is_not_identity_and_path_suffix_is_supported(self):
        run = RUN | {'name': 'Repository checks', 'path': '.github/workflows/ci.yml@main'}
        self.assertEqual(self.observe([run])[0], 0)

    def test_missing_and_incomplete_listings_cannot_pass(self):
        cases = [({}, 1), ([], 1), ({'workflow_runs': [RUN]}, 1),
                 ({'total_count': 2, 'workflow_runs': [RUN]}, 1),
                 ({'total_count': 21, 'workflow_runs': [RUN]}, 1),
                 ({'total_count': True, 'workflow_runs': [RUN]}, 1),
                 ({'total_count': 0, 'workflow_runs': []}, 75),
                 ({'total_count': 1, 'workflow_runs': {}}, 1)]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                self.assertEqual(self.observe([], payload=payload)[0], expected)

    def test_conflicting_workflow_ids_cannot_be_hidden_by_another_branch(self):
        conflict = RUN | {'id': 121, 'workflow_id': 10, 'head_branch': 'release'}
        self.assertEqual(self.observe([RUN, conflict])[0], 1)

    def test_invalid_target_sha_or_workflow_identity_is_nonaccepting(self):
        for environment in [{'TARGET_SHA': 'a' * 7}, {'TARGET_SHA': 'A' * 40},
                            {'GH_RELEASE_CI_WORKFLOW_FILE': '9'},
                            {'GH_RELEASE_CI_WORKFLOW_FILE': '../ci.yml'}]:
            self.assertEqual(self.observe([RUN], environment=environment)[0], 1)

    def test_full_workflow_path_selects_configured_workflow(self):
        self.assertEqual(self.observe([RUN], environment={
            'GH_RELEASE_CI_WORKFLOW_FILE': '.github/workflows/ci.yml'})[0], 0)

    def test_malformed_run_and_state_fields_are_nonaccepting(self):
        for field in ['id', 'run_number', 'run_attempt', 'workflow_id', 'head_sha', 'head_branch',
                      'path', 'created_at', 'updated_at', 'status', 'conclusion', 'repository', 'head_repository']:
            run = dict(RUN)
            del run[field]
            with self.subTest(missing=field):
                self.assertEqual(self.observe([run])[0], 1)
        for field, value in [('id', True), ('run_number', '20'), ('created_at', 'yesterday'),
                             ('created_at', '2026-08-10T12:00:00'), ('status', 'unknown'),
                             ('conclusion', None), ('conclusion', 'unknown'),
                             ('status', 'queued'), ('head_branch', None)]:
            with self.subTest(field=field, value=value):
                self.assertEqual(self.observe([RUN | {field: value}])[0], 1)

    def test_unavailable_detail_is_nonaccepting_without_retry(self):
        result, _, requests = self.observe([RUN], detail=urllib.error.URLError('fixture unavailable'))
        self.assertEqual(result, 1)
        self.assertEqual(len(requests), 2)


if __name__ == '__main__':
    unittest.main()
