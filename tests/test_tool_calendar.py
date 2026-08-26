from __future__ import annotations

from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel
from app.tools.calendar import CreateEventTool, DeleteEventTool, ListEventsTool


class _FakeExecutable:
    def __init__(self, result: Any) -> None:
        self._result = result

    def execute(self) -> Any:
        return self._result


class _FakeEvents:
    def __init__(self, list_result: dict | None = None, insert_result: dict | None = None) -> None:
        self._list_result = list_result or {}
        self._insert_result = insert_result or {}
        self.list_calls: list[dict] = []
        self.insert_calls: list[dict] = []
        self.delete_calls: list[dict] = []

    def list(self, **kwargs: Any) -> _FakeExecutable:
        self.list_calls.append(kwargs)
        return _FakeExecutable(self._list_result)

    def insert(self, **kwargs: Any) -> _FakeExecutable:
        self.insert_calls.append(kwargs)
        return _FakeExecutable(self._insert_result)

    def delete(self, **kwargs: Any) -> _FakeExecutable:
        self.delete_calls.append(kwargs)
        return _FakeExecutable(None)


class _FakeCalendarService:
    def __init__(self, events: _FakeEvents) -> None:
        self._events = events

    def events(self) -> _FakeEvents:
        return self._events


async def test_list_events_reports_title_and_start_time():
    events = _FakeEvents(
        list_result={
            "items": [
                {"id": "e1", "summary": "Reunión", "start": {"dateTime": "2026-08-27T10:00:00-05:00"}},
                {"id": "e2", "summary": "Cumpleaños", "start": {"date": "2026-08-28"}},
            ]
        }
    )
    tool = ListEventsTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    result = await tool.execute()

    assert result.success is True
    assert "Reunión" in result.output and "2026-08-27T10:00:00-05:00" in result.output
    assert "Cumpleaños" in result.output and "2026-08-28" in result.output


async def test_list_events_reports_no_events():
    events = _FakeEvents(list_result={"items": []})
    tool = ListEventsTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    result = await tool.execute()

    assert result.success is True
    assert result.output == "Sin eventos."


async def test_list_events_passes_query_and_time_range_through():
    events = _FakeEvents(list_result={"items": []})
    tool = ListEventsTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    await tool.execute(consulta="dentista", desde="2026-08-01T00:00:00Z", hasta="2026-08-31T23:59:59Z")

    call = events.list_calls[0]
    assert call["q"] == "dentista"
    assert call["timeMin"] == "2026-08-01T00:00:00Z"
    assert call["timeMax"] == "2026-08-31T23:59:59Z"


async def test_create_event_sends_summary_and_time_range():
    events = _FakeEvents(insert_result={"id": "e-new", "summary": "Dentista", "htmlLink": "https://cal/e-new"})
    tool = CreateEventTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    result = await tool.execute(titulo="Dentista", inicio="2026-08-27T10:00:00", fin="2026-08-27T11:00:00")

    assert result.success is True
    assert "e-new" in result.output
    body = events.insert_calls[0]["body"]
    assert body["summary"] == "Dentista"
    assert body["start"]["dateTime"] == "2026-08-27T10:00:00"
    assert body["end"]["dateTime"] == "2026-08-27T11:00:00"


def test_create_event_risk_is_medium():
    tool = CreateEventTool(Path("c.json"), Path("t.json"))
    assert tool.risk_level == RiskLevel.MEDIUM


async def test_delete_event_requires_confirmar():
    events = _FakeEvents()
    tool = DeleteEventTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    result = await tool.execute(id_evento="e1", confirmar=False)

    assert result.success is False
    assert "confirmar=true" in result.error
    assert events.delete_calls == []


async def test_delete_event_removes_event_when_confirmed():
    events = _FakeEvents()
    tool = DeleteEventTool(Path("c.json"), Path("t.json"), service=_FakeCalendarService(events))

    result = await tool.execute(id_evento="e1", confirmar=True)

    assert result.success is True
    assert events.delete_calls == [{"calendarId": "primary", "eventId": "e1"}]


def test_delete_event_risk_is_high():
    tool = DeleteEventTool(Path("c.json"), Path("t.json"))
    assert tool.risk_level == RiskLevel.HIGH
