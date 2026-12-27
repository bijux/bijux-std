from pathlib import Path
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class GitLabPipelineTests(unittest.TestCase):
    def module(self):
        path = ROOT / "shared/bijux-gitlab/pipeline.py"
        self.assertTrue(path.is_file(), "GitLab pipeline composer is required")
        spec = importlib.util.spec_from_file_location("bijux_gitlab_pipeline", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_preserves_complete_physical_browser_and_frontend_inventory(self):
        module = self.module()
        jobs = module.job_contracts(ROOT)
        browsers = [name for name, value in jobs.items() if value["operation"] == "browser"]
        self.assertEqual(len(browsers), 54)
        self.assertIn("std / navigation reader-history / webkit", browsers)
        self.assertEqual(sum(v["frontend"] for v in jobs.values()), 74)
        self.assertEqual(len(jobs), 84)
        self.assertEqual(jobs["std / diagram dependency qualification"]["operation"], "diagram-dependency")
        self.assertEqual(jobs["std / diagram dependency qualification"]["image"], module.PLAYWRIGHT_IMAGE)
        self.assertEqual(jobs["std / navigation fixtures"]["image"], module.PLAYWRIGHT_IMAGE)
        self.assertEqual(jobs["std / navigation reader-history / webkit"]["image"], module.PLAYWRIGHT_IMAGE)

    def test_six_fresh_contract_partitions_are_distinct_mandatory_physical_owners(self):
        module = self.module()
        contracts = module.job_contracts(ROOT)
        names = ['std / contracts'] + [f'std / contracts / partition {index}' for index in range(2, 7)]
        self.assertEqual({name: row['args'] for name, row in contracts.items() if row['operation'] == 'contracts'},
                         {name: [index] for index, name in enumerate(names)})
        pipeline = module.compose(ROOT)
        for name in names:
            with self.subTest(owner=name):
                self.assertNotIn('allow_failure', pipeline[name])
                self.assertEqual(pipeline[name]['stage'], 'validation')
                self.assertEqual(pipeline[name]['needs'], [])
                self.assertNotIn('dependencies', pipeline[name])
                self.assertEqual(pipeline[name]['artifacts']['paths'], ['artifacts/gitlab/jobs/$CI_JOB_ID/'])
        self.assertNotIn('needs', pipeline['std / report'])

    def test_only_plan_independent_jobs_can_bypass_planning(self):
        module = self.module()
        pipeline = module.compose(ROOT)
        contracts = module.job_contracts(ROOT)
        self.assertEqual({name for name, contract in contracts.items()
                          if pipeline[name].get('needs') == []},
                         {name for name, contract in contracts.items()
                          if contract['operation'] in {'standard', 'contracts', 'policy'}})
        self.assertEqual(pipeline['std / navigation fixtures']['needs'], ['std / input plan'])
        self.assertEqual(pipeline['std / navigation reader-history / webkit']['needs'],
                         ['std / navigation fixtures'])
        self.assertNotIn('needs', pipeline['std / navigation'])
        self.assertNotIn('needs', pipeline['std / report'])

    def test_pipeline_uses_canonical_guard_and_has_no_mirror_writer(self):
        pipeline = self.module().compose(ROOT)
        first = pipeline["workflow"]["rules"][0]
        self.assertEqual(first["when"], "never")
        self.assertIn('88948041', first["if"])
        self.assertIn('bijux-oss/bijux-std', first["if"])
        for name, job in pipeline.items():
            if not isinstance(job, dict) or "script" not in job:
                continue
            self.assertNotIn("allow_failure", job)
            self.assertNotIn("git push", "\n".join(job["script"]))
            self.assertNotIn("GH_TOKEN", json.dumps(job))
        self.assertNotIn("needs", pipeline["std / report"])
        self.assertEqual(pipeline["std / report"]["dependencies"], [])

    def test_runtime_pins_and_artifact_retention_are_explicit(self):
        module = self.module()
        pipeline = module.compose(ROOT)
        self.assertEqual(module.NODE_VERSION, "24.21.0")
        self.assertEqual(module.UV_VERSION, "0.11.17")
        self.assertEqual(pipeline["std / standard"]["image"], "ruby:3.3.12-bookworm")
        self.assertEqual(pipeline["std / contracts"]["image"], "ruby:3.3.12-bookworm")
        self.assertIn("python3-yaml", " ".join(pipeline["std / contracts"]["before_script"]))
        self.assertEqual(pipeline["std / report"]["artifacts"]["expire_in"], "1 year")
        self.assertEqual(pipeline["std / navigation fixtures"]["artifacts"]["expire_in"], "14 days")

    def test_generated_include_reproduces_the_committed_configuration(self):
        module = self.module()
        target = ROOT / "shared/bijux-gitlab/ci/standards.yml"
        self.assertTrue(target.is_file(), "Generated GitLab include is required")
        self.assertEqual(json.loads(target.read_text()), module.compose(ROOT))

    def test_frontend_jobs_use_the_verified_prepared_runtime_without_system_installs(self):
        module = self.module()
        pipeline = module.compose(ROOT)
        self.assertTrue(module.PLAYWRIGHT_IMAGE.startswith('registry.gitlab.com/bijux-oss/bijux-std/ci-runtime@sha256:'))
        for name, contract in module.job_contracts(ROOT).items():
            if contract['frontend']:
                self.assertEqual(pipeline[name]['before_script'], [])
                self.assertEqual(pipeline[name]['timeout'], '5 minutes' if contract['operation']=='renderer' else '3 minutes')

    def test_runtime_pin_rejects_changed_inputs_and_foreign_registry_or_builder(self):
        module = self.module()
        self.assertTrue(hasattr(module, 'runtime_image'), 'Runtime image pins must bind their verified recipe')
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            root = Path(directory)
            target = root / 'shared/bijux-gitlab/runtime'
            shutil.copytree(ROOT / 'shared/bijux-gitlab/runtime', target)
            lock = target / 'image.lock.json'
            original = json.loads(lock.read_text())
            self.assertEqual(module.runtime_image(root), module.PLAYWRIGHT_IMAGE)
            for changes in ({'image':'registry.example.invalid/other@sha256:' + 'a' * 64},
                            {'dockerfile_sha256':'a' * 64}, {'build_script_sha256':'b' * 64},
                            {'builder':{**original['builder'],'project_id':1}},
                            {'builder':{**original['builder'],'job_id':True}}):
                lock.write_text(json.dumps({**original, **changes}))
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    module.runtime_image(root)
            lock.write_text(json.dumps(original))
            (target / 'Dockerfile').write_text((target / 'Dockerfile').read_text() + '\n# changed recipe\n')
            with self.assertRaises(ValueError): module.runtime_image(root)

    def test_gitlab_package_is_governed_and_explicitly_selected(self):
        resolver = ROOT / "shared/bijux-checks/scripts/resolve-shared-directories.sh"
        config = ROOT / "shared/bijux-checks/bijux-std-checks.yml"
        def selected(*args):
            return subprocess.check_output([str(resolver), *args, str(config)] if args == ("--all",)
                else [str(resolver), "--select", str(config), *args], text=True).splitlines()
        self.assertIn("shared/bijux-gitlab", selected("--all"))
        self.assertIn("shared/bijux-gitlab", selected("gitlab"))
        self.assertNotIn("shared/bijux-gitlab", selected("common"))
