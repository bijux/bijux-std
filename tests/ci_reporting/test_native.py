"""Complete live collection boundaries use fixed routes and one family budget."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error
ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('bijux_native_api',ROOT/'shared/bijux-gh/ci/native.py')
NATIVE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(NATIVE)

class Response(io.BytesIO):
    status=200

class NativeAPITests(unittest.TestCase):
    def api(self,**kwargs):return NATIVE.NativeAPI('owner/repository','read-only-example',**kwargs)

    def test_complete_pages_require_stable_totals_and_distinct_members(self):
        for failure in ('none','missing','duplicate','changed-total'):
            api=self.api();rows=[dict(id=index) for index in range(1,101)]
            tail=[dict(id=101)]
            if failure=='missing':rows.pop()
            elif failure=='duplicate':tail=[dict(id=1)]
            pages=[dict(total_count=101,jobs=rows),dict(total_count=102 if failure=='changed-total' else 101,jobs=tail)]
            with patch.object(api,'request',side_effect=pages):
                if failure=='none':self.assertEqual(len(api.pages('/actions/runs/1/attempts/1/jobs','jobs')['jobs']),101)
                else:
                    with self.subTest(failure=failure),self.assertRaises(ValueError):api.pages('/actions/runs/1/attempts/1/jobs','jobs')

    def test_filter_all_and_expansion_share_the_budget(self):
        api=self.api(bytes_limit=4,requests=1)
        with patch.object(api,'request',return_value=dict(total_count=0,check_runs=[])) as request:
            api.pages('/check-suites/1/check-runs','check_runs')
            self.assertIn('filter=all',request.call_args.args[0])
        api.reserve_expansion(4)
        with self.assertRaises(ValueError):api.reserve_expansion(1)
        api=self.api(requests=1)
        api.reserve()
        with self.assertRaises(ValueError):api.reserve()

    def test_foreign_paths_duplicate_json_and_secret_redirects_refuse(self):
        for route in ('https://example.invalid','/../issues','/actions?per_page=100&page=1&token=secret','/actions%2fruns'):
            with self.subTest(route=route),self.assertRaises(ValueError):self.api().request(route)
        api=self.api()
        with patch.object(api.opener,'open',return_value=Response(b'{"id":1,"id":2}')):
            with self.assertRaises(ValueError):api.request('')
        error=urllib.error.HTTPError('private-url',302,'redirect',{'Location':'https://evil.invalid/?signed=hidden'},None)
        api=self.api()
        with patch.object(api.opener,'open',side_effect=error):
            with self.assertRaises(ValueError) as caught:api.request('/actions/artifacts/1/zip',binary=True,redirect=True)
            self.assertNotIn('hidden',str(caught.exception))

    def test_storage_request_does_not_forward_bearer_and_errors_are_sanitized(self):
        api=self.api();location='https://productionresultssa1.blob.core.windows.net/private?sig=hidden'
        redirect=urllib.error.HTTPError('private-url',302,'redirect',{'Location':location},None)
        with patch.object(api.opener,'open',side_effect=[redirect,Response(b'bytes')]) as opened:
            self.assertEqual(api.request('/actions/artifacts/1/zip',binary=True,redirect=True),b'bytes')
            self.assertFalse(opened.call_args.args[0].has_header('Authorization'))
        api=self.api()
        with patch.object(api.opener,'open',side_effect=[redirect,urllib.error.URLError(location)]):
            with self.assertRaises(ValueError) as caught:api.request('/actions/artifacts/1/zip',binary=True,redirect=True)
            self.assertNotIn('hidden',str(caught.exception))
