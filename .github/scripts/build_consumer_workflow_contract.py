#!/usr/bin/env python3
"""Generate the public data contract from source-owned inventories."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '.github/scripts'))
from workflow_execution.schema import PUBLICATION_ENTRYPOINTS


def build():
    return {
        'schema': 1,
        'workflow_inventory': json.loads((ROOT / '.github/standards/workflow-inventory.json').read_text()),
        'component_catalogue': json.loads((ROOT / 'shared/bijux-checks/components.json').read_text()),
        'publication_workflows': sorted(PUBLICATION_ENTRYPOINTS),
        'publication_rules': {
            'modes': ['canonical', 'manual-only'], 'controllers': ['iac'],
            'documentation_refs': ['canonical', 'main-only'],
            'controller_requires_mode': 'manual-only', 'main_only_requires_mode': 'manual-only',
        },
    }


if __name__ == '__main__':
    destination = ROOT / 'shared/bijux-checks/consumer/workflow-contract.json'
    destination.write_text(json.dumps(build(), indent=2) + '\n')
