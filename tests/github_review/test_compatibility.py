"""Record the historical label-only boundary while refusing it in the candidate."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from .test_decisions import pr
ROOT=Path(__file__).resolve().parents[2]


class ReviewCompatibilityTests(unittest.TestCase):
    def test_historical_label_only_acceptance_is_not_candidate_head_bound_proof(self):
        workflow=(ROOT/'shared/bijux-gh/workflows/pr-approval-policy.yml').read_text()
        source=textwrap.dedent(workflow.split("          python3 - <<'PY'\n",1)[1].split('          PY\n',1)[0])
        current=pr(True);current['labels']=[dict(name='owner-self-signoff')]
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            event=Path(directory)/'event.json';event.write_text(json.dumps(dict(pull_request=current)))
            class Response(io.BytesIO):
                def __enter__(self):return self
                def __exit__(self,*args):self.close()
            with patch.dict(os.environ,GH_REPOSITORY='bijux/fixture',GH_TOKEN='fixture-read-only',
                    GH_EVENT_NAME='pull_request_target',GH_EVENT_PATH=str(event),
                    OWNER_LOGIN='bijux',OWNER_SELF_SIGNOFF_LABEL='owner-self-signoff'), \
                    patch('urllib.request.urlopen',return_value=Response(json.dumps(current).encode())), \
                    contextlib.redirect_stdout(io.StringIO()),self.assertRaises(SystemExit) as historical:
                exec(compile(source,'historical-review-producer','exec'),{})
            self.assertEqual(historical.exception.code,0)
        candidate=runpy.run_path(str(ROOT/'shared/bijux-gh/policy/reviews.py'))
        with self.assertRaises(ValueError):
            candidate['evaluate'](current,[],[],comments=[],events=[],expected_comments=[],expected_events=[])


class NativeEventPathTests(unittest.TestCase):
    def test_candidate_reads_native_event_file_when_legacy_context_is_empty(self):
        policy=runpy.run_path(str(ROOT/'shared/bijux-gh/policy/reviews.py'))
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            event=Path(directory)/'event.json';event.write_text(json.dumps(dict(pull_request=pr())))
            namespace=policy['main'].__globals__
            with patch.dict(os.environ,GH_EVENT_NAME='pull_request_target',GH_EVENT_PATH='',
                    GITHUB_EVENT_PATH=str(event),GITHUB_REPOSITORY_ID='100',GH_REPOSITORY='bijux/fixture',
                    GH_TOKEN='fixture-read-only'),patch.dict(namespace,API=lambda *args:None,
                    observe=lambda *args:dict(head_sha='a'*40)),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(policy['main'](),0)
