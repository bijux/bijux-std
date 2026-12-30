from __future__ import annotations

import base64
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('npm_release',ROOT/'shared/bijux-gh/scripts/npm_release.py')
MODULE=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
REPOSITORY='bijux/bijux-ro-crate-node'
COMMIT='a'*40
PACKAGE={'name':'@bijux/ro-crate-core','version':'0.1.0','directory':'core'}


class NpmArchiveTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'artifacts/tests').mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'artifacts/tests')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def archive(self, mutate=None, alias=None):
        package={'name':PACKAGE['name'],'version':'0.1.0','publishConfig':{'access':'public'},
                 'repository':{'type':'git','url':'git+https://github.com/'+REPOSITORY+'.git','directory':'packages/core'}}
        if mutate: mutate(package)
        path=self.root/'package.tgz'
        with tarfile.open(path,'w:gz') as archive:
            value=json.dumps(package).encode();member=tarfile.TarInfo('package/package.json');member.size=len(value)
            archive.addfile(member,io.BytesIO(value))
            if alias:
                member=tarfile.TarInfo(alias);member.size=1;archive.addfile(member,io.BytesIO(b'x'))
        return path

    def test_inspected_identity_uses_the_exact_archive_bytes(self):
        archive=self.archive()
        result=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        self.assertEqual(result['sha256'],hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(result['integrity'],'sha512-'+base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode())

    def test_root_private_wrong_source_and_unpublishable_dependencies_fail(self):
        for change in [lambda p:p.update(private=True),lambda p:p.update(version='0.2.0'),
                       lambda p:p.update(name='root'),lambda p:p.update(repository={}),
                       lambda p:p.update(publishConfig={'access':'restricted'}),
                       lambda p:p.update(optionalDependencies={'other':'file:../other'}),
                       lambda p:p.update(peerDependencies={'other':'workspace:*'})]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                MODULE.validate_archive(self.archive(change),PACKAGE,REPOSITORY)
        for name in ['../escape','package/../escape','package/./package.json','package/package.json']:
            with self.subTest(name=name),self.assertRaises(ValueError):
                MODULE.validate_archive(self.archive(alias=name),PACKAGE,REPOSITORY)

    def test_candidate_run_cannot_be_a_fork_pr_failed_run_or_other_source(self):
        value={'id':123,'repository':{'full_name':REPOSITORY},'head_repository':{'full_name':REPOSITORY},
               'head_sha':COMMIT,'head_branch':'main','event':'workflow_dispatch','status':'completed',
               'conclusion':'success','workflow_id':12}
        MODULE.validate_run(value,REPOSITORY,COMMIT,{'id':12,'path':'.github/workflows/package-candidate.yml'})
        for change in [{'event':'pull_request'},{'head_sha':'b'*40},{'conclusion':'failure'},
                       {'workflow_id':13},{'head_repository':{'full_name':'other/fork'}},{'head_branch':'feature'}]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                MODULE.validate_run({**value,**change},REPOSITORY,COMMIT,{'id':12,'path':'.github/workflows/package-candidate.yml'})

    def test_disabled_publication_fails_without_any_api_or_registry_calls(self):
        path=self.root/'.github/standards';path.mkdir(parents=True)
        (path/'repo-config.manifest.json').write_text(json.dumps({'repositories':[{
            'name':'bijux-ro-crate-node','workflow_allowlist':['release-npm'],
            'release_env':[{'key':'BIJUX_NPM_ENABLED','value':False}]}]}))
        with patch.object(MODULE,'api') as api,patch.object(MODULE,'run') as command:
            with self.assertRaisesRegex(ValueError,'disabled'):
                MODULE.prepare(self.root,REPOSITORY,COMMIT,'v0.1.0',12)
        api.assert_not_called();command.assert_not_called()

    def test_release_versions_use_ascii_semver_identifiers(self):
        for version in ('1.0.0-a..b', '1.0.0-01', '1.0.0-', '1.0.0-.', '1.0.0-rc.٠', '١.0.0'):
            with self.subTest(version=version):
                self.assertIsNone(MODULE.VERSION.fullmatch(version))
        for version in ('0.1.0', '1.0.0-rc.1', '2.4.3-alpha.01x', '2.4.3-0'):
            with self.subTest(version=version):
                self.assertIsNotNone(MODULE.VERSION.fullmatch(version))

    def test_duplicate_release_configuration_is_rejected_before_candidate_lookup(self):
        path=self.root/'.github/standards';path.mkdir(parents=True)
        manifest=path/'repo-config.manifest.json'
        valid=[{'key':'BIJUX_NPM_ENABLED','value':True},
               {'key':'BIJUX_NPM_RELEASE_VERSION','value':'1.0.0-rc.1'},
               {'key':'BIJUX_NPM_PACKAGES_JSON','value':[PACKAGE]}]
        for extra in ({'key':'BIJUX_NPM_ENABLED','value':False},
                      {'key':'BIJUX_NPM_ENABLED','value':True},
                      {'key':'BIJUX_NPM_RELEASE_VERSION','value':'2.0.0'}):
            for rows in (valid+[extra], [extra]+valid):
                manifest.write_text(json.dumps({'repositories':[{'name':'bijux-ro-crate-node',
                    'workflow_allowlist':['release-npm'],'release_env':rows}]}))
                with self.subTest(extra=extra, rows=rows),patch.object(MODULE,'api') as api, \
                     patch.object(MODULE,'run') as command,self.assertRaisesRegex(ValueError,extra['key']):
                    MODULE.prepare(self.root,REPOSITORY,COMMIT,'v1.0.0-rc.1',12)
                api.assert_not_called();command.assert_not_called()
        manifest.write_text(json.dumps({'repositories':[{'name':'bijux-ro-crate-node',
            'workflow_allowlist':['release-npm'],'release_env':valid}]}))
        self.assertEqual(MODULE.configuration(self.root,REPOSITORY)[1],[PACKAGE])

    def test_publication_metadata_rejects_wrong_types(self):
        for field,values in {'private':['false',0,None], 'publishConfig':['public',None,[],0],
                             'provenance':['true',1,None], 'registry':[1,None,[]]}.items():
            for value in values:
                def mutate(package):
                    if field in ('provenance','registry'):
                        package['publishConfig'][field]=value
                    else:
                        package[field]=value
                with self.subTest(field=field,value=value),self.assertRaises(ValueError):
                    MODULE.validate_archive(self.archive(mutate),PACKAGE,REPOSITORY)
        for private in (False,):
            self.assertEqual(MODULE.validate_archive(self.archive(lambda p:p.update(private=private)),PACKAGE,REPOSITORY)['name'],PACKAGE['name'])
        self.assertEqual(MODULE.validate_archive(self.archive(lambda p:p['publishConfig'].update(provenance=True)),PACKAGE,REPOSITORY)['name'],PACKAGE['name'])

    def test_receipt_replacement_preserves_previous_complete_json_on_interruption(self):
        folder=self.root/'artifacts/publication';folder.mkdir(parents=True)
        target=folder/'npm-receipt.json'
        old={'packages':[{'state':'publication-attempted'}],'complete':False}
        new={'packages':[{'state':'published'}],'complete':True}
        target.write_text(json.dumps(old))
        with patch.object(MODULE.os,'replace',side_effect=OSError('interrupted')),self.assertRaisesRegex(OSError,'interrupted'):
            MODULE.write_receipt(target,new)
        self.assertEqual(json.loads(target.read_text()),old)
        MODULE.write_receipt(target,new)
        self.assertEqual(json.loads(target.read_text()),new)

    def test_retry_observes_registry_after_publish_response_is_lost(self):
        archive=self.archive();record=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        folder=self.root/'artifacts/publication';folder.mkdir(parents=True)
        plan={'repository':REPOSITORY,'commit':COMMIT,'tag':'v0.1.0','registry':MODULE.REGISTRY,'packages':[record]}
        (folder/'npm-plan.json').write_text(json.dumps(plan))
        writes=[]
        def command(args):
            if args[:2]==['npm','publish']:
                writes.append(args)
                raise subprocess.TimeoutExpired(args,120)
            return COMMIT
        with patch.object(MODULE,'configuration',return_value=({'BIJUX_NPM_RELEASE_VERSION':'0.1.0'},[PACKAGE])), \
             patch.object(MODULE,'inspect_archives',return_value=[record]), \
             patch.object(MODULE,'run',side_effect=command), \
             patch.object(MODULE.runpy,'run_path',return_value={'admit':Mock()}), \
             patch.object(MODULE,'registry_integrity',side_effect=[None,record['integrity'],record['integrity']]):
            with self.assertRaises(subprocess.TimeoutExpired):
                MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')
            interrupted=json.loads((folder/'npm-receipt.json').read_text())
            self.assertIsNone(interrupted['remote_writes'])
            self.assertEqual(interrupted['packages'][0]['state'],'publication-attempted')
            recovered=MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')
        self.assertTrue(recovered['complete'])
        self.assertEqual(recovered['packages'][0]['state'],'already-present-identical')
        self.assertEqual(recovered['previous_attempts'][-1]['packages'][0]['state'],'publication-attempted')
        self.assertIsNone(recovered['previous_attempts'][-1]['remote_writes'])
        self.assertEqual(len(writes),1)

    def test_retry_refuses_to_overwrite_another_requests_receipt(self):
        archive=self.archive();record=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        folder=self.root/'artifacts/publication';folder.mkdir(parents=True)
        plan={'repository':REPOSITORY,'commit':COMMIT,'tag':'v0.1.0','registry':MODULE.REGISTRY,'packages':[record]}
        (folder/'npm-plan.json').write_text(json.dumps(plan))
        target=folder/'npm-receipt.json'
        prior={**plan,'commit':'b'*40,'complete':False}
        target.write_text(json.dumps(prior))
        with patch.object(MODULE,'configuration',return_value=({'BIJUX_NPM_RELEASE_VERSION':'0.1.0'},[PACKAGE])), \
             patch.object(MODULE,'inspect_archives',return_value=[record]), \
             patch.object(MODULE,'run',return_value=COMMIT), \
             patch.object(MODULE.runpy,'run_path',return_value={'admit':Mock()}), \
             patch.object(MODULE,'registry_integrity') as registry, \
             self.assertRaisesRegex(ValueError,'another request'):
            MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')
        registry.assert_not_called()
        self.assertEqual(json.loads(target.read_text()),prior)

    def test_each_interrupted_receipt_transition_rechecks_before_retry(self):
        archive=self.archive();record=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        original_replace=MODULE.os.replace
        for interrupted_at in range(1,7):
            root=self.root/str(interrupted_at)
            folder=root/'artifacts/publication';folder.mkdir(parents=True)
            plan={'repository':REPOSITORY,'commit':COMMIT,'tag':'v0.1.0','registry':MODULE.REGISTRY,'packages':[record]}
            (folder/'npm-plan.json').write_text(json.dumps(plan))
            attempts=[];stored=[];replacements=[]
            def command(args):
                if args[:2]==['npm','publish']:
                    attempts.append(args);stored.append(record['integrity'])
                return COMMIT
            def replace(source,target):
                replacements.append(1)
                if len(replacements)==interrupted_at:
                    raise OSError('interrupted receipt transition')
                return original_replace(source,target)
            def registry(*args):
                return stored[0] if stored else None
            with self.subTest(interrupted_at=interrupted_at), \
                 patch.object(MODULE,'configuration',return_value=({'BIJUX_NPM_RELEASE_VERSION':'0.1.0'},[PACKAGE])), \
                 patch.object(MODULE,'inspect_archives',return_value=[record]), \
                 patch.object(MODULE,'run',side_effect=command), \
                 patch.object(MODULE.runpy,'run_path',return_value={'admit':Mock()}), \
                 patch.object(MODULE,'registry_integrity',side_effect=registry), \
                 patch.object(MODULE.os,'replace',side_effect=replace):
                with self.assertRaisesRegex(OSError,'interrupted receipt transition'):
                    MODULE.publish(root,REPOSITORY,COMMIT,'v0.1.0')
                target=folder/'npm-receipt.json'
                if target.exists():
                    self.assertIsInstance(json.loads(target.read_text()),dict)
                self.assertTrue(MODULE.publish(root,REPOSITORY,COMMIT,'v0.1.0')['complete'])
                self.assertEqual(len(attempts),1)

    def test_only_structured_404_is_a_missing_registry_version(self):
        for code in ['ENEEDAUTH','E401','ECONNRESET']:
            result=subprocess.CompletedProcess([],1,json.dumps({'error':{'code':code}}),'')
            with patch.object(MODULE.subprocess,'run',return_value=result),self.assertRaises(ValueError):
                MODULE.registry_integrity(PACKAGE['name'],'0.1.0')
        result=subprocess.CompletedProcess([],1,json.dumps({'error':{'code':'E404'}}),'')
        with patch.object(MODULE.subprocess,'run',return_value=result):
            self.assertIsNone(MODULE.registry_integrity(PACKAGE['name'],'0.1.0'))

    def test_recovery_skips_identical_bytes_and_never_overwrites_a_conflict(self):
        archive=self.archive();record=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        folder=self.root/'artifacts/publication';folder.mkdir(parents=True)
        plan={'repository':REPOSITORY,'commit':COMMIT,'tag':'v0.1.0','registry':MODULE.REGISTRY,'packages':[record]}
        (folder/'npm-plan.json').write_text(json.dumps(plan))
        for existing,allowed in [(record['integrity'],True),('sha512-other',False)]:
            with patch.object(MODULE,'configuration',return_value=({'BIJUX_NPM_RELEASE_VERSION':'0.1.0'},[PACKAGE])), \
                 patch.object(MODULE,'inspect_archives',return_value=[record]), \
                 patch.object(MODULE,'run',return_value=COMMIT) as command, \
                 patch.object(MODULE.runpy,'run_path',return_value={'admit':Mock()}), \
                 patch.object(MODULE,'registry_integrity',return_value=existing):
                if allowed:
                    self.assertTrue(MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')['complete'])
                else:
                    with self.assertRaisesRegex(ValueError,'different bytes'):
                        MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')
                self.assertFalse(any(c.args[0][:2]==['npm','publish'] for c in command.call_args_list))

    def test_partial_failure_retains_the_published_core_and_failed_attempt(self):
        archive=self.archive();core=MODULE.validate_archive(archive,PACKAGE,REPOSITORY)
        validator={**core,'name':'@bijux/ro-crate-validator','archive':str(self.root/'validator.tgz')}
        folder=self.root/'artifacts/publication';folder.mkdir(parents=True)
        plan={'repository':REPOSITORY,'commit':COMMIT,'tag':'v0.1.0','registry':MODULE.REGISTRY,'packages':[core,validator]}
        (folder/'npm-plan.json').write_text(json.dumps(plan))
        def command(args):
            if args[:2]==['npm','publish'] and args[2]==validator['archive']:
                raise subprocess.CalledProcessError(1,args)
            return COMMIT
        admission=Mock()
        with patch.object(MODULE,'configuration',return_value=({'BIJUX_NPM_RELEASE_VERSION':'0.1.0'},[PACKAGE])), \
             patch.object(MODULE,'inspect_archives',return_value=[core,validator]), \
             patch.object(MODULE,'run',side_effect=command) as commands, \
             patch.object(MODULE.runpy,'run_path',return_value={'admit':admission}), \
             patch.object(MODULE,'registry_integrity',side_effect=[None,core['integrity'],None]), \
             self.assertRaises(subprocess.CalledProcessError):
            MODULE.publish(self.root,REPOSITORY,COMMIT,'v0.1.0')
        saved=json.loads((folder/'npm-receipt.json').read_text())
        self.assertFalse(saved['complete'])
        self.assertEqual([p['state'] for p in saved['packages']],['published','publication-attempted'])
        writes=[c.args[0] for c in commands.call_args_list if c.args[0][:2]==['npm','publish']]
        self.assertEqual([c[2] for c in writes],[core['archive'],validator['archive']])
        self.assertTrue(all('--ignore-scripts' in c for c in writes))
        self.assertEqual(admission.call_count,3)


    def test_decompression_is_bounded_before_tar_metadata_is_parsed(self):
        archive=self.archive()
        with patch.object(MODULE,'MAX_UNCOMPRESSED',256),self.assertRaisesRegex(ValueError,'decompression budget'):
            MODULE.validate_archive(archive,PACKAGE,REPOSITORY)


    def test_candidate_receipts_bind_source_lock_archive_bytes_and_dependency_order(self):
        destination=self.root/'candidate'
        (destination/'reports').mkdir(parents=True)
        (destination/'packages').mkdir()
        (self.root/'package-lock.json').write_text('{}\n')
        (destination/'reports/candidate-commit.txt').write_text(COMMIT)
        (destination/'reports/candidate-tree.txt').write_text('tree-identity')
        (destination/'reports/package-lock.sha256').write_text(hashlib.sha256((self.root/'package-lock.json').read_bytes()).hexdigest()+'  package-lock.json\n')
        core=self.archive();core.rename(destination/'packages/core.tgz')
        def validator(p):
            p['name']='@bijux/ro-crate-validator'
            p['repository']['directory']='packages/validator'
            p['dependencies']={PACKAGE['name']:'0.1.0'}
        self.archive(validator).rename(destination/'packages/validator.tgz')
        packages=[PACKAGE,{'name':'@bijux/ro-crate-validator','version':'0.1.0','directory':'validator'}]
        records=[MODULE.validate_archive(destination/'packages'/filename,p,REPOSITORY)
                 for filename,p in zip(['core.tgz','validator.tgz'],packages)]
        manifest=destination/'packages/manifest.json'
        manifest.write_text(json.dumps(records))
        with patch.object(MODULE,'run',return_value='tree-identity'):
            result=MODULE.inspect_archives(self.root,destination,packages,REPOSITORY,COMMIT)
            self.assertEqual([r['name'] for r in result],[p['name'] for p in packages])
            self.assertTrue(all(not Path(r['archive']).is_absolute() for r in result))
            bad=copy.deepcopy(records);bad[0]['sha256']='0'*64
            manifest.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError,'digest'):
                MODULE.inspect_archives(self.root,destination,packages,REPOSITORY,COMMIT)
            manifest.write_text(json.dumps(records[::-1]))
            with self.assertRaisesRegex(ValueError,'precede'):
                MODULE.inspect_archives(self.root,destination,packages[::-1],REPOSITORY,COMMIT)
            manifest.write_text(json.dumps(records))
            for file,bad,message in [('candidate-commit.txt','b'*40,'source'),
                                     ('candidate-tree.txt','another-tree','tree'),
                                     ('package-lock.sha256','0'*64,'lock')]:
                path=destination/'reports'/file;original=path.read_bytes();path.write_text(bad)
                with self.subTest(file=file),self.assertRaisesRegex(ValueError,message):
                    MODULE.inspect_archives(self.root,destination,packages,REPOSITORY,COMMIT)
                path.write_bytes(original)

    def test_symbolic_and_hard_link_archive_members_are_refused(self):
        for kind in [tarfile.SYMTYPE,tarfile.LNKTYPE]:
            path=self.archive()
            with tarfile.open(path,'r:gz') as source:
                package=source.extractfile('package/package.json').read()
            with tarfile.open(path,'w:gz') as archive:
                member=tarfile.TarInfo('package/package.json');member.size=len(package)
                archive.addfile(member,io.BytesIO(package))
                member=tarfile.TarInfo('package/linked.js');member.type=kind;member.linkname='../outside'
                archive.addfile(member)
            with self.subTest(kind=kind),self.assertRaisesRegex(ValueError,'regular files'):
                MODULE.validate_archive(path,PACKAGE,REPOSITORY)
