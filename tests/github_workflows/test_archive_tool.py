"""Tool labels never substitute for approved archive, executable and platform bytes."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("archive_tool", ROOT / "shared/bijux-gh/scripts/archive_release/tool.py")
TOOL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TOOL)


class ArchiveToolTests(unittest.TestCase):
    def setUp(self):
        root = ROOT / "artifacts/archive-release/tests"
        root.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.binary = bytes.fromhex("7f454c4602010100000000000000000002003e00") + b"controlled fixture; never executed"
        self.lock = TOOL.read_lock()

    def archive(self, binary=None, *, symlink=False, duplicate=False):
        binary = self.binary if binary is None else binary
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            entry = tarfile.TarInfo("oras")
            entry.size = len(binary)
            if symlink:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "outside"
                archive.addfile(entry)
            else:
                archive.addfile(entry, io.BytesIO(binary))
                if duplicate:
                    archive.addfile(entry, io.BytesIO(binary))
        data = stream.getvalue()
        lock = {**self.lock, "archive_sha256": hashlib.sha256(data).hexdigest(), "archive_size": len(data),
                "executable_sha256": hashlib.sha256(binary).hexdigest(), "executable_size": len(binary)}
        return data, lock

    def locked_fixture(self):
        data, lock = self.archive()
        path = self.root / "oras.lock.json"
        path.write_text(json.dumps(lock))
        return data, path

    def test_approved_official_release_has_both_exact_identities(self):
        self.assertEqual(self.lock["archive_sha256"], "b4efc97a91f471f323f193ea4b4d63d8ff443ca3aab514151a30751330852827")
        self.assertEqual(self.lock["executable_sha256"], "90d7256c6209ffb8e2c6a2d3e14388cb41f9d0583a99116f2649f56df9854f53")
        self.assertEqual(self.lock["platform"], "linux/amd64")

    def test_corrupt_archive_is_refused_before_tar_parsing(self):
        data, lock = self.archive()
        with patch.object(TOOL.tarfile, "open") as parser, self.assertRaisesRegex(ValueError, "archive bytes"):
            TOOL.extract_executable(data + b"corruption", lock)
        parser.assert_not_called()

    def test_wrong_executable_architecture_links_duplicates_and_hashes_refuse(self):
        data, lock = self.archive()
        broken = {**lock, "executable_sha256": "a" * 64}
        with self.assertRaisesRegex(ValueError, "executable bytes"):
            TOOL.extract_executable(data, broken)
        for arguments in [{"binary": b"not an executable"},
                          {"binary": self.binary[:18] + b"\xb7\x00" + self.binary[20:]},
                          {"symlink": True}, {"duplicate": True}]:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                TOOL.extract_executable(*self.archive(**arguments))

    def test_missing_or_incomplete_approval_and_arbitrary_versions_fail(self):
        path = self.root / "missing.json"
        with self.assertRaisesRegex(ValueError, "unavailable"):
            TOOL.read_lock(path)
        for key in self.lock:
            value = copy.deepcopy(self.lock)
            value.pop(key)
            path.write_text(json.dumps(value))
            with self.subTest(key=key), self.assertRaises(ValueError):
                TOOL.read_lock(path)
        with self.assertRaises(ValueError):
            TOOL.read_lock(version="1.3.0")

    def test_verified_fixture_cache_reuses_only_exact_bytes_and_never_executes(self):
        data, lock_path = self.locked_fixture()
        cache = self.root / "cache"
        with patch.object(TOOL, "native_platform"), patch.object(TOOL.subprocess, "run") as run:
            installed = TOOL.install(cache, lock_path=lock_path, fetch=lambda *_: data)
            self.assertEqual(installed.read_bytes(), self.binary)
            with patch.object(TOOL, "download", side_effect=AssertionError("unexpected fetch")):
                self.assertEqual(TOOL.install(cache, lock_path=lock_path, fetch=TOOL.download), installed)
            run.assert_not_called()

    def test_corrupt_download_and_corrupt_cache_never_extract_or_execute(self):
        data, lock_path = self.locked_fixture()
        with patch.object(TOOL, "native_platform"), patch.object(TOOL, "extract_executable") as extraction:
            with self.assertRaises(ValueError):
                TOOL.install(self.root / "bad", lock_path=lock_path, fetch=lambda *_: data + b"bad")
            extraction.assert_not_called()
        with patch.object(TOOL, "native_platform"):
            executable = TOOL.install(self.root / "cache", lock_path=lock_path, fetch=lambda *_: data)
            executable.write_bytes(b"same version label; different bytes")
            with patch.object(TOOL.subprocess, "run") as run, self.assertRaises(ValueError):
                TOOL.qualify(executable, lock_path=lock_path)
            run.assert_not_called()
            with self.assertRaises(ValueError):
                TOOL.install(self.root / "cache", lock_path=lock_path)
            executable.write_bytes(self.binary)
            (executable.parent / "oras_1.2.3_linux_amd64.tar.gz").write_bytes(b"bad")
            with self.assertRaises(ValueError):
                TOOL.install(self.root / "cache", lock_path=lock_path)

    def test_unsupported_host_refuses_before_acquisition(self):
        for system, machine in [("Darwin", "arm64"), ("Linux", "aarch64"), ("Windows", "AMD64")]:
            with patch.object(TOOL.platform, "system", return_value=system), \
                    patch.object(TOOL.platform, "machine", return_value=machine), \
                    patch.object(TOOL, "download") as fetch, self.subTest(system=system), self.assertRaises(ValueError):
                TOOL.install(self.root / "cache", fetch=fetch)
            fetch.assert_not_called()

    def test_cache_links_and_redirects_outside_public_release_hosts_refuse(self):
        (self.root / "alias").symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            TOOL.ordinary(self.root / "alias/oras")
        for url in ["http://github.com/asset", "https://github.com.invalid/asset", "https://user@github.com/asset",
                    "https://example.invalid/asset", "https://github.com:8443/asset"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                TOOL.PublicRedirect().redirect_request(None, None, 302, "", {}, url)

    def test_explicit_captured_lock_bytes_do_not_reread_mutable_source_path(self):
        data=self.lock.copy();raw=json.dumps(data).encode();path=self.root/'changed-lock.json';path.write_text('{}')
        self.assertEqual(TOOL.read_lock(path,data=raw),data)
        self.assertEqual(TOOL.read_lock(self.root/'missing',data=raw),data)
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            TOOL.read_lock(path,data=b'{"schema_version":1,"schema_version":1}')
        for invalid in (b'',b' '*(1024*1024+1),'not-bytes'):
            with self.assertRaises(ValueError):TOOL.read_lock(path,data=invalid)

    def test_bounded_executor_remains_after_exact_executable_and_lock_admission(self):
        from types import SimpleNamespace
        data,lock=self.archive();binary=self.root/'oras';binary.write_bytes(self.binary);binary.chmod(0o755)
        observed=[]
        def execute(argv,**kwargs):
            observed.append((argv,kwargs));return SimpleNamespace(returncode=0,stdout='Version: 1.2.3\n')
        with patch.object(TOOL,'native_platform'):
            result=TOOL.qualify(binary,lock_bytes=json.dumps(lock).encode(),execute=execute)
            self.assertEqual(result['version'],'1.2.3');self.assertEqual(observed[0][1]['timeout'],15)
            self.assertEqual(observed[0][0],[str(binary),'version'])
            binary.write_bytes(b'changed')
            with self.assertRaises(ValueError):TOOL.qualify(binary,lock_bytes=json.dumps(lock).encode(),execute=execute)
            self.assertEqual(len(observed),1)
