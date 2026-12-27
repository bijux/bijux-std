"""Collect pytest's native selection and terminal outcomes without replacing it."""
from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
import sys
import uuid

from .execution import write_json
from .identity import digest, file_digest, require, source, tool
from .membership import aggregate


class Observer:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.deselected, self.reports = [], []
        self.selection = None

    def pytest_configure(self, config):
        import pytest
        self.config = config
        self.root = Path(os.environ.get("BIJUX_GATE_SOURCE_ROOT", config.invocation_params.dir)).resolve()
        self.before = source(self.root)
        version = importlib.metadata.version("pytest")
        numbers = tuple(map(int, version.split(".")[:2]))
        require((8, 4) <= numbers < (10, 0), "Native pytest receipts require the supported pytest >=8.4,<10 baseline")
        require(not getattr(config.option, "numprocesses", None), "Distributed pytest needs worker-bound native receipts")
        self.pytest_identity = {"status": "available", "version": version,
                                "module_sha256": file_digest(pytest.__file__),
                                "interpreter": tool([sys.executable, "--version"])}

    def pytest_deselected(self, items):
        self.deselected.extend(item.nodeid for item in items)

    def pytest_collection_finish(self, session):
        names = [item.nodeid for item in session.items]
        require(len(names) == len(set(names)), "Duplicate native pytest selection")
        exclusions = [{"id": name, "required": True, "reason": "deselected by native pytest configuration or selectors"}
                      for name in self.deselected]
        if not names:
            exclusions.append({"id": "pytest-tests", "required": True, "reason": "native pytest selected no tests"})
        self.selection = {"schema_version": 1, "source": self.before,
                          "scope": {"kind": "test-roots", "package": os.environ.get("BIJUX_GATE_PACKAGE", ""),
                                    "roots": list(self.config.args), "rootdir": str(self.config.rootpath)},
                          "coverage": "complete-configured-scope", "obligations": [{"id": "pytest", "tests": names}],
                          "tools": [self.pytest_identity], "exclusions": exclusions,
                          "policy": {"maxfail": self.config.option.maxfail,
                                     "keyword": self.config.option.keyword, "markers": self.config.option.markexpr},
                          "arguments": list(self.config.invocation_params.args)}
        write_json(self.directory / "selection.json", self.selection)

    def pytest_runtest_logreport(self, report):
        self.reports.append({"id": report.nodeid, "when": report.when, "outcome": report.outcome,
                             "duration_seconds": report.duration})

    def pytest_sessionfinish(self, session, exitstatus):
        if self.selection is None:
            write_json(self.directory / "decision.json", {"selected_gate_passed": False,
                "complete_required_decision": False, "release_decision": False,
                "reason": "native pytest collection did not complete", "exit_code": int(exitstatus)})
            return
        expected = self.selection["obligations"][0]["tests"]
        executed = [row["id"] for row in self.reports if row["when"] == "call"]
        require(len(executed) == len(set(executed)), "Repeated native pytest execution requires an explicit retry adapter")
        passed = (int(exitstatus) == 0 and expected and set(expected) == set(executed)
                  and all(row["outcome"] == "passed" for row in self.reports)
                  and self.before == source(self.root))
        receipt = {"id": "pytest", "selection_sha256": digest(self.selection),
                   "status": "passed" if passed else ("cancelled" if int(exitstatus) == 2 else "failed"),
                   "tests": executed, "exit_code": int(exitstatus), "logger_exit_code": 0,
                   "reports": self.reports, "not_run": sorted(set(expected) - set(executed)),
                   "source_unchanged": self.before == source(self.root)}
        decision = aggregate(self.selection, [receipt])
        write_json(self.directory / "receipt.json", receipt)
        write_json(self.directory / "decision.json", decision)


def main(arguments):
    import pytest
    directory = os.environ.get("BIJUX_GATE_REPORT_DIR")
    if not directory or any(value in arguments for value in ("--help", "-h", "--version", "-V")):
        return int(pytest.main(arguments))
    root = Path(os.environ.get("BIJUX_GATE_SOURCE_ROOT", Path.cwd())).resolve()
    output = Path(directory).absolute()
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Native pytest reports require ordinary repository artifacts")
    output = output / ("pytest-" + uuid.uuid4().hex)
    output.mkdir(parents=True, exist_ok=False)
    result = int(pytest.main(arguments, plugins=[Observer(output)]))
    decision = output / "decision.json"
    if not decision.is_file():
        return result or 2
    import json
    return result or (0 if json.loads(decision.read_text())["selected_gate_passed"] else 2)
