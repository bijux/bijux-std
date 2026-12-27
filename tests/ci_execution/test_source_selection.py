"""A validated Std checkout retains source selection under unrelated physical names."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.execution.environment import candidate_environment

class SourceSelectionTests(unittest.TestCase):
    def test_nonstandard_physical_checkout_imports_all_current_source_generators(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            checkout=Path(directory)/'qualified-source'
            subprocess.run(['git','clone','--quiet','--shared',str(ROOT),str(checkout)],check=True)
            subprocess.run(['git','-C',str(checkout),'remote','set-url','origin','https://github.com/bijux/bijux-std'],check=True)
            environment=candidate_environment(checkout,{**os.environ,'BIJUX_STD_REPO':'/untrusted/source','GH_TOKEN':'untrusted-read-token'})
            self.assertNotIn('GH_TOKEN',environment)
            code="""import importlib.util,json,os,sys
from pathlib import Path
root=Path.cwd();assert root.name!='bijux-std' and os.environ['BIJUX_STD_REPO']==str(root)
assert root.joinpath('.git').is_dir()
for name in ('test_build_repo_manifest','test_manifest_generation_inputs','test_repository_profiles','test_sync_github_standards'):
 path=root/'tests'/(name+'.py');spec=importlib.util.spec_from_file_location(name,path)
 module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
print(json.dumps({'status':'passed','modules':4}))
"""
            result=subprocess.run([sys.executable,'-B','-c',code],cwd=checkout,env=environment,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout),dict(status='passed',modules=4))
