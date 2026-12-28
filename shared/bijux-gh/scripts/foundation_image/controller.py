"""Read the independently installed IaC controller claim before image writes."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import build, contracts, evidence, layout, proof_tools, provider

CONTROLLER='bijux/bijux-iac'
SOURCE_URL='https://github.com/'+CONTROLLER+'.git'


def require(condition,message):
    if not condition:raise ValueError(message)


def git(directory,*arguments):
    environment={key:value for key,value in os.environ.items() if key in {'PATH','LANG','LC_ALL'}}
    environment.update(HOME=str(directory),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT='0',GIT_NO_REPLACE_OBJECTS='1',GIT_OPTIONAL_LOCKS='0')
    command=['git','-c','safe.directory='+str(directory),'-c','core.hooksPath='+os.devnull,
             '-c','core.fsmonitor=false','-c','protocol.ext.allow=never','-c','protocol.file.allow=never',
             '-C',str(directory),*arguments]
    result=subprocess.run(command,env=environment,stdin=subprocess.DEVNULL,capture_output=True,timeout=180)
    require(result.returncode==0 and len(result.stdout)<=8*1024*1024,
            'fixed public controller source operation failed; no alternate source selected')
    return result.stdout


def checkout(directory,repository,revision):
    """The caller first supplies its independently installed exact source policy."""
    contracts.profile(repository);contracts.revision(revision)
    directory=layout.fresh_directory(directory)
    git(directory,'init','--quiet');git(directory,'remote','add','origin','https://github.com/'+repository+'.git')
    git(directory,'fetch','--quiet','--depth','1','origin',revision)
    require(git(directory,'rev-parse','FETCH_HEAD').decode().strip()==revision,'controller fetch returned a different commit')
    git(directory,'checkout','--quiet','--detach',revision)
    require(git(directory,'rev-parse','HEAD').decode().strip()==revision
            and not git(directory,'status','--porcelain','--untracked-files=all'),
            'controller source is not an exact clean physical checkout')
    return directory


def request(environment):
    raw=environment.get('FOUNDATION_INPUTS_JSON','').encode()
    repository=environment.get('GITHUB_REPOSITORY','')
    identifier=environment.get('GITHUB_REPOSITORY_ID','')
    owner=environment.get('GITHUB_REPOSITORY_OWNER_ID','')
    require(re.fullmatch(r'[1-9][0-9]*',identifier) and re.fullmatch(r'[1-9][0-9]*',owner),
            'native foundation numeric identity is unavailable')
    owned=contracts.profile(repository,int(identifier),int(owner))
    normalized=contracts.inputs(evidence.decode(raw),repository,repository_id=owned['repository_id'])
    require(environment.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and environment.get('GITHUB_REF')=='refs/heads/main'
            and environment.get('GITHUB_SHA')==normalized['source_revision'],
            'image request must identify this actual manual main source')
    return normalized


def admission(root,shared_root,environment,output):
    """No private approval or durable lease is inferred from the App actor alone."""
    require(environment.get('FOUNDATION_PUBLICATION_ENABLED')=='true',
            'foundation image publication is not activated by IaC')
    normalized=request(environment)
    require(normalized['operation']=='promote','publisher admission cannot convert a candidate into a release')
    revision=environment.get('FOUNDATION_CONTROLLER_REVISION','');contracts.revision(revision)
    stage=environment.get('FOUNDATION_PUBLICATION_STAGE')
    require(stage in {'promotion','release-mapping'},'unsupported protected image operation stage')
    output=layout.fresh_directory(output)
    tools=proof_tools.prepare(output/'tools')
    # This exact source pin is an operator-installed policy input, never learned
    # from candidate metadata. The signed live claim then authenticates its actual
    # execution, target attempt, retained lease and complete source/action closure.
    api=provider.reader(shared_root,CONTROLLER,environment.get('GH_TOKEN',''))
    identity=api.request('');head=api.request('/commits/main')
    require(identity.get('full_name')==CONTROLLER and type(identity.get('id')) is int and identity['id']==1223469411
            and type(identity.get('owner',{}).get('id')) is int and identity['owner']['id']==contracts.OWNER_ID
            and identity.get('visibility')=='public' and head.get('sha')==revision
            and isinstance(head.get('parents'),list) and len(head['parents'])==2,
            'installed controller is not the current accepted public IaC merge')
    controller_source=checkout(output/'controller-source',CONTROLLER,revision)
    standard_revision=(controller_source/'.github/standards/bijux-std.sha').read_text().strip()
    contracts.revision(standard_revision)
    root=Path(root).absolute();shared_root=Path(shared_root).absolute()
    if (root/'shared')==shared_root:
        require(standard_revision==environment.get('GITHUB_SHA'),
                'controller accepted Std pin differs from this accepted executable source')
        standard_source=root
    else:
        require((root/'.github/standards/bijux-std.sha').read_text().strip()==standard_revision,
                'target and controller have different accepted shared Std revisions')
        standard_source=checkout(output/'standard-source','bijux/bijux-std',standard_revision)
    module=controller_source/'scripts/publication/github/claims.py'
    require(module.is_file() and not module.is_symlink(),
            'accepted controller lacks the supported foundation-image claim verifier')
    path=output/'request.json';path.write_bytes(evidence.canonical(normalized))
    run=environment.get('GITHUB_RUN_ID','');attempt=environment.get('GITHUB_RUN_ATTEMPT','')
    require(re.fullmatch(r'[1-9][0-9]*',run) and re.fullmatch(r'[1-9][0-9]*',attempt),
            'actual publisher run or attempt is unavailable')
    command=[sys.executable,'-E','-s','-B','-m','scripts.publication.github.claims',
             '--controller-revision',revision,'--publisher-run',run,'--publisher-attempt',attempt,
             '--standard-source',str(standard_source),'--request-json',str(path),
             '--artifacts',str(output/'claim-verification'),'--gh',tools['gh'],
             '--trusted-root',str(tools['trusted_root']),
             '--purpose','copy' if stage=='promotion' else 'release-receipt']
    environment_child={key:value for key,value in os.environ.items() if key in {'PATH','LANG','LC_ALL'}}
    environment_child.update(tools['environment'])
    environment_child.update({key:environment[key] for key in ('GITHUB_JOB','GITHUB_REPOSITORY','GITHUB_REPOSITORY_ID',
        'GITHUB_REPOSITORY_OWNER_ID','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','GITHUB_SHA','GITHUB_REF','GITHUB_EVENT_NAME',
        'GITHUB_ACTOR','GITHUB_ACTOR_ID','GITHUB_TRIGGERING_ACTOR') if key in environment})
    environment_child.update(GH_TOKEN=environment.get('GH_TOKEN',''),PYTHONDONTWRITEBYTECODE='1',HOME=str(output))
    # The source-owned CLI is the trusted reader, not an image workload. Only its
    # explicit read token is supplied; it has no private decision/custody files.
    stdout,stderr,status=build.run_bounded(command,cwd=controller_source,env=environment_child,timeout=300)
    (output/'claim-verifier.stdout').write_bytes(stdout)
    (output/'claim-verifier.stderr').write_bytes(stderr)
    require(status==0 and 0<len(stdout)<=contracts.MAX_EVIDENCE_BYTES,
            'live maintained controller claim verification is unavailable or failed; no image write admitted')
    verified=evidence.decode(stdout)
    require(verified.get('status')=='verified' and verified.get('request_sha256')==contracts.request_sha256(normalized)
            and verified.get('purpose')==('copy' if stage=='promotion' else 'release-receipt')
            and verified.get('controller_revision')==revision
            and type(verified.get('publisher_run_id')) is int and verified['publisher_run_id']==int(run)
            and type(verified.get('publisher_attempt')) is int and verified['publisher_attempt']==int(attempt),
            'controller claim verifier did not return the exact current request')
    require(api.request('/commits/main').get('sha')==revision
            and git(controller_source,'rev-parse','HEAD').decode().strip()==revision
            and not git(controller_source,'status','--porcelain','--untracked-files=no'),
            'controller source changed before publisher admission completed')
    receipt={'schema_version':1,'status':'verified','request':normalized,
             'controller_revision':revision,'standard_revision':standard_revision,
             'publisher_run_id':int(run),'publisher_attempt':int(attempt),'stage':stage,
             'claim':verified,'controller_source':str(controller_source),
             'standard_source':str(standard_source),'gh':tools['gh'],'trusted_root':str(tools['trusted_root']),
             'tool_environment':tools['environment']}
    (output/'admission.json').write_bytes(evidence.canonical(receipt))
    return receipt


def reobserve(receipt,environment,output):
    """Reexecute the independently pinned live reader; a saved receipt is no grant."""
    normalized=request(environment)
    require(evidence.equal(normalized,receipt['request'])
            and environment.get('FOUNDATION_CONTROLLER_REVISION')==receipt['controller_revision']
            and environment.get('FOUNDATION_PUBLICATION_ENABLED')=='true',
            'protected request or installed controller policy changed')
    source=Path(receipt['controller_source']);standard=Path(receipt['standard_source'])
    require(git(source,'rev-parse','HEAD').decode().strip()==receipt['controller_revision']
            and not git(source,'status','--porcelain','--untracked-files=all')
            and git(standard,'rev-parse','HEAD').decode().strip()==receipt['standard_revision']
            and not git(standard,'status','--porcelain','--untracked-files=all'),
            'accepted controller or standard source changed before live claim observation')
    output=layout.fresh_directory(output)
    path=output/'request.json';path.write_bytes(evidence.canonical(normalized))
    stage=environment.get('FOUNDATION_PUBLICATION_STAGE');purpose='copy' if stage=='promotion' else 'release-receipt'
    require(stage==receipt['stage'],'publisher operation stage changed')
    command=[sys.executable,'-E','-s','-B','-m','scripts.publication.github.claims',
        '--controller-revision',receipt['controller_revision'],'--publisher-run',str(receipt['publisher_run_id']),
        '--publisher-attempt',str(receipt['publisher_attempt']),'--standard-source',str(standard),
        '--request-json',str(path),'--artifacts',str(output/'verification'),'--gh',receipt['gh'],
        '--trusted-root',receipt['trusted_root'],'--purpose',purpose]
    child={key:environment[key] for key in ('LANG','LC_ALL','GITHUB_JOB','GITHUB_REPOSITORY','GITHUB_REPOSITORY_ID',
        'GITHUB_REPOSITORY_OWNER_ID','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','GITHUB_SHA','GITHUB_REF','GITHUB_EVENT_NAME',
        'GITHUB_ACTOR','GITHUB_ACTOR_ID','GITHUB_TRIGGERING_ACTOR') if key in environment}
    child.update(receipt['tool_environment'])
    child.update(GH_TOKEN=environment.get('GH_TOKEN',''),PYTHONDONTWRITEBYTECODE='1',HOME=str(output))
    raw,error,status=build.run_bounded(command,cwd=source,env=child,timeout=300)
    (output/'stdout.json').write_bytes(raw);(output/'stderr').write_bytes(error)
    require(status==0 and 0<len(raw)<=contracts.MAX_EVIDENCE_BYTES,'fresh signed controller claim is unavailable; no retry admitted')
    verified=evidence.decode(raw)
    require(verified.get('status')=='verified' and verified.get('request_sha256')==contracts.request_sha256(normalized)
            and verified.get('purpose')==purpose and verified.get('controller_revision')==receipt['controller_revision']
            and type(verified.get('publisher_run_id')) is int and verified['publisher_run_id']==receipt['publisher_run_id']
            and type(verified.get('publisher_attempt')) is int and verified['publisher_attempt']==receipt['publisher_attempt'],
            'fresh controller claim differs from this exact publisher invocation')
    api=provider.reader(Path(standard)/'shared',CONTROLLER,environment.get('GH_TOKEN',''))
    require(api.request('/commits/main').get('sha')==receipt['controller_revision'],
            'controller accepted source changed during live claim verification')
    return verified
