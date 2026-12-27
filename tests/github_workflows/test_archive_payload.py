"""Repeated normalized payloads retain bytes, media types and local ORAS semantics."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location("archive_" + name, ROOT / f"shared/bijux-gh/scripts/archive_release/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PAYLOAD, TOOL = load("payload"), load("tool")


class ArchivePayloadTests(unittest.TestCase):
    def setUp(self):
        root = ROOT / "artifacts/archive-release/tests"
        root.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def stage(self, root, *, reverse=False, timestamp=1, mode=0o644):
        names = ["package-dist-sdist.tar.gz", "nested/package.whl", "nested/run.sh", "package-sbom-prod.cdx.json",
                 "nested/" + "long-name-" * 15 + "é.whl"]
        if reverse:
            names.reverse()
        for name in names:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(("opaque release bytes: " + name).encode())
            path.chmod(mode | (0o100 if name == "nested/run.sh" else 0))
            os.utime(path, (timestamp, timestamp))
        for directory in [root / "nested", root]:
            os.utime(directory, (timestamp, timestamp))
        return root

    def test_order_timestamps_incidental_modes_and_archive_filename_do_not_change_digests(self):
        first = self.stage(self.root / "first", timestamp=1710000000, mode=0o600)
        second = self.stage(self.root / "second", reverse=True, timestamp=1810000000, mode=0o664)
        a = PAYLOAD.create(first, self.root / "first.tar.gz")
        b = PAYLOAD.create(second, self.root / "different-name.tar.gz")
        self.assertEqual(a, b)
        self.assertEqual((self.root / "first.tar.gz").read_bytes(), (self.root / "different-name.tar.gz").read_bytes())
        self.assertEqual((self.root / "first.tar.gz").read_bytes()[4:8], b"\0" * 4)
        with tarfile.open(self.root / "first.tar.gz") as archive:
            for member in archive:
                self.assertEqual((member.uid, member.gid, member.mtime, member.uname, member.gname), (0, 0, 0, "", ""))
                expected_mode = 0o755 if member.isdir() or member.name.endswith("/run.sh") else 0o644
                self.assertEqual(member.mode, expected_mode)
                if member.isfile():
                    self.assertEqual(archive.extractfile(member).read(), (first / member.name.removeprefix("./")).read_bytes())
            archive.extractall(self.root / "extracted", filter="data")
        self.assertEqual((self.root / "extracted/nested/run.sh").stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root / "extracted/nested/package.whl").stat().st_mode & 0o777, 0o644)
        self.assertEqual({row["path"]: row["mode"] for row in a["members"]}["nested/run.sh"], 0o755)

    def test_execute_intent_is_part_of_payload_and_archive_identity(self):
        stage = self.stage(self.root / "payload")
        first = PAYLOAD.create(stage, self.root / "without-execute.tar.gz")
        (stage / "nested/package.whl").chmod(0o744)
        second = PAYLOAD.create(stage, self.root / "with-execute.tar.gz")
        self.assertNotEqual(first["payload_sha256"], second["payload_sha256"])
        self.assertNotEqual(first["archive_sha256"], second["archive_sha256"])
        self.assertEqual({row["path"]: row["mode"] for row in second["members"]}["nested/package.whl"], 0o755)

    def test_changed_payload_changes_both_digests(self):
        stage = self.stage(self.root / "payload")
        a = PAYLOAD.create(stage, self.root / "a.tar.gz")
        (stage / "nested/package.whl").write_bytes(b"different package bytes")
        b = PAYLOAD.create(stage, self.root / "b.tar.gz")
        self.assertNotEqual(a["payload_sha256"], b["payload_sha256"])
        self.assertNotEqual(a["archive_sha256"], b["archive_sha256"])

    def test_empty_alias_special_file_and_recursive_output_refuse(self):
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaises(ValueError):
            PAYLOAD.create(empty, self.root / "empty.tar.gz")
        stage = self.stage(self.root / "payload")
        with self.assertRaises(ValueError):
            PAYLOAD.create(stage, stage / "recursive.tar.gz")
        (stage / "link").symlink_to(stage / "nested/package.whl")
        with self.assertRaises(ValueError):
            PAYLOAD.create(stage, self.root / "linked.tar.gz")
        (stage / "link").unlink()
        os.link(stage / "nested/package.whl", stage / "hardlink")
        with self.assertRaises(ValueError):
            PAYLOAD.create(stage, self.root / "hardlinked.tar.gz")
        (stage / "hardlink").unlink()
        os.mkfifo(stage / "pipe")
        with self.assertRaises(ValueError):
            PAYLOAD.create(stage, self.root / "special.tar.gz")

    def test_membership_change_during_packaging_cannot_produce_an_accepted_receipt(self):
        stage = self.stage(self.root / "payload")
        original = PAYLOAD.describe
        calls = 0
        def changing(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                (stage / "added").write_bytes(b"new input")
            return original(path)
        with patch.object(PAYLOAD, "describe", side_effect=changing), self.assertRaisesRegex(ValueError, "changed"):
            PAYLOAD.create(stage, self.root / "changed.tar.gz")

    def test_tar_members_and_payload_receipt_use_one_described_census(self):
        stage = self.stage(self.root / "payload")
        original = PAYLOAD.members
        calls = 0
        def changing(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                (stage / "added").write_bytes(b"new input between membership scans")
            return original(path)
        with patch.object(PAYLOAD, "members", side_effect=changing), self.assertRaisesRegex(ValueError, "changed"):
            PAYLOAD.create(stage, self.root / "one-census.tar.gz")

    def test_native_linux_verified_oras_preserves_archive_media_or_host_refuses(self):
        if platform.system() != "Linux" or platform.machine() != "x86_64":
            with self.assertRaisesRegex(ValueError, "native Linux AMD64"):
                TOOL.install(self.root / "native-tools")
            return
        executable = TOOL.install(ROOT / "artifacts/archive-release/native-tools")
        identity = TOOL.qualify(executable)
        stage = self.stage(self.root / "payload", reverse=True, timestamp=1810000000)
        archive = self.root / ".github/tmp/package-ghcr/package-v1.2.3.tar.gz"
        receipt = PAYLOAD.create(stage, archive)
        layout = str(self.root / "oci-layout") + ":v1.2.3"
        environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "LANG": "C", "LC_ALL": "C"}
        run = lambda arguments: subprocess.run([str(executable), *arguments], cwd=self.root, env=environment,
                                               check=True, capture_output=True, text=True, timeout=30)
        run(["push", "--oci-layout", layout, "--artifact-type", "application/vnd.bijux.release-bundle.v1+tar",
             archive.relative_to(self.root).as_posix() + ":application/gzip"])
        manifest = json.loads(run(["manifest", "fetch", "--oci-layout", layout]).stdout)
        self.assertEqual(manifest["artifactType"], "application/vnd.bijux.release-bundle.v1+tar")
        self.assertEqual([(layer["mediaType"], layer["digest"], layer["size"]) for layer in manifest["layers"]],
                         [("application/gzip", "sha256:" + receipt["archive_sha256"], receipt["archive_size"])])
        self.assertEqual(manifest["layers"][0]["annotations"]["org.opencontainers.image.title"],
                         ".github/tmp/package-ghcr/package-v1.2.3.tar.gz")
        self.assertEqual(receipt["archive_sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
        # The required native suite retains this sanitized execution identity in its log.
        print("Native archive qualification: " + json.dumps({"tool": identity, "payload": receipt,
                                                             "manifest": manifest}, sort_keys=True))
