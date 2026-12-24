import base64
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('diagram_qualification', ROOT / 'shared/bijux-docs/tooling/diagrams/verify_qualified.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DiagramQualificationIdentityTests(unittest.TestCase):
    def test_qualified_identity_and_mutations(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as tmp:
            root = Path(tmp)
            output = root / 'artifacts/website-security/dependencies'
            renderer = output / 'renderer'
            tool = root / 'shared/bijux-docs/tooling/diagrams'
            vendor = root / 'shared/bijux-docs/assets/javascripts/vendor'
            config = root / 'shared/bijux-docs/config/mkdocs-baseline.json'
            script = root / 'shared/bijux-docs/scripts/mermaid-init.js'
            for directory in (renderer, tool, vendor, config.parent, script.parent):
                directory.mkdir(parents=True, exist_ok=True)
            name = 'mermaid-11.17.2.min.js'
            bundle = b'qualified bundle'
            digest = hashlib.sha256(bundle).hexdigest()
            integrity = 'sha384-' + base64.b64encode(hashlib.sha384(bundle).digest()).decode()
            for filename, data in ((name, bundle), (name + '.LEGAL.txt', b'legal'), ('THIRD-PARTY-LICENSES.txt', b'licenses')):
                (renderer / filename).write_bytes(data)
                (vendor / filename).write_bytes(data)
            (tool / 'THIRD-PARTY-LICENSES.txt').write_bytes(b'licenses')
            provenance = json.dumps({'output': [{'name': name, 'sha256': digest, 'integrity': integrity}]})
            for path in (renderer / 'provenance.json', tool / 'provenance.json'):
                path.write_text(provenance)
            config.write_text(json.dumps({'diagram': {'sha256': digest}}))
            script.write_text(f'const integrity = "{integrity}";')
            names = ('flow', 'sequence', 'class', 'state', 'gantt', 'pie', 'math', 'html-label', 'executable-link', 'directive')
            receipt = {'passed': True, 'bundle_sha256': digest, 'startup': [{'engine': e} for e in ('chromium', 'firefox', 'webkit')], 'cases': [{'engine': e, 'name': name, 'passed': True} for e in ('chromium', 'firefox', 'webkit') for name in names]}
            (output / 'browser-corpus.json').write_text(json.dumps(receipt))
            module.verify(root)
            for path in (vendor / name, vendor / (name + '.LEGAL.txt'), tool / 'provenance.json', vendor / 'THIRD-PARTY-LICENSES.txt', config, script, output / 'browser-corpus.json'):
                with self.subTest(path=path):
                    original = path.read_bytes()
                    path.write_bytes(b'altered')
                    with self.assertRaises((ValueError, KeyError, json.JSONDecodeError)):
                        module.verify(root)
                    path.write_bytes(original)


if __name__ == '__main__':
    unittest.main()
