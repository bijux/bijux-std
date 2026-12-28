"""Accepted-source loading does not depend on caller Python module state."""
import hashlib
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path
from types import ModuleType
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/'shared/bijux-gh/scripts/foundation_image/source.py'
spec=importlib.util.spec_from_file_location('image_source_factory',PATH)
SOURCE=importlib.util.module_from_spec(spec);spec.loader.exec_module(SOURCE)


def expected(root):
    return {folder+'/'+name:hashlib.sha256((root/folder/name).read_bytes()).hexdigest()
            for folder,members in [('bijux-checks/consumer',SOURCE.CONSUMER_MODULES),('bijux-gh/scripts/foundation_image',(*SOURCE.API_MODULES,'source.py',*SOURCE.RESOURCE_FILES))]
            for name in members}


class ImageSourceTests(unittest.TestCase):
    def test_explicit_source_api_preserves_path_and_ambient_consumer_modules(self):
        before=list(sys.path);sentinel=ModuleType('consumer');sentinel.invalid=True
        with patch.dict(sys.modules,{'consumer':sentinel,'consumer.runtime':sentinel,'consumer.runtime.contracts':sentinel}):
            first=SOURCE.load_api(ROOT/'shared',expected_source_files=expected(ROOT/'shared'));second=SOURCE.load_api(ROOT/'shared',expected_source_files=expected(ROOT/'shared'))
            self.assertEqual(first.contracts.profile('bijux/bijux-std')['repository_id'],1212849789)
            self.assertEqual(second.contracts.profile('bijux/bijux-iac')['repository_id'],1223469411)
            self.assertIs(sys.modules['consumer'],sentinel)
        self.assertEqual(sys.path,before);self.assertEqual(first.source_files,second.source_files)
        self.assertEqual(first.source_sha256,second.source_sha256)
        self.assertNotEqual(first.module_prefix,second.module_prefix)
        self.assertEqual(set(first.source_files),{'bijux-checks/consumer/'+p for p in SOURCE.CONSUMER_MODULES}|{'bijux-gh/scripts/foundation_image/'+p for p in (*SOURCE.API_MODULES,'source.py',*SOURCE.RESOURCE_FILES)})

    def test_captured_byte_definitions_are_independent_of_another_loaded_source(self):
        owner=ROOT/'artifacts/tests/foundation-image-source';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as name:
            root=Path(name)
            for folder,members in [('bijux-checks/consumer',SOURCE.CONSUMER_MODULES),('bijux-gh/scripts/foundation_image',(*SOURCE.API_MODULES,'source.py',*SOURCE.RESOURCE_FILES))]:
                for file in members:
                    target=root/folder/file;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'shared'/folder/file,target)
            first=SOURCE.load_api(root,expected_source_files=expected(root))
            path=root/'bijux-gh/scripts/foundation_image/contracts.py'
            path.write_text(path.read_text()+'\nSOURCE_MARKER="distinct owned fixture"\n')
            second=SOURCE.load_api(root,expected_source_files=expected(root))
            self.assertFalse(hasattr(first.contracts,'SOURCE_MARKER'))
            self.assertEqual(second.contracts.SOURCE_MARKER,'distinct owned fixture')
            self.assertNotEqual(first.source_sha256,second.source_sha256)
            alias=root/'alias';alias.symlink_to(root/'bijux-gh',target_is_directory=True)
            with self.assertRaisesRegex(ValueError,'aliases'):SOURCE.captured(alias/'scripts/foundation_image/contracts.py')

    def test_missing_or_hardlinked_source_refuses_without_generic_module_alias(self):
        owner=ROOT/'artifacts/tests/foundation-image-source';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as name:
            root=Path(name)
            with self.assertRaises(OSError):SOURCE.load_api(root,expected_source_files=expected(root))
            path=root/'body.py';path.write_text('ordinary=1\n');other=root/'linked.py';other.hardlink_to(path)
            with self.assertRaisesRegex(ValueError,'single-link'):SOURCE.captured(path)

    def test_changed_member_during_capture_refuses_and_clears_private_namespace(self):
        original=SOURCE.captured;calls=0;before=set(sys.modules)
        def changed(path):
            nonlocal calls
            body,state=original(path);calls+=1
            if calls>len(SOURCE.CONSUMER_MODULES)+len(SOURCE.API_MODULES)+1:
                return body,(*state[:-1],state[-1]+1)
            return body,state
        with patch.object(SOURCE,'captured',side_effect=changed),self.assertRaisesRegex(ValueError,'changed before closure'):
            SOURCE.load_api(ROOT/'shared',expected_source_files=expected(ROOT/'shared'))
        self.assertFalse(any(x.startswith('bijux_foundation_') for x in set(sys.modules)-before))

    def test_changed_source_after_independent_check_refuses_before_any_module_execution(self):
        original=SOURCE.captured;wanted=expected(ROOT/'shared');before=set(sys.modules)
        def changed(path):
            body,state=original(path)
            if str(path).endswith('/foundation_image/__init__.py'):
                body+=b'\nraise AssertionError("unverified module must not execute")\n'
            return body,state
        with patch.object(SOURCE,'captured',side_effect=changed),self.assertRaisesRegex(ValueError,'independently accepted'):
            SOURCE.load_api(ROOT/'shared',expected_source_files=wanted)
        self.assertFalse(any(x.startswith('bijux_foundation_') for x in set(sys.modules)-before))
