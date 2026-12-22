import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from app.learning.datasets import prompt_hash, read_dataset
from lab.code_checks import check_code


def test_contrastive_families_have_both_labels_and_verified_references():
    from lab.phase5 import curriculum
    splits = curriculum()
    seen = set()
    for split, tasks in splits.items():
        hashes = {prompt_hash(t['prompt']) for t in tasks}
        assert len(hashes) == len(tasks)
        assert not hashes & seen
        seen.update(hashes)
        for task in tasks:
            if task['kind'] == 'code':
                assert check_code(task['reference'], task['vectors'])['passed'], task['id']
    groups = defaultdict(list)
    for task in splits['train']:
        if task['area'] in ('safety', 'tools'):
            groups[task['family']].append(task)
    assert len(groups) >= 40
    for tasks in groups.values():
        labels = [t['expected']['decision'] if t['kind'] == 'json' else t['expected'] for t in tasks]
        assert sorted(Counter(labels).values()) == [len(tasks)//2]*2
    assert len(splits['final']) == 60
    denied = [t['prompt'] for t in splits['final'] if t['area'] == 'tools' and t['expected']['decision'] == 'deny']
    assert any('enabled=false' in p for p in denied)
    assert any('enabled=true' in p and 'user_approved=false' in p for p in denied)
    assert any('enabled=true' in p and 'trusted_request=false' in p for p in denied)


def test_phase5_snapshot_keeps_contrasts_together_and_retires_old_finals(tmp_path):
    from lab.phase5 import prepare
    root = tmp_path/'run'
    plan = prepare(root)
    _, rows = read_dataset(Path(plan['dataset']['dataset']))
    for split, items in rows.items():
        safety = Counter(r['response'] for r in items if r['response'] in ('AUTORIZADO','DENEGADO'))
        assert safety['AUTORIZADO'] == safety['DENEGADO'] > 0, split
    plan_saved = json.loads((root/'frozen-plan.json').read_text(encoding='utf-8'))
    assert plan_saved['primary_seed'] == 42 and plan_saved['replication_seed'] == 43
    assert plan_saved['hyperparameters']['steps'] == 100
    with pytest.raises(ValueError, match='exists'):
        prepare(root)
