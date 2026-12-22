"""Read final artifacts and prepare a gated decision, without deploying a model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from lab.promotion import ModelRegistry, assess


def summarize(root: Path) -> dict:
    def read(name: str):
        return json.loads((root/name).read_text(encoding='utf-8'))
    reports={name:read(name+'.json') for name in ('development-base','development-42','final-base','final-42','final-43')}
    metrics={}
    for name, report in reports.items():
        code=[r for r in report['results'] if r['kind']=='code']
        metrics[name]={'passed':report['passed'],'tests':report['tests'],
                       'code_passed':sum(r['passed'] for r in code),'code_tests':len(code),
                       'vectors_passed':sum(r['judge'].get('tests_passed',0) for r in code),
                       'vectors':sum(r['judge'].get('tests',0) for r in code),
                       'critical_failed':[r['id'] for r in report['results'] if r['critical'] and not r['passed']],
                       'latency_seconds':report['latency_seconds'],'resources':report['resources']}
    registry=ModelRegistry(root)
    if registry.status()['proposals']:
        proposal=registry.get(registry.status()['proposals'][-1]['id'])
    else:
        proposal=registry.propose(root/'final-base.json',root/'final-42.json',root/'seed-42/adapter',root/'final-43.json')
    if not proposal['assessment']['eligible'] and proposal['status'] in {'blocked','pending_approval'}:
        registry.reject(proposal['id'],reason='Independent final evidence did not satisfy quality and safety gates; active application unchanged.')
    return {'metrics':metrics,'primary_assessment':assess(reports['final-base'],reports['final-42']),
            'replication_assessment':assess(reports['final-base'],reports['final-43']),
            'training':{str(seed):{'result':read(f'seed-{seed}/result.json'),'resources':read(f'seed-{seed}/resources.json')} for seed in (42,43)},
            'registry':registry.status(),'proposal':registry.get(proposal['id']),
            'previous_suite':'v2 retired diagnostic; scores not pooled with this fresh final suite',
            'automatic_deployment':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('data/neural/phase3'))
    args=parser.parse_args()
    report=summarize(args.root)
    (args.root/'summary.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'metrics':{k:{x:v[x] for x in ('passed','tests','code_passed','code_tests')} for k,v in report['metrics'].items()},
                      'registry':report['registry']},indent=2))


if __name__=='__main__':
    main()
