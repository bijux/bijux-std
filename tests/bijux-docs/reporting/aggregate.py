"""Qualify complete browser coverage from explicitly assigned shard receipts."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def aggregate(inventories: list[dict], reports: list[dict]) -> dict:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "shared/bijux-ci"))
    from bijux_ci.reporting.browser import aggregate as verify
    members = {}
    physical = set()
    for report in reports:
        path = Path(report["junit"]["path"])
        metadata = path.stat()
        identity = (metadata.st_dev, metadata.st_ino)
        require(identity not in physical, "One physical JUnit member cannot represent multiple shards")
        physical.add(identity)
        members[str(path)] = path.read_bytes()
    return verify(inventories, reports, junit_bytes=members.__getitem__)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", action="append", required=True, type=Path)
    parser.add_argument("--report", action="append", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    inputs = args.inventory + args.report
    try:
        reports = []
        for path in args.report:
            report = json.loads(path.read_text())
            if "junit" in report:
                report["junit"]["path"] = str((path.parent / report["junit"]["path"]).resolve())
            reports.append(report)
        receipt = aggregate([json.loads(path.read_text()) for path in args.inventory], reports)
    except (ValueError, KeyError, TypeError, OSError) as error:
        receipt = {"schema": 1, "status": "failed", "error": str(error)}
    receipt["inputs"] = [{"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in inputs if path.exists()]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"Browser aggregate: {receipt['status']}: {receipt.get('executed_cases', receipt.get('error'))}")
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
