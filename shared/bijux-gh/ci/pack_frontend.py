"""Retain existing complete browser-case validation as bounded data for the native report."""
from __future__ import annotations
import json
import base64
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'bijux-ci'))
from bijux_ci.reporting.browser import aggregate
from bijux_ci.contracts.discovery import require

ROOT=Path.cwd().resolve()


def load(path):
    require(path.is_file() and not any(parent.is_symlink() for parent in (path,*path.parents)) and path.stat().st_size<=16*1024*1024,'Bounded ordinary frontend evidence is required')
    return json.loads(path.read_bytes())


def main():
    artifacts=ROOT/'artifacts/bijux-docs'
    registry=load(ROOT/'tests/bijux-docs/execution/browser_partitions.json')
    suites={row['suite'] for rows in registry['groups'].values() for row in rows}
    paths={path.stem:path for path in (artifacts/'inventories').glob('*.json')}
    require(set(paths)==suites|{'persisted-reader-history'},'Complete independent browser and persisted inventory population is required')
    inventories=[load(paths[name]) for name in sorted(suites)]
    reports=[];junit={}
    for path in sorted((artifacts/'shards').rglob('qualification.json')):
        row=load(path);relative=row['junit']['path']
        require(isinstance(relative,str) and Path(relative).name==relative and relative not in {'.','..'},
                'JUnit evidence must be an ordinary file owned by its exact shard')
        source=path.parent/relative
        require(source.is_file() and not any(parent.is_symlink() for parent in (source,*source.parents))
                and source.stat().st_size<=16*1024*1024,'Actual shard JUnit bytes are missing or aliased')
        identity=source.relative_to(ROOT).as_posix();junit[identity]=source.read_bytes();row['junit']['path']=identity;reports.append(row)
    result=aggregate(inventories,reports,junit_bytes=lambda name:junit[name])
    navigation=load(artifacts/'navigation-qualification.json')
    require(navigation.get('status')=='passed' and navigation.get('source_identity')==result['source_identity'],
            'Source-owned navigation and renderer/control aggregate is unavailable')
    result['owned_controls']={key:value for key,value in navigation.items() if key not in {'source_identity','inputs'}}
    compact={'source_identity':result['source_identity'],
        'inventories':[{key:value for key,value in row.items() if key!='source_identity'} for row in inventories],
        'reports':[{key:value for key,value in row.items() if key!='source_identity'} for row in reports],
        'junit':{name:base64.b64encode(body).decode('ascii') for name,body in junit.items()}}
    output=ROOT/'artifacts/ci/frontend-coverage.json';output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:stream.write(json.dumps(result,indent=2)+'\n')
    with output.with_name('frontend-inputs.json').open('x') as stream:stream.write(json.dumps(compact,separators=(',',':'))+'\n')


if __name__=='__main__':main()
