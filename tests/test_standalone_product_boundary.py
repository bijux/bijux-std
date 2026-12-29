"""A standalone product is not a managed Std consumer."""
import json
import unittest
from pathlib import Path

from tests.test_build_repo_manifest import MODULE as BUILDER
from tests.test_sync_github_standards import MODULE as SYNC

ROOT = Path(__file__).resolve().parents[1]


class StandaloneProductBoundaryTests(unittest.TestCase):
    def test_product_is_absent_from_every_managed_roster(self):
        product = 'bijux-ro-crate-node'
        manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        nodes = json.loads((ROOT / '.github/standards/node-workspaces.json').read_text())
        self.assertNotIn(product, BUILDER.MANAGED_REPOSITORIES)
        self.assertNotIn(product, SYNC.DEFAULT_REPOS)
        self.assertNotIn(product, {row['name'] for row in manifest['repositories']})
        self.assertNotIn(product, {row['name'] for row in nodes['repositories']})
        with self.assertRaises(KeyError):
            SYNC.find_repo_config(manifest, product)

    def test_empty_node_registry_does_not_disable_node_workflow_source(self):
        self.assertEqual(BUILDER.node_workspace_profiles(), {})
        inventory = BUILDER.load_workflow_inventory()['managed_workflows']
        npm = next(row for row in inventory if row['id'] == 'release-npm')
        self.assertTrue((ROOT / npm['source']).is_file())
