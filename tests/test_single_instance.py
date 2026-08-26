from __future__ import annotations

import time

from app.core.single_instance import SingleInstanceGuard


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_first_instance_acquires_the_port():
    guard = SingleInstanceGuard(48801)
    try:
        assert guard.acquire() is True
    finally:
        guard.release()


def test_second_instance_fails_to_acquire_while_first_is_running():
    first = SingleInstanceGuard(48802)
    second = SingleInstanceGuard(48802)
    try:
        assert first.acquire() is True
        assert second.acquire() is False
    finally:
        first.release()
        second.release()


def test_second_instance_can_notify_the_first_instance_and_trigger_its_callback():
    activated: list[bool] = []
    first = SingleInstanceGuard(48803, on_activation_requested=lambda: activated.append(True))
    second = SingleInstanceGuard(48803)
    try:
        assert first.acquire() is True
        assert second.acquire() is False

        assert second.notify_running_instance() is True

        assert _wait_until(lambda: activated == [True])
    finally:
        first.release()
        second.release()


def test_notify_running_instance_returns_false_when_nothing_is_listening():
    guard = SingleInstanceGuard(48804)  # nunca se llamó a acquire()

    assert guard.notify_running_instance() is False


def test_release_frees_the_port_for_a_subsequent_acquire():
    first = SingleInstanceGuard(48805)
    try:
        assert first.acquire() is True
        first.release()

        second = SingleInstanceGuard(48805)
        try:
            assert second.acquire() is True
        finally:
            second.release()
    finally:
        first.release()  # no-op si ya se liberó — no debe lanzar


def test_activation_callback_is_optional_and_notify_still_succeeds_without_one():
    first = SingleInstanceGuard(48806)  # sin on_activation_requested
    second = SingleInstanceGuard(48806)
    try:
        assert first.acquire() is True
        assert second.notify_running_instance() is True  # no debe lanzar aunque no haya callback
    finally:
        first.release()
        second.release()
