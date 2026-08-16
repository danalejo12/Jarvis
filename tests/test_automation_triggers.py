from __future__ import annotations

from datetime import datetime

import pytest

from app.automation.triggers import is_due, validate_trigger


def test_validate_trigger_accepts_daily():
    validate_trigger("daily@08:00")


def test_validate_trigger_accepts_every_minutes_and_hours():
    validate_trigger("every:30m")
    validate_trigger("every:2h")


def test_validate_trigger_accepts_once_with_iso_date():
    validate_trigger("once:2026-08-20T10:00")


def test_validate_trigger_rejects_unknown_format():
    with pytest.raises(ValueError):
        validate_trigger("cuando quieras")


def test_validate_trigger_rejects_once_with_bad_date():
    with pytest.raises(ValueError):
        validate_trigger("once:no-es-una-fecha")


def test_validate_trigger_rejects_daily_with_bad_time():
    with pytest.raises(ValueError):
        validate_trigger("daily@25:00")


class TestDailyTrigger:
    def test_not_due_before_scheduled_time(self):
        now = datetime(2026, 8, 15, 7, 59)
        assert is_due("daily@08:00", last_run=None, now=now) is False

    def test_due_at_or_after_scheduled_time_if_never_run(self):
        now = datetime(2026, 8, 15, 8, 0)
        assert is_due("daily@08:00", last_run=None, now=now) is True

    def test_not_due_again_same_day_after_running(self):
        last_run = datetime(2026, 8, 15, 8, 1)
        now = datetime(2026, 8, 15, 20, 0)
        assert is_due("daily@08:00", last_run=last_run, now=now) is False

    def test_due_again_next_day(self):
        last_run = datetime(2026, 8, 15, 8, 1)
        now = datetime(2026, 8, 16, 8, 0)
        assert is_due("daily@08:00", last_run=last_run, now=now) is True


class TestEveryTrigger:
    def test_due_immediately_if_never_run(self):
        assert is_due("every:30m", last_run=None, now=datetime(2026, 8, 15, 12, 0)) is True

    def test_not_due_before_interval_elapses(self):
        last_run = datetime(2026, 8, 15, 12, 0)
        now = datetime(2026, 8, 15, 12, 20)
        assert is_due("every:30m", last_run=last_run, now=now) is False

    def test_due_after_interval_elapses(self):
        last_run = datetime(2026, 8, 15, 12, 0)
        now = datetime(2026, 8, 15, 12, 30)
        assert is_due("every:30m", last_run=last_run, now=now) is True

    def test_hours_unit(self):
        last_run = datetime(2026, 8, 15, 10, 0)
        assert is_due("every:2h", last_run=last_run, now=datetime(2026, 8, 15, 11, 59)) is False
        assert is_due("every:2h", last_run=last_run, now=datetime(2026, 8, 15, 12, 0)) is True


class TestOnceTrigger:
    def test_not_due_before_target(self):
        now = datetime(2026, 8, 15, 9, 59)
        assert is_due("once:2026-08-15T10:00", last_run=None, now=now) is False

    def test_due_at_target(self):
        now = datetime(2026, 8, 15, 10, 0)
        assert is_due("once:2026-08-15T10:00", last_run=None, now=now) is True

    def test_never_due_again_once_it_ran(self):
        last_run = datetime(2026, 8, 15, 10, 0)
        now = datetime(2026, 8, 20, 10, 0)
        assert is_due("once:2026-08-15T10:00", last_run=last_run, now=now) is False


def test_is_due_raises_for_unknown_trigger():
    with pytest.raises(ValueError):
        is_due("cuando quieras", last_run=None, now=datetime.now())
