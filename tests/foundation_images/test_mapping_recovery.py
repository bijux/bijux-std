"""A recorded image and a fresh repair signer have separate source identities."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'shared/bijux-checks'))
sys.path.insert(0, str(ROOT / 'shared/bijux-gh/scripts'))
from foundation_image import contracts, mapping_recovery as recovery
from tests.foundation_images.test_contracts import candidate


def inputs():
    return {'operation': 'repair-mapping', 'accepted_commit': recovery.IMAGE_SOURCE,
        'release_tag': 'v0.1.0', 'candidate_run': '52480822619', 'candidate_attempt': '1',
        'image_digest': recovery.IMAGE_DIGEST, 'candidate_evidence_sha256': recovery.CANDIDATE_SHA256,
        'platform_manifests_json': json.dumps(recovery.PLATFORM_MANIFESTS)}


class MappingRecoveryContractTests(unittest.TestCase):
    def setUp(self):
        self.request = contracts.inputs(inputs(), 'bijux/bijux-std', signer_revision='c' * 40)

    def test_exact_eight_inputs_bind_image_and_independently_supplied_signer(self):
        identity = contracts.request_identity(self.request)
        self.assertEqual(set(identity['inputs']), set(contracts.FIELDS))
        self.assertEqual(self.request['source_revision'], recovery.IMAGE_SOURCE)
        self.assertEqual(self.request['signer_revision'], 'c' * 40)
        second = contracts.inputs(inputs(), 'bijux/bijux-std', signer_revision='d' * 40)
        self.assertNotEqual(contracts.request_sha256(second), contracts.request_sha256(self.request))
        self.assertEqual(identity['inputs'], contracts.request_identity(second)['inputs'])

    def test_missing_or_mutable_signer_and_ordinary_operation_context_refuse(self):
        for signer in (None, 'main', 'c' * 12):
            with self.subTest(signer=signer), self.assertRaises(ValueError):
                contracts.inputs(inputs(), 'bijux/bijux-std', signer_revision=signer)
        with self.assertRaises(ValueError):
            contracts.inputs(candidate(), 'bijux/bijux-std', signer_revision='c' * 40)

    def test_another_image_candidate_namespace_or_version_cannot_borrow_repair(self):
        for field, value in [('accepted_commit', 'a' * 40), ('release_tag', 'v0.2.0'),
                             ('candidate_run', '7'), ('image_digest', 'sha256:' + 'f' * 64),
                             ('candidate_evidence_sha256', 'f' * 64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                contracts.inputs({**inputs(), field: value}, 'bijux/bijux-std', signer_revision='c' * 40)
        with self.assertRaises(ValueError):
            contracts.inputs(inputs(), 'bijux/bijux-iac', signer_revision='c' * 40)

    def test_recorded_promotion_is_data_only_and_retains_its_original_publisher(self):
        known = recovery.recorded(self.request)
        self.assertFalse(known['provider_authenticated']); self.assertFalse(known['writer_grants'])
        self.assertEqual(known['original_publisher']['run_id'], 52502302334)
        self.assertEqual(known['original_publisher']['source_revision'], recovery.IMAGE_SOURCE)
        self.assertEqual(known['original_request']['operation'], 'promote')
        self.assertNotIn('signer_revision', known['original_request'])
        contracts.request_identity(known['original_request'])

    def test_live_report_is_exact_request_bound_without_copy_authority(self):
        known = recovery.recorded(self.request)
        report = {key: known[key] for key in ('original_publisher', 'original_claim_sha256',
            'original_promotion_receipt_sha256', 'mapping_sha256', 'image_source_revision',
            'signer_source_revision', 'image_digest')}
        report.update(schema_version=1, status='verified', request_sha256=contracts.request_sha256(self.request))
        self.assertEqual(recovery.verify_report(report, self.request), report)
        for key, value in [('signer_source_revision', 'd' * 40), ('request_sha256', 'f' * 64),
                           ('writer_grants', True), ('schema_version', True)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                recovery.verify_report({**report, key: value}, self.request)

    def test_fresh_signer_uses_repair_code_source_while_image_source_stays_recorded(self):
        signer = recovery.signer(self.request, 123, 1)
        self.assertEqual(signer['source_revision'], 'c' * 40)
        self.assertEqual(signer['revision'], 'c' * 40)
        self.assertEqual(self.request['source_revision'], recovery.IMAGE_SOURCE)
        self.assertEqual(recovery.code_request(self.request)['source_revision'], 'c' * 40)


if __name__ == '__main__':
    unittest.main()
