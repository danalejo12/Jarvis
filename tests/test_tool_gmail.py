from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel
from app.tools.gmail import ReadEmailTool, SearchEmailTool, SendEmailTool


class _FakeExecutable:
    def __init__(self, result: Any) -> None:
        self._result = result

    def execute(self) -> Any:
        return self._result


class _FakeMessages:
    def __init__(self, list_result: dict, get_results: dict[str, dict], send_result: dict | None = None) -> None:
        self._list_result = list_result
        self._get_results = get_results
        self._send_result = send_result
        self.get_calls: list[dict] = []
        self.send_calls: list[dict] = []

    def list(self, **kwargs: Any) -> _FakeExecutable:
        return _FakeExecutable(self._list_result)

    def get(self, **kwargs: Any) -> _FakeExecutable:
        self.get_calls.append(kwargs)
        return _FakeExecutable(self._get_results[kwargs["id"]])

    def send(self, **kwargs: Any) -> _FakeExecutable:
        self.send_calls.append(kwargs)
        return _FakeExecutable(self._send_result or {"id": "sent-1"})


class _FakeUsers:
    def __init__(self, messages: _FakeMessages) -> None:
        self._messages = messages

    def messages(self) -> _FakeMessages:
        return self._messages


class _FakeGmailService:
    def __init__(self, messages: _FakeMessages) -> None:
        self._users = _FakeUsers(messages)

    def users(self) -> _FakeUsers:
        return self._users


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


async def test_search_email_returns_snippets_for_each_result():
    messages = _FakeMessages(
        list_result={"messages": [{"id": "m1"}, {"id": "m2"}]},
        get_results={
            "m1": {
                "payload": {"headers": [{"name": "From", "value": "a@x.com"}, {"name": "Subject", "value": "Hola"}]},
                "snippet": "primer correo",
            },
            "m2": {
                "payload": {"headers": [{"name": "From", "value": "b@x.com"}, {"name": "Subject", "value": "Chau"}]},
                "snippet": "segundo correo",
            },
        },
    )
    tool = SearchEmailTool(Path("c.json"), Path("t.json"), service=_FakeGmailService(messages))

    result = await tool.execute(consulta="from:a@x.com")

    assert result.success is True
    assert "a@x.com" in result.output and "Hola" in result.output and "primer correo" in result.output
    assert "b@x.com" in result.output and "segundo correo" in result.output


async def test_search_email_reports_no_results():
    messages = _FakeMessages(list_result={"messages": []}, get_results={})
    tool = SearchEmailTool(Path("c.json"), Path("t.json"), service=_FakeGmailService(messages))

    result = await tool.execute(consulta="asunto:nada")

    assert result.success is True
    assert result.output == "Sin resultados."


async def test_read_email_returns_full_body():
    messages = _FakeMessages(
        list_result={},
        get_results={
            "m1": {
                "payload": {
                    "headers": [
                        {"name": "From", "value": "a@x.com"},
                        {"name": "Subject", "value": "Hola"},
                    ],
                    "mimeType": "text/plain",
                    "body": {"data": _b64("Cuerpo completo del mensaje.")},
                }
            }
        },
    )
    tool = ReadEmailTool(Path("c.json"), Path("t.json"), service=_FakeGmailService(messages))

    result = await tool.execute(id_correo="m1")

    assert result.success is True
    assert "Cuerpo completo del mensaje." in result.output
    assert "a@x.com" in result.output


async def test_read_email_blocks_content_that_looks_like_a_secret():
    messages = _FakeMessages(
        list_result={},
        get_results={
            "m1": {
                "payload": {
                    "headers": [],
                    "mimeType": "text/plain",
                    "body": {"data": _b64("Tu clave de acceso AWS es AKIA1234567890ABCDEF, guardala bien.")},
                }
            }
        },
    )
    tool = ReadEmailTool(Path("c.json"), Path("t.json"), service=_FakeGmailService(messages))

    result = await tool.execute(id_correo="m1")

    assert result.success is False
    assert "sensible" in result.error.lower()


async def test_send_email_encodes_and_sends_message():
    messages = _FakeMessages(list_result={}, get_results={}, send_result={"id": "sent-42"})
    tool = SendEmailTool(Path("c.json"), Path("t.json"), service=_FakeGmailService(messages))

    result = await tool.execute(para="destino@x.com", asunto="Asunto de prueba", cuerpo="Cuerpo de prueba")

    assert result.success is True
    assert "sent-42" in result.output
    assert len(messages.send_calls) == 1
    raw = messages.send_calls[0]["body"]["raw"]
    decoded = base64.urlsafe_b64decode(raw).decode("utf-8")
    assert "Cuerpo de prueba" in decoded
    assert "Asunto de prueba" in decoded


def test_send_email_risk_is_high():
    tool = SendEmailTool(Path("c.json"), Path("t.json"))
    assert tool.risk_level == RiskLevel.HIGH


def test_send_email_confirmation_details_include_recipient_and_subject():
    tool = SendEmailTool(Path("c.json"), Path("t.json"))
    details = tool.confirmation_details({"para": "x@y.com", "asunto": "Importante"})
    assert "x@y.com" in details
    assert "Importante" in details
    assert "ENVIAR" in details
