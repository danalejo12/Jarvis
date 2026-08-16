from __future__ import annotations

from datetime import datetime, timedelta

from app.ai.routing.health import HealthStatus, ProviderHealthTracker


def _clock(now: list[datetime]):
    return lambda: now[0]


def test_unknown_before_any_result():
    tracker = ProviderHealthTracker()
    assert tracker.status("google") == HealthStatus.UNKNOWN


def test_available_after_success():
    tracker = ProviderHealthTracker()
    tracker.record_success("google")
    assert tracker.status("google") == HealthStatus.AVAILABLE
    assert tracker.is_blocked("google") is False


def test_rate_limited_after_recording_rate_limit():
    tracker = ProviderHealthTracker()
    tracker.record_rate_limited("google")
    assert tracker.status("google") == HealthStatus.RATE_LIMITED
    assert tracker.is_blocked("google") is True


def test_unavailable_after_recording_unavailable():
    tracker = ProviderHealthTracker()
    tracker.record_unavailable("google")
    assert tracker.status("google") == HealthStatus.UNAVAILABLE
    assert tracker.is_blocked("google") is True


def test_rate_limit_cooldown_expires_and_becomes_degraded():
    now = [datetime(2026, 1, 1, 12, 0, 0)]
    tracker = ProviderHealthTracker(clock=_clock(now))

    tracker.record_rate_limited("google")
    assert tracker.status("google") == HealthStatus.RATE_LIMITED

    now[0] += timedelta(seconds=61)  # pasa el cooldown de 60s

    assert tracker.status("google") == HealthStatus.DEGRADED
    assert tracker.is_blocked("google") is False


def test_success_resets_failures():
    tracker = ProviderHealthTracker()
    tracker.record_unavailable("google")
    tracker.record_success("google")

    assert tracker.status("google") == HealthStatus.AVAILABLE


def test_tracks_providers_independently():
    tracker = ProviderHealthTracker()
    tracker.record_rate_limited("google")
    tracker.record_success("groq")

    assert tracker.status("google") == HealthStatus.RATE_LIMITED
    assert tracker.status("groq") == HealthStatus.AVAILABLE


def test_snapshot_returns_all_recorded_providers():
    tracker = ProviderHealthTracker()
    tracker.record_success("google")
    tracker.record_rate_limited("groq")

    snapshot = tracker.snapshot()

    assert snapshot == {"google": HealthStatus.AVAILABLE, "groq": HealthStatus.RATE_LIMITED}
