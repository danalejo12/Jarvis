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


class TestRunOnFirstCheck:
    """`run_on_first_check=False`: una automatización que nunca corrió
    espera su PRÓXIMA ocurrencia en vez de ponerse al día apenas se
    detecta — pensado para no disparar un `every:` recién creado de
    inmediato, ni "recuperar" automatizaciones perdidas mientras JARVIS
    estaba cerrado."""

    def test_daily_does_not_catch_up_on_first_check_when_disabled(self):
        now = datetime(2026, 8, 15, 20, 0)  # ya pasó la hora, nunca corrió
        assert is_due("daily@08:00", last_run=None, now=now, run_on_first_check=False) is False

    def test_daily_still_respects_the_time_gate_when_disabled(self):
        now = datetime(2026, 8, 15, 7, 0)  # todavía no llega la hora
        assert is_due("daily@08:00", last_run=None, now=now, run_on_first_check=False) is False

    def test_daily_runs_normally_on_subsequent_days_even_when_disabled(self):
        # Una vez que ya corrió una vez, run_on_first_check ya no aplica —
        # el "primer chequeo" ya pasó.
        last_run = datetime(2026, 8, 15, 8, 1)
        now = datetime(2026, 8, 16, 8, 0)
        assert is_due("daily@08:00", last_run=last_run, now=now, run_on_first_check=False) is True

    def test_every_does_not_fire_immediately_on_creation_when_disabled(self):
        assert (
            is_due("every:30m", last_run=None, now=datetime(2026, 8, 15, 12, 0), run_on_first_check=False)
            is False
        )

    def test_every_runs_normally_once_the_interval_elapses_even_when_disabled(self):
        last_run = datetime(2026, 8, 15, 12, 0)
        now = datetime(2026, 8, 15, 12, 30)
        assert is_due("every:30m", last_run=last_run, now=now, run_on_first_check=False) is True

    def test_once_is_not_affected_by_the_flag(self):
        # "once" no tiene una "próxima ocurrencia" a la que esperar —
        # esperar significaría no correr nunca, así que ignora el flag.
        now = datetime(2026, 8, 15, 10, 0)
        assert is_due("once:2026-08-15T10:00", last_run=None, now=now, run_on_first_check=False) is True

    def test_default_is_true_preserving_previous_behavior(self):
        # Sin pasar el parámetro explícitamente, el comportamiento histórico
        # (ponerse al día en el primer chequeo) no cambia.
        assert is_due("every:30m", last_run=None, now=datetime(2026, 8, 15, 12, 0)) is True
