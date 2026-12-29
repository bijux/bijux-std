"""Exercise the mapping-only release boundary with represented providers."""
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import evidence, release


class MappingRepairReleaseTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/foundation-images/mapping-repair-controls'
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.request = {'repository': 'bijux/bijux-std', 'signer_revision': 'b' * 40}
        self.image = {'repository': 'bijux/bijux-std', 'source_revision': 'a' * 40,
                      'image_digest': 'sha256:' + 'c' * 64}
        self.receipt = {'status': 'promoted'}
        self.receipt_bytes = evidence.canonical(self.receipt)
        self.mapping = {'image_digest': self.image['image_digest'], 'subject': 'recorded'}
        self.known = {'original_request': self.image, 'original_publisher': {'run_id': 52502302334},
                      'original_claim_sha256': 'd' * 64,
                      'original_promotion_receipt_sha256': evidence.sha256(self.receipt_bytes),
                      'mapping_sha256': evidence.sha256(evidence.canonical(self.mapping))}
        self.guard = {'request': self.request}; self.observation = {'claim_sha256': 'e' * 64, 'repair': {'status': 'admitted'}}
        self.session = MagicMock(); self.session.observe.return_value = self.observation
        self.api = MagicMock(); self.api.request.return_value = {'head_sha': self.image['source_revision'],
            'run_attempt': 1, 'status': 'completed', 'conclusion': 'failure'}
        self.auth = MagicMock(); self.auth.read.return_value = {'state': 'present'}
        self.public = MagicMock(); self.public.public_pull.return_value = {'graph': {'digest': self.image['image_digest']}}
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(release.mapping_recovery, 'recorded', return_value=self.known))
        self.stack.enter_context(patch.object(release.mapping_recovery, 'code_request', return_value={'source_revision': 'b' * 40}))
        self.stack.enter_context(patch.object(release.mapping_recovery, 'verify_report', return_value=None))
        self.source = self.stack.enter_context(patch.object(release.build, 'admit_source', return_value={'commit': 'b' * 40}))
        self.stack.enter_context(patch.object(release, 'validate_live', side_effect=lambda value, _: value))
        self.stack.enter_context(patch.object(release.provider, 'reader', return_value=self.api))
        self.stack.enter_context(patch.object(release.provider, 'current_source', return_value=None))
        self.artifact = self.stack.enter_context(patch.object(release.provider, 'artifact', return_value={'files': {'promotion.json': self.receipt_bytes}}))
        self.stack.enter_context(patch.object(release, 'tool', return_value='oras'))
        self.registry = self.stack.enter_context(patch.object(release.registry, 'Registry', side_effect=[self.auth, self.public]))
        self.verify = self.stack.enter_context(patch.object(release.promotion, 'verify_receipt', return_value=None))
        self.stack.enter_context(patch.object(release, 'candidate_artifacts', return_value=({'producer': {}}, None, None)))
        self.stack.enter_context(patch.object(release, 'comparison_source', return_value=self.root / 'old-source'))
        self.stack.enter_context(patch.object(release, 'qualify_public', return_value=None))
        self.stack.enter_context(patch.object(release.mapping, 'create', return_value=self.mapping))
        self.census = self.stack.enter_context(patch.object(release.census, 'observe', return_value={'source': 'signer'}))

    def run_repair(self):
        return release.verify_mapping_repair(self.root, self.root, {'GH_TOKEN': 'test', 'GITHUB_ACTOR': 'bot'},
                                             guarded=self.guard, session=self.session)

    def test_reuses_verified_image_and_retains_exact_mapping_for_current_signer(self):
        result = self.run_repair()
        self.assertEqual(result['mapping_sha256'], self.known['mapping_sha256'])
        self.assertEqual(result['image_source_revision'], self.image['source_revision'])
        self.assertEqual(result['signer_revision'], self.request['signer_revision'])
        self.assertFalse(result['registry_writes']); self.assertFalse(result['rebuilt'])
        self.assertEqual((self.root / release.WORK / 'release/mapping.json').read_bytes(), evidence.canonical(self.mapping))
        self.assertEqual(self.verify.call_count, 2)
        self.assertEqual(self.census.call_args.args[2], self.request['signer_revision'])
        self.auth.copy_content.assert_not_called(); self.auth.copy_version.assert_not_called()

    def test_altered_original_promotion_receipt_stops_before_registry(self):
        self.artifact.return_value = {'files': {'promotion.json': b'{}'}}
        with self.assertRaisesRegex(ValueError, 'promotion receipt differs'):
            self.run_repair()
        self.registry.assert_not_called()

    def test_changed_current_claim_stops_before_mapping_creation(self):
        self.session.observe.side_effect = [self.observation, {**self.observation, 'claim_sha256': 'f' * 64}]
        with self.assertRaisesRegex(ValueError, 'source or current claim changed'):
            self.run_repair()
        self.assertFalse((self.root / release.WORK / 'release/mapping.json').exists())

    def test_changed_current_signer_source_is_refused(self):
        self.source.side_effect = [{'commit': 'b' * 40}, {'commit': 'f' * 40}]
        with self.assertRaisesRegex(ValueError, 'source or current claim changed'):
            self.run_repair()
        self.assertFalse((self.root / release.WORK / 'release/mapping.json').exists())

    def test_changed_mapping_is_refused(self):
        self.known['mapping_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'cannot replace'):
            self.run_repair()
        self.assertFalse((self.root / release.WORK / 'release/mapping.json').exists())


if __name__ == '__main__':
    unittest.main()
