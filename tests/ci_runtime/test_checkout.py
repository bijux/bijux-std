"""Exact checkout ownership survives independent HOME/config isolation."""
import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch,call
from contextlib import chdir
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
CHECKOUT=importlib.import_module('bijux_ci.runtime.checkout')

class HostedCheckoutTests(unittest.TestCase):
    def fixture(self,root):
        subprocess.run(['git','init','--quiet',str(root)],check=True)
        subprocess.run(['git','-C',str(root),'remote','add','origin','https://github.com/bijux/bijux-std'],check=True)
        (root/'source.txt').write_text('source\n')
        subprocess.run(['git','-C',str(root),'add','source.txt'],check=True)
        subprocess.run(['git','-C',str(root),'-c','user.name=Bijux tests','-c','user.email=tests@example.invalid','-c','commit.gpgsign=false','commit','--quiet','-m','test(ci): define hosted checkout'],check=True)
        return subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()

    def test_owned_checkout_reads_exact_source_with_no_global_or_system_trust(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory);source=self.fixture(root)
            with chdir(root):result=CHECKOUT.own(root,source)
            self.assertEqual(result['source_head'],source);self.assertFalse(result['global_trust_required'])
            self.assertEqual(Path(result['home_path']).stat().st_uid,os.getuid())
            self.assertTrue(Path(result['home_path']).is_relative_to(root/'artifacts'))
            config=(root/'.git/config').read_text();self.assertNotIn('safe.directory',config)
            self.assertFalse((root/'artifacts/ci/git-home/.gitconfig').exists())

    def test_wrong_source_foreign_or_ambiguous_origin_and_path_alias_refuse(self):
        for mutation in ('source','origin','ambiguous','alias'):
            with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
                root=Path(directory);source=self.fixture(root)
                if mutation=='source':source='a'*40
                elif mutation=='origin':subprocess.run(['git','-C',str(root),'remote','set-url','origin','https://github.com/other/source'],check=True)
                elif mutation=='ambiguous':subprocess.run(['git','-C',str(root),'config','--add','remote.origin.url','https://github.com/other/source'],check=True)
                else:
                    alias=root/'alias';alias.symlink_to(root,target_is_directory=True);root=alias
                with chdir(root),self.subTest(mutation=mutation),self.assertRaises(ValueError):CHECKOUT.own(root,source)


    def test_foreign_uid_handoff_changes_only_the_two_validated_directory_owners(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory);source=self.fixture(root);native_stat=Path.stat
            def foreign(path,*args,**kwargs):
                value=native_stat(path,*args,**kwargs)
                if path in {root,root/'.git'}:
                    fields=list(value);fields[4]=os.getuid()+1;return os.stat_result(fields)
                return value
            with chdir(root),patch.object(Path,'stat',foreign),patch.object(CHECKOUT.os,'chown') as chown:
                CHECKOUT.own(root,source)
            self.assertEqual(chown.call_args_list,[call(root,os.getuid(),os.getgid(),follow_symlinks=False),call(root/'.git',os.getuid(),os.getgid(),follow_symlinks=False)])


    def test_ambient_redirection_cannot_substitute_a_matching_source_and_origin(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            base=Path(directory);root=base/'source';root.mkdir();source=self.fixture(root)
            other=base/'other';subprocess.run(['git','clone','--quiet','--local',str(root),str(other)],check=True)
            subprocess.run(['git','-C',str(other),'remote','set-url','origin','https://github.com/bijux/bijux-std'],check=True)
            for key,value in {'GIT_DIR':str(other/'.git'),'GIT_WORK_TREE':str(other),'GIT_COMMON_DIR':str(other/'.git'),
                              'GIT_OBJECT_DIRECTORY':str(other/'.git/objects'),'GIT_INDEX_FILE':str(other/'.git/index')}.items():
                with chdir(root),patch.dict(os.environ,{key:value}),self.subTest(key=key),self.assertRaises(ValueError):CHECKOUT.own(root,source)


    def test_platform_environment_receives_owned_home_and_validated_source_selector(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            root=Path(directory);source=self.fixture(root);output=root/'environment.txt';output.touch()
            with chdir(root),patch.dict(os.environ,GITHUB_WORKSPACE=str(root),EXPECTED_TESTED_SOURCE=source,GITHUB_ENV=str(output)):
                CHECKOUT.main()
            self.assertEqual(output.read_text().splitlines(),['HOME='+str(root/'artifacts/ci/home'),'BIJUX_STD_REPO='+str(root)])
