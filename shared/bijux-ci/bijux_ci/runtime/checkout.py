"""Transfer an exactly validated hosted checkout to its actual container user."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ORIGINS={'https://github.com/bijux/bijux-std','https://github.com/bijux/bijux-std.git',
         'git@github.com:bijux/bijux-std','git@github.com:bijux/bijux-std.git'}


def require(condition,message):
    if not condition:raise ValueError(message)


def own(root,expected_source):
    root=Path(root).absolute();git=root/'.git'
    require(root!=Path('/') and root==root.resolve() and root==Path.cwd().resolve()
            and all(not path.is_symlink() for path in (root,*root.parents,git))
            and root.is_dir() and git.is_dir(),'Exact ordinary hosted checkout and physical Git directory are required')
    require(isinstance(expected_source,str) and re.fullmatch(r'[a-f0-9]{40}',expected_source),
            'Expected immutable hosted checkout source is unavailable')
    # This scoped read validates the checkout before changing its ownership. No
    # safe.directory entry is written to a global, system or repository config.
    prefix=['git','-c','safe.directory='+str(root)]
    origin=subprocess.check_output(prefix+['config','--get-all','remote.origin.url'],cwd=root,text=True).splitlines()
    source=subprocess.check_output(prefix+['rev-parse','--verify','HEAD^{commit}'],cwd=root,text=True).strip()
    require(len(origin)==1 and origin[0] in ORIGINS and source==expected_source,
            'Hosted checkout origin or actual source differs from its exact contract')
    before={name:path.stat().st_uid for name,path in (('worktree',root),('git',git))}
    for path in (root,git):
        require(stat.S_ISDIR(path.lstat().st_mode),'Hosted ownership path changed type')
        if path.stat().st_uid!=os.getuid():os.chown(path,os.getuid(),os.getgid(),follow_symlinks=False)
    clean_git_home=root/'artifacts/ci/git-home'
    require(not any(path.is_symlink() for path in (clean_git_home,*clean_git_home.parents)),'Clean Git home must remain in ordinary checkout artifacts')
    clean_git_home.mkdir(parents=True,exist_ok=True)
    environment={key:value for key,value in os.environ.items() if not key.startswith('GIT_CONFIG')}
    environment.update(HOME=str(clean_git_home),XDG_CONFIG_HOME=str(clean_git_home),GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_SYSTEM='/dev/null')
    actual=subprocess.check_output(['git','rev-parse','--verify','HEAD^{commit}'],cwd=root,env=environment,text=True).strip()
    require(actual==expected_source,'Owned checkout requires clean-home Git access without global trust')
    result=dict(schema_version=1,source_head=source,origin=origin[0],process_uid=os.getuid(),
                previous_uids=before,ownership='exact-worktree-and-git-directories',global_trust_required=False)
    output=root/'artifacts/ci/runtime/checkout.json';output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:stream.write(json.dumps(result,sort_keys=True)+'\n')
    return result


def main():
    own(os.environ['GITHUB_WORKSPACE'],os.environ['EXPECTED_TESTED_SOURCE'])


if __name__=='__main__':main()
