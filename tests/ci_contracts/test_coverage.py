"""Compare partition reports with a separately supplied complete discovery."""
from pathlib import Path
import copy
import importlib
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]


def coverage():
    sys.path.insert(0, str(ROOT / 'shared/bijux-ci'))
    try:
        return importlib.import_module('bijux_ci.contracts.coverage')
    finally:
        sys.path.pop(0)


class IndependentCoverageTests(unittest.TestCase):
    def fixture(self):
        owner = coverage()
        identifiers = ['fixture.Cases.test_' + str(index) for index in range(24)]
        discovery = owner.discovery_record(identifiers, 'a' * 40)
        receipts = []
        for index in range(6):
            selected = [name for name in identifiers if owner.assigned_partition(name) == index]
            receipts.append(dict(schema_version=1, status='passed', source_head='a' * 40,
                partition_count=6, partition_index=index, layout_sha256=discovery['layout_sha256'], universe_ids=identifiers.copy(),
                universe_sha256=owner.universe_digest(identifiers), expected_ids=selected.copy(),
                executed_ids=selected.copy(), case_results=[dict(id=name, status='passed', duration_ns=0) for name in selected],
                **{key: [] for key in ('failures', 'errors', 'skips', 'expected_failures',
                                      'unexpected_successes', 'discovery_errors')}))
        return owner, discovery, receipts

    def test_independent_population_qualifies_exact_disjoint_union(self):
        owner, discovery, receipts = self.fixture()
        result = owner.verify_coverage(receipts, 'a' * 40, discovery=discovery)
        self.assertEqual(result['executed_cases'], 24)
        self.assertEqual(result['discovery'], discovery)

    def test_unanimous_omission_is_rejected(self):
        owner, discovery, receipts = self.fixture()
        missing = receipts[0]['universe_ids'][0]
        for receipt in receipts:
            receipt['universe_ids'].remove(missing)
            receipt['universe_sha256'] = owner.universe_digest(receipt['universe_ids'])
            for key in ('expected_ids', 'executed_ids'):
                receipt[key] = [name for name in receipt[key] if name != missing]
            receipt['case_results'] = [row for row in receipt['case_results'] if row['id'] != missing]
        self.assertIn(missing, discovery['universe_ids'])
        self.assertTrue(all(receipt['universe_sha256'] == owner.universe_digest(receipt['universe_ids'])
                            for receipt in receipts))
        with self.assertRaisesRegex(ValueError, 'universe'):
            owner.verify_coverage(receipts, 'a' * 40, discovery=discovery)

    def test_missing_stale_or_altered_discovery_never_qualifies(self):
        owner, discovery, receipts = self.fixture()
        altered = []
        for key, value in [('source_head', 'b' * 40), ('status', 'failed'),
                           ('layout_sha256', 'b' * 64), ('universe_sha256', 'b' * 64),
                           ('discovery_errors', ['missing owner']), ('universe_ids', [])]:
            row = copy.deepcopy(discovery); row[key] = value; altered.append(row)
        for row in [None, {}, *altered]:
            with self.subTest(discovery=row), self.assertRaises(ValueError):
                owner.verify_coverage(receipts, 'a' * 40, discovery=row)

    def test_missing_duplicate_and_nonpassing_partition_block(self):
        owner, discovery, receipts = self.fixture()
        for population in [receipts[:-1], receipts + [receipts[0]]]:
            with self.assertRaises(ValueError): owner.verify_coverage(population, 'a' * 40, discovery=discovery)
        for status in ('skipped', 'failed', 'error', 'cancelled'):
            population = copy.deepcopy(receipts)
            next(row for row in population if row['case_results'])['case_results'][0]['status'] = status
            with self.subTest(status=status), self.assertRaises(ValueError):
                owner.verify_coverage(population, 'a' * 40, discovery=discovery)
