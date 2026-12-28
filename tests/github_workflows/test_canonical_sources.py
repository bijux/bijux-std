from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from .policy_fixtures import MODULE, source_fixture, byte_tree


class CanonicalSourceCaptureTests(unittest.TestCase):
    def test_documentation_roster_uses_current_selected_source_after_package_load(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            path = root / '.github/scripts/workflow_execution/docs_routing.py'
            original = path.read_text()
            changed = original.replace('"bijux-core", "bijux-atlas",', '"bijux-core",', 1)
            self.assertNotEqual(original, changed)
            path.write_text(changed)
            before = byte_tree(root)
            with self.assertRaisesRegex(ValueError, 'roster'):
                owned.capture_sources(root)
            self.assertEqual(byte_tree(root), before)

    def test_consistent_selected_rosters_are_captured_after_package_load(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            for relative in ('.github/scripts/build_repo_manifest.py', '.github/scripts/sync_github_standards.py'):
                path = root / relative
                original = path.read_text()
                changed = original.replace('    "bijux-atlas",\n', '', 1)
                self.assertNotEqual(original, changed)
                path.write_text(changed)
            path = root / '.github/scripts/workflow_execution/docs_routing.py'
            path.write_text(path.read_text().replace('"bijux-core", "bijux-atlas",', '"bijux-core",', 1))
            path = root / '.github/standards/repo-config.manifest.json'
            value = json.loads(path.read_text())
            value['repositories'] = [entry for entry in value['repositories'] if entry['name'] != 'bijux-atlas']
            path.write_text(json.dumps(value))
            before = byte_tree(root)
            capture = owned.capture_sources(root)
            record = json.loads(capture['.github/standards/workflow-sources/source-manifest.json'])
            for name in ('generation', 'governance', 'synchronization', 'documentation'):
                self.assertNotIn('bijux-atlas', record['repository_rosters'][name])
            self.assertEqual(capture, owned.capture_sources(root))
            self.assertEqual(byte_tree(root), before)

    def test_actual_finite_capture_repeats_without_writes(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            before = byte_tree(root)
            actual = owned.capture_sources(root)
            self.assertEqual(actual, owned.capture_sources(root))
            self.assertEqual(before, byte_tree(root))
            manifest = json.loads(actual['.github/standards/workflow-sources/source-manifest.json'])
            self.assertIn('.github/scripts/workflow_execution/verification.py', manifest['inputs'])
            self.assertIn('.github/scripts/check_workflow_projection.py', manifest['inputs'])
            self.assertIn('.github/standards/repo-config.manifest.json', manifest['inputs'])
            self.assertEqual(actual['.github/standards/workflow-sources/bijux-std.yml'],
                             (root / '.github/standards/workflow-sources/bijux-std.yml').read_bytes())
            self.assertNotEqual(actual['.github/standards/workflow-sources/bijux-std.yml'],
                                (root / '.github/workflows/bijux-std.yml').read_bytes())
            self.assertIn('.github/workflows/producer-signing.yml', manifest['inputs'])
            self.assertIn('.github/workflows/review-decision.yml', manifest['inputs'])
            self.assertNotIn('.github/workflows/bijux-std.yml', manifest['inputs'])
            owned.validate_source_snapshots(root)

    def test_stale_or_missing_snapshot_refuses_without_repair(self):
        for variant in ['base', 'manifest', 'missing']:
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as workspace:
                root, owned = source_fixture(workspace)
                path = root / '.github/standards/workflow-sources/bijux-std.yml'
                if variant == 'manifest':
                    path = root / '.github/standards/workflow-sources/source-manifest.json'
                if variant == 'missing':
                    path.unlink()
                else:
                    path.write_bytes(path.read_bytes() + b'\n')
                before = byte_tree(root)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    owned.validate_source_snapshots(root)
                self.assertEqual(before, byte_tree(root))

    def test_changed_canonical_input_cannot_reuse_old_snapshots(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            path = root / '.github/scripts/check_pinned_actions.py'
            path.write_bytes(path.read_bytes() + b'\n# changed owning input\n')
            with self.assertRaisesRegex(ValueError, 'stale canonical source snapshot'):
                owned.validate_source_snapshots(root)

    def test_runtime_wrapper_cannot_replace_authored_standard_source(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            canonical = root / '.github/standards/workflow-sources/bijux-std.yml'
            original = canonical.read_bytes()
            runtime = root / '.github/workflows/bijux-std.yml'
            runtime.write_bytes(original + b'\n# altered runtime projection\n')
            captured = owned.capture_sources(root)
            self.assertEqual(captured['.github/standards/workflow-sources/bijux-std.yml'], original)
            manifest = json.loads(captured['.github/standards/workflow-sources/source-manifest.json'])
            self.assertIn('.github/standards/workflow-sources/bijux-std.yml', manifest['inputs'])
            self.assertNotIn('.github/workflows/bijux-std.yml', manifest['inputs'])
            self.assertEqual(canonical.read_bytes(), original)

    def test_canonical_workflow_change_requires_fresh_source_manifest(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            canonical = root / '.github/standards/workflow-sources/bijux-std.yml'
            canonical.write_bytes(canonical.read_bytes() + b'\n# changed canonical workflow\n')
            with self.assertRaisesRegex(ValueError, 'stale canonical source snapshot'):
                owned.validate_source_snapshots(root)

    def test_inventory_divergence_refuses_capture(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            path = root / '.github/standards/workflow-inventory.json'
            content = json.loads(path.read_text());content['managed_workflows'].pop()
            path.write_text(json.dumps(content))
            with self.assertRaisesRegex(ValueError, 'inventory differs'):
                owned.capture_sources(root)

    def test_symlink_and_unbounded_source_refuse(self):
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            (root / 'owned').write_text('source')
            (root / 'alias').symlink_to(root / 'owned')
            for relative in ['../owned', '/owned', 'alias']:
                with self.subTest(relative=relative), self.assertRaises(ValueError):
                    MODULE.canonical_sources.read_owned(root, relative)

    def test_source_identity_records_modes_consumer_provenance_and_roster_exclusions(self):
        with tempfile.TemporaryDirectory() as workspace:
            root, owned = source_fixture(workspace)
            record = json.loads(owned.capture_sources(root)['.github/standards/workflow-sources/source-manifest.json'])
            path = '.github/scripts/check_pinned_actions.py'
            self.assertEqual(record['input_structure'][path], {'type': 'regular', 'executable': bool((root / path).stat().st_mode & 0o111)})
            rosters = record['repository_rosters']
            self.assertEqual(rosters['generation'], rosters['governance'])
            self.assertEqual(set(rosters['generation']) - set(rosters['synchronization']), {'bijux-std'})
            self.assertEqual(set(rosters['generation']) - set(rosters['documentation']), {'bijux-ontology', 'bijux-ro-crate-node'})
            self.assertEqual(record['consumer_pin_provenance']['bijux-masterclass']['role'],
                             'captured-consumer-state-not-current-authority')
            original = (root / path).read_bytes()
            (root / path).chmod(0o644 if record['input_structure'][path]['executable'] else 0o755)
            self.assertEqual((root / path).read_bytes(), original)
            with self.assertRaisesRegex(ValueError, 'stale canonical source snapshot'):
                owned.validate_source_snapshots(root)

    def test_generation_sync_and_governance_roster_disagreements_refuse_capture(self):
        for owner in ('generation', 'synchronization', 'governance'):
            with self.subTest(owner=owner), tempfile.TemporaryDirectory() as workspace:
                root, owned = source_fixture(workspace)
                if owner == 'generation':
                    path = root / '.github/scripts/build_repo_manifest.py'
                    path.write_text(path.read_text().replace('    "bijux-ontology",\n', '', 1))
                elif owner == 'synchronization':
                    path = root / '.github/scripts/sync_github_standards.py'
                    path.write_text(path.read_text().replace('DEFAULT_REPOS = [', 'DEFAULT_REPOS = ["bijux-atlas",', 1))
                else:
                    path = root / '.github/standards/repo-config.manifest.json'
                    value = json.loads(path.read_text())
                    value['repositories'].pop()
                    path.write_text(json.dumps(value))
                before = byte_tree(root)
                with self.assertRaisesRegex(ValueError, 'roster'):
                    owned.capture_sources(root)
                self.assertEqual(byte_tree(root), before)


if __name__ == '__main__':
    unittest.main()
