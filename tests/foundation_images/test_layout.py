"""OCI transport bounds and parent-index assembly preserve tested leaf bytes."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-checks'))
sys.path.insert(0,str(ROOT/'shared/bijux-gh/scripts'))
from foundation_image import layout
from tests.foundation_images import test_oci as graph_fixture


class LayoutTransportTests(unittest.TestCase):
    def fixture(self,platform):
        value=graph_fixture.LayoutTests();value.setUp();self.addCleanup(value.doCleanups)
        value.expect['expected_platforms']=[platform]
        digest=value.layout(nested=False)
        return value,digest

    def test_archive_roundtrip_then_merged_index_binds_the_exact_tested_platforms(self):
        one,a=self.fixture('linux/amd64');two,b=self.fixture('linux/arm64')
        archive=one.root.parent/'candidate.tar';layout.archive(one.root,archive)
        restored=layout.extract(archive,one.root.parent/'restored')
        for path in one.root.rglob('*'):
            if path.is_file():self.assertEqual(path.read_bytes(),(restored/path.relative_to(one.root)).read_bytes())
        result=layout.merge({'linux/amd64':restored,'linux/arm64':two.root},one.root.parent/'assembled',
            repository='bijux/bijux-std',source_revision='a'*40,version='0.1.0',
            expected_digests={'linux/amd64':a,'linux/arm64':b})
        self.assertFalse(result['rebuild_performed']);self.assertTrue(result['parent_index_verified'])
        self.assertEqual(result['graph']['platforms']['linux/amd64']['manifest_digest'],a)
        self.assertEqual(result['graph']['platforms']['linux/arm64']['manifest_digest'],b)

    def test_context_transport_preserves_execute_intent_but_not_timestamps(self):
        value,_=self.fixture('linux/amd64');source=value.root.parent/'context';source.mkdir()
        executable=source/'run';executable.write_text('owned executable\n');executable.chmod(0o711)
        (source/'data').write_text('owned data\n');archive=value.root.parent/'context.tar'
        layout.archive(source,archive);restored=layout.extract(archive,value.root.parent/'context-restored',layout_only=False)
        self.assertEqual((restored/'run').stat().st_mode&0o777,0o755)
        self.assertEqual((restored/'data').stat().st_mode&0o777,0o644)
        second=value.root.parent/'second.tar';layout.archive(source,second)
        self.assertEqual(archive.read_bytes(),second.read_bytes())

    def test_omitted_or_changed_platform_digest_refuses_before_parent_acceptance(self):
        value,a=self.fixture('linux/amd64')
        for layouts,digests in [({'linux/amd64':value.root},{'linux/amd64':a}),
            ({'linux/amd64':value.root,'linux/arm64':value.root},{'linux/amd64':a,'linux/arm64':'sha256:'+'f'*64})]:
            with self.assertRaises(ValueError):layout.merge(layouts,value.root.parent/'refused',
                repository='bijux/bijux-std',source_revision='a'*40,version='0.1.0',expected_digests=digests)

    def test_alias_escape_duplicate_special_and_foreign_layout_members_refuse(self):
        value,_=self.fixture('linux/amd64')
        cases=[('../escape',tarfile.REGTYPE),('/absolute',tarfile.REGTYPE),('link',tarfile.SYMTYPE),
               ('link',tarfile.LNKTYPE),('pipe',tarfile.FIFOTYPE),('manifest.json',tarfile.REGTYPE)]
        for index,(name,kind) in enumerate(cases):
            archive=value.root.parent/('bad-'+str(index)+'.tar')
            with tarfile.open(archive,'w') as stream:
                item=tarfile.TarInfo(name);item.type=kind
                if kind==tarfile.REGTYPE:item.size=2;stream.addfile(item,io.BytesIO(b'{}'))
                else:stream.addfile(item)
            with self.subTest(name=name,kind=kind),self.assertRaises(ValueError):
                layout.extract(archive,value.root.parent/('refused-'+str(index)))

    def test_existing_transport_outputs_are_never_replaced(self):
        value,_=self.fixture('linux/amd64');archive=value.root.parent/'existing.tar';archive.write_bytes(b'prior evidence')
        with self.assertRaises(ValueError):layout.archive(value.root,archive)
        self.assertEqual(archive.read_bytes(),b'prior evidence')
        with self.assertRaises(ValueError):layout.extract(archive,value.root)
