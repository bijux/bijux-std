from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest

PATH = (
    Path(__file__).resolve().parents[1] / ".github/scripts/scientific_change_receipt.py"
)
SPEC = importlib.util.spec_from_file_location("scientific_change_receipt", PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
BASE = "a" * 40
HEAD = "b" * 40


def comparison(files=None):
    return {
        "base_commit": {"sha": BASE},
        "merge_base_commit": {"sha": BASE},
        "status": "ahead",
        "total_commits": 1,
        "commits": [{"sha": HEAD}],
        "files": files
        if files is not None
        else [
            {"filename": "CHANGELOG.md", "status": "modified"},
            {"filename": "new.py", "previous_filename": "old.py", "status": "renamed"},
        ],
    }


class ScientificChangeReceiptTests(unittest.TestCase):
    def test_required_pollen_lint_receives_bounded_change_receipt(self):
        root = PATH.parents[2]
        manifest = json.loads(
            (root / ".github/standards/repo-config.manifest.json").read_text()
        )
        repo = next(
            row
            for row in manifest["repositories"]
            if row["name"] == "bijux-pollenomics"
        )
        steps = repo["workflow_wrappers"]["ci"]["jobs"]["checks"]["steps"]
        producer = next(
            step
            for step in steps
            if step.get("name") == "Capture scientific changed paths"
        )
        self.assertIn("bijux-pollenomics-dev", producer["if"])
        self.assertIn("matrix.target == 'lint'", producer["if"])
        self.assertIn("merge_group", producer["if"])
        self.assertIn("pull_request", producer["if"])
        self.assertEqual(producer["env"]["GITHUB_TOKEN"], "${{ github.token }}")
        self.assertIn(".github/scripts/scientific_change_receipt.py", producer["run"])
        mapping = (root / ".github/scripts/sync_github_standards.py").read_text()
        self.assertIn(
            '(".github/scripts/scientific_change_receipt.py", ".github/scripts/scientific_change_receipt.py")',
            mapping,
        )

    def test_both_event_types_bind_exact_shas_and_rename_sources(self):
        for event, payload in (
            ("pull_request", {"pull_request": {"base": {"sha": BASE}}}),
            ("merge_group", {"merge_group": {"base_sha": BASE, "head_sha": HEAD}}),
        ):
            with self.subTest(event=event):
                result = MODULE.build_receipt(event, payload, HEAD, HEAD, comparison())
                self.assertEqual(result["base_sha"], BASE)
                self.assertEqual(result["candidate_sha"], HEAD)
                self.assertEqual(
                    result["changed_paths"], ["CHANGELOG.md", "new.py", "old.py"]
                )

    def test_duplicate_comparison_rows_are_not_accepted(self):
        payload = {"pull_request": {"base": {"sha": BASE}}}
        entry = {"filename": "one.py", "status": "modified"}
        with self.assertRaises(ValueError):
            MODULE.build_receipt(
                "pull_request", payload, HEAD, HEAD, comparison([entry, entry])
            )

    def test_api_response_limit_is_enforced(self):
        from unittest.mock import patch

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self, limit):
                self.limit = limit
                return b"x" * limit

        class Opener:
            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                return Response()

        opener = Opener()
        with patch.object(MODULE, "build_opener", return_value=opener):
            with self.assertRaisesRegex(ValueError, "exceeds limit"):
                MODULE.fetch_comparison("bijux/bijux-pollenomics", BASE, HEAD, "token")
        self.assertEqual(opener.timeout, 20)
        self.assertTrue(opener.request.full_url.startswith("https://api.github.com/"))

    def test_stale_checkout_and_event_head_refuse(self):
        payload = {"merge_group": {"base_sha": BASE, "head_sha": HEAD}}
        with self.assertRaises(ValueError):
            MODULE.build_receipt("merge_group", payload, HEAD, BASE, comparison())
        with self.assertRaises(ValueError):
            MODULE.build_receipt("merge_group", payload, BASE, BASE, comparison())

    def test_truncated_missing_or_unrecognized_comparisons_refuse(self):
        payload = {"pull_request": {"base": {"sha": BASE}}}
        for files in (
            None,
            [{"filename": f"f{i}", "status": "modified"} for i in range(300)],
            [{"filename": "f", "status": "unknown"}],
            [{"filename": "../f", "status": "modified"}],
            [{"filename": "f", "status": "renamed"}],
        ):
            value = comparison()
            value["files"] = files
            with (
                self.subTest(files=files and len(files)),
                self.assertRaises(ValueError),
            ):
                MODULE.build_receipt("pull_request", payload, HEAD, HEAD, value)

    def test_stale_base_or_incomplete_commit_list_refuse(self):
        payload = {"pull_request": {"base": {"sha": BASE}}}
        for update in (
            {"merge_base_commit": {"sha": HEAD}},
            {"total_commits": 2},
            {"commits": [{"sha": BASE}]},
            {"status": "diverged"},
        ):
            value = comparison()
            value.update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                MODULE.build_receipt("pull_request", payload, HEAD, HEAD, value)


if __name__ == "__main__":
    unittest.main()
