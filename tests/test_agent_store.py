from __future__ import annotations

from app.agent.store import TaskStore
from app.agent.task import Task, TaskStatus


def test_load_returns_none_for_unknown_task(tmp_path):
    store = TaskStore(tmp_path / "tasks")

    assert store.load("no-existe") is None


def test_save_then_load_round_trips(tmp_path):
    store = TaskStore(tmp_path / "tasks")
    task = Task(description="Implementar autenticación")
    task.status = TaskStatus.EXECUTING

    store.save(task)
    restored = store.load(task.task_id)

    assert restored is not None
    assert restored.task_id == task.task_id
    assert restored.description == task.description
    assert restored.status == TaskStatus.EXECUTING


def test_save_creates_the_base_directory(tmp_path):
    base_dir = tmp_path / "nested" / "tasks"
    store = TaskStore(base_dir)
    task = Task(description="x")

    store.save(task)

    assert base_dir.exists()


def test_list_ids_is_empty_when_directory_does_not_exist(tmp_path):
    store = TaskStore(tmp_path / "does_not_exist")

    assert store.list_ids() == []


def test_list_ids_returns_every_saved_task(tmp_path):
    store = TaskStore(tmp_path / "tasks")
    a = Task(description="a")
    b = Task(description="b")
    store.save(a)
    store.save(b)

    assert sorted(store.list_ids()) == sorted([a.task_id, b.task_id])


def test_save_overwrites_existing_task_file(tmp_path):
    store = TaskStore(tmp_path / "tasks")
    task = Task(description="x")
    store.save(task)

    task.status = TaskStatus.COMPLETED
    store.save(task)

    assert store.load(task.task_id).status == TaskStatus.COMPLETED
