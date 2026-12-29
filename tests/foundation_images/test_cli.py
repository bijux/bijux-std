"""The public workflow commands import and retain their exact source boundaries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'shared/bijux-checks'),str(ROOT/'shared/bijux-gh/scripts')]
from foundation_image import cli,contracts,controller,release,workflow


class ReleaseCommandTests(unittest.TestCase):
    def test_actual_cli_imports_and_advertises_all_source_owned_routes(self):
        result=subprocess.run([sys.executable,'-E','-s','-B',str(ROOT/'shared/bijux-gh/scripts/foundation_image/cli.py'),'--help'],
            cwd=ROOT,env={'PATH':os.environ['PATH']},capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr.decode())
        for name in ('prepare','build','assemble','signing-input','promotion-admission','promote','verify-release','publish-mapping'):
            self.assertIn(name.encode(),result.stdout)

    def test_actual_prepare_without_native_identity_blocks_before_transport(self):
        result=subprocess.run([sys.executable,'-E','-s','-B',str(ROOT/'shared/bijux-gh/scripts/foundation_image/cli.py'),'prepare'],
            cwd=ROOT,env={'PATH':os.environ['PATH']},capture_output=True,timeout=15)
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout)['status'],'blocked')
        self.assertIn('numeric identity',json.loads(result.stdout)['error'])

    def test_every_writer_command_receives_the_same_closed_live_guard_inputs(self):
        value=workflow.render()
        for job,stage,commands in [('promote','promotion',{'promote'}),
            ('release_origin','release-mapping',{'verify-release','publish-mapping'})]:
            expected=workflow.publication_environment(stage)
            steps=value['jobs'][job]['steps']
            self.assertEqual(steps[1]['env'],expected)
            for name in commands:
                matches=[step for step in steps if step.get('run')==workflow.CLI+name]
                self.assertEqual(len(matches),1)
                self.assertEqual(matches[0]['env'],expected)
        self.assertEqual(value['concurrency'],{'group':'foundation-publication-${{ github.repository }}','cancel-in-progress':False})

    def test_request_does_not_accept_an_unrelated_target_or_source(self):
        raw={name:'' for name in contracts.FIELDS}
        raw.update(operation='candidate',accepted_commit='a'*40,release_tag='v0.1.0')
        env={'GITHUB_REPOSITORY':'bijux/bijux-std','GITHUB_REPOSITORY_ID':'1212849789',
            'GITHUB_REPOSITORY_OWNER_ID':'222414480','GITHUB_EVENT_NAME':'workflow_dispatch',
            'GITHUB_REF':'refs/heads/main','GITHUB_SHA':'a'*40,'FOUNDATION_INPUTS_JSON':json.dumps(raw)}
        self.assertEqual(controller.request(env)['source_revision'],'a'*40)
        for key,value in [('GITHUB_SHA','b'*40),('GITHUB_REPOSITORY_ID','1223469411'),('GITHUB_REF','refs/heads/other')]:
            with self.subTest(key=key),self.assertRaises(ValueError):controller.request({**env,key:value})

    def test_repair_request_binds_current_signer_without_changing_image_source(self):
        from tests.foundation_images.test_mapping_recovery import inputs
        from foundation_image import mapping_recovery
        env={'GITHUB_REPOSITORY':'bijux/bijux-std','GITHUB_REPOSITORY_ID':'1212849789',
            'GITHUB_REPOSITORY_OWNER_ID':'222414480','GITHUB_EVENT_NAME':'workflow_dispatch',
            'GITHUB_REF':'refs/heads/main','GITHUB_SHA':'c'*40,'FOUNDATION_INPUTS_JSON':json.dumps(inputs())}
        request=controller.request(env)
        self.assertEqual(request['source_revision'],mapping_recovery.IMAGE_SOURCE)
        self.assertEqual(request['signer_revision'],'c'*40)
        self.assertEqual(controller.claim_purpose({'request':request,'stage':'release-mapping'}),'mapping-repair')
        with self.assertRaisesRegex(ValueError,'copy authority'):
            controller.claim_purpose({'request':request,'stage':'promotion'})
        with patch.object(release.registry,'Registry') as registry:
            with self.assertRaisesRegex(ValueError,'cannot execute an image copy'):
                release.promote(ROOT,ROOT/'shared',{},guarded={'request':request},session=None)
            registry.assert_not_called()

    def test_repair_never_runs_copy_job_and_retains_signed_bytes_after_publication_failure(self):
        value=workflow.render();job=value['jobs']['release_origin']
        self.assertIn("inputs.operation == 'repair-mapping'",job['if'])
        self.assertIn('!cancelled()',job['if'])
        self.assertNotIn('repair-mapping',value['jobs']['promote']['if'])
        read=[s for s in job['steps'] if s['name'].startswith('Read foundation-image-promotion-')][0]
        self.assertEqual(read['if'],"${{ inputs.operation == 'promote' }}")
        retained=job['steps'][-1]
        self.assertEqual(retained['if'],"${{ always() && steps.attest.outcome == 'success' }}")
        self.assertEqual(set(retained['with']['path'].splitlines()),{workflow.BASE+'/release/'+name for name in
            ('mapping.json','mapping.sigstore.json','source-inputs.json')})

    def test_claim_semantic_digest_is_distinct_from_physical_signed_file(self):
        claim={'request_sha256':'a'*64,'retained':'claim'}
        request={'owned':'request'}
        with patch.object(contracts,'request_sha256',return_value='a'*64),patch.object(controller,'reobserve') as read:
            import hashlib
            physical=hashlib.sha256(release.evidence.canonical(claim)).hexdigest()
            semantic=hashlib.sha256(release.evidence.canonical(claim).rstrip(b'\n')).hexdigest()
            read.return_value={'claim':claim,'claim_sha256':semantic}
            self.assertEqual(release.live_claim({'request':request},{},ROOT)['claim_sha256'],semantic)
            read.return_value={'claim':claim,'claim_sha256':physical}
            with self.assertRaises(ValueError):release.live_claim({'request':request},{},ROOT)

    def test_non_json_release_upload_output_does_not_invalidate_success(self):
        import tempfile
        owner=ROOT/'artifacts/foundation-images/cli-transport-controls';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            with patch.object(release.build,'run_bounded',return_value=(b'Uploaded asset\n',b'',0)) as run:
                self.assertIsNone(release.github_write({'gh':'/qualified/gh'},
                    {'GH_TOKEN':'explicit-read-write-job-token','GITHUB_TOKEN':'must-not-inherit','PATH':'/usr/bin'},
                    Path(directory),['release','upload','foundation-image-v0.1.0','mapping.json']))
                child=run.call_args.kwargs['env']
                self.assertEqual(child['GH_TOKEN'],'explicit-read-write-job-token')
                self.assertNotIn('GITHUB_TOKEN',child)
                self.assertEqual(child['GH_HOST'],'github.com')

    def test_native_candidate_context_supplies_only_omitted_empty_promotion_fields(self):
        observed={'operation':'candidate','accepted_commit':'a'*40,'release_tag':'v0.1.0'}
        env={'GITHUB_REPOSITORY':'bijux/bijux-std','GITHUB_REPOSITORY_ID':'1212849789',
            'GITHUB_REPOSITORY_OWNER_ID':'222414480','GITHUB_EVENT_NAME':'workflow_dispatch',
            'GITHUB_REF':'refs/heads/main','GITHUB_SHA':'a'*40,'FOUNDATION_INPUTS_JSON':json.dumps(observed)}
        full={**{name:'' for name in contracts.PROMOTION_FIELDS},**observed}
        self.assertEqual(controller.request(env),contracts.inputs(full,'bijux/bijux-std'))
        with self.assertRaises(ValueError):contracts.inputs(observed,'bijux/bijux-std')
        for change in ({'operation':'promote'},{'candidate_run':'1'},{'candidate_run':None},
                       {'candidate_run':False},{'extra':''},{'accepted_commit':''},{'release_tag':''}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                controller.request({**env,'FOUNDATION_INPUTS_JSON':json.dumps({**observed,**change})})

    def test_original_image_export_uses_its_committed_source_after_repair_code_changes(self):
        import tempfile
        from consumer import source
        from foundation_image import mapping_recovery
        owner=ROOT/'artifacts/foundation-images/source-comparison-controls';owner.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            exported=release.comparison_source(ROOT,mapping_recovery.IMAGE_SOURCE,Path(directory))
            source.verify_identity(exported,mapping_recovery.IMAGE_SOURCE)
            request=mapping_recovery.recorded(contracts.inputs(
                __import__('tests.foundation_images.test_mapping_recovery',fromlist=['inputs']).inputs(),
                'bijux/bijux-std',signer_revision='c'*40))['original_request']
            release.build.admit_source(exported,request)
            version,observe=release.source_observer(exported,exported/'shared',request,Path(directory),embedded_source=exported)
            self.assertEqual(version['version'],'0.1.0');self.assertTrue(callable(observe))

    def test_source_comparison_exports_real_canonical_git_without_mutating_checkout(self):
        import tempfile
        from consumer import source
        owner=ROOT/'artifacts/foundation-images/source-comparison-controls';owner.mkdir(parents=True,exist_ok=True)
        revision=controller.git(ROOT,'rev-parse','HEAD').decode().strip()
        before=controller.git(ROOT,'config','--null','--get-all','remote.origin.url')
        with tempfile.TemporaryDirectory(dir=owner) as directory:
            exported=release.comparison_source(ROOT,revision,Path(directory))
            source.verify_identity(exported,revision)
            self.assertEqual(source.git(exported,'config','--null','--get-all','remote.origin.url'),
                             (source.SOURCE_URL+'\0').encode())
            self.assertEqual(controller.git(ROOT,'config','--null','--get-all','remote.origin.url'),before)
