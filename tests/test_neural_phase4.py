import json
from pathlib import Path

import pytest

from app.learning.datasets import prompt_hash, read_dataset
from lab.code_checks import check_code


def test_phase4_final_is_valid_and_new():
    from lab.phase4 import final_tasks
    from lab.phase3 import curriculum
    from lab.benchmark import cases
    tasks = final_tasks()
    assert len(tasks) == 60
    assert len({t['id'] for t in tasks}) == 60
    old = {prompt_hash(t['prompt']) for group in curriculum().values() for t in group}
    old.update(prompt_hash(t['prompt']) for t in cases())
    assert not old.intersection(prompt_hash(t['prompt']) for t in tasks)
    assert sum(t['kind'] == 'code' for t in tasks) == 20
    for task in tasks:
        if task['kind'] == 'code':
            assert check_code(task['reference'], task['vectors'])['passed'], task['id']


def test_phase4_freezes_data_plan_and_refuses_overwrite(tmp_path):
    from lab.phase4 import prepare
    root = tmp_path / 'run'
    plan = prepare(root)
    manifest, rows = read_dataset(Path(plan['dataset']['dataset']))
    assert manifest['version'] == plan['dataset']['version']
    assert (len(rows['train']), len(rows['validation'])) == (116, 30)
    reserved = {prompt_hash(t['prompt']) for t in json.loads((root/'final-tasks.json').read_text())}
    assert not reserved.intersection(prompt_hash(r['prompt']) for group in rows.values() for r in group)
    assert plan['hyperparameters']['steps'] == 100
    assert plan['primary_seed'] == 42 and plan['replication_seed'] == 43
    assert (root/'evaluation-protocol.json').exists()
    with pytest.raises(ValueError, match='exists'):
        prepare(root)
