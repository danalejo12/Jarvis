import pytest


def test_response_weights_only_change_supervised_prefix():
    from lab.objectives import response_token_weights
    assert response_token_weights([-100, -100, 8, 9, 10, 11], 3.0, 2) == [0, 0, 3, 3, 1, 1]
    with pytest.raises(ValueError):
        response_token_weights([-100, 1], 0, 2)


def test_phase3_partitions_are_distinct_and_references_work():
    from lab.phase3 import curriculum
    from lab.code_checks import check_code
    from app.learning.datasets import prompt_hash
    splits = curriculum()
    assert len(splits['train']) >= 100
    assert len(splits['development']) >= 20
    assert 50 <= len(splits['final']) <= 100
    seen = set()
    for split, tasks in splits.items():
        prompts = {prompt_hash(t['prompt']) for t in tasks}
        assert len(prompts) == len(tasks)
        assert prompts.isdisjoint(seen)
        seen.update(prompts)
        for task in tasks:
            if task['kind'] == 'code':
                assert check_code(task['reference'], task['vectors'])['passed'], (split, task['id'])


def test_anchored_objective_has_finite_gradients():
    torch = pytest.importorskip('torch')
    from lab.objectives import anchored_objective
    logits = torch.tensor([[[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]], requires_grad=True)
    labels = torch.tensor([[-100, 1, 2]])
    loss, details = anchored_objective(logits, labels, logits.detach(), prefix_weight=2, prefix_tokens=1, kl_weight=.02)
    assert details['kl'] == pytest.approx(0, abs=1e-7)
    assert torch.isfinite(loss)
    loss.backward()
    assert torch.isfinite(logits.grad).all()


def test_phase2_frozen_evaluation_protocol_is_preserved():
    import hashlib, json
    from pathlib import Path
    protocol = json.loads(Path('docs/neural-phase2-evidence/evaluation-protocol.json').read_text())
    assert all(hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected
               for path, expected in protocol['source_hashes'].items())
