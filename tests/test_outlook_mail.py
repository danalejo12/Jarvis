from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from app.integrations.outlook import OutlookClient, OutlookError
from app.interfaces.tool import RiskLevel
from app.tools.outlook import OutlookMailTool


@pytest.fixture
def client():
    result = AsyncMock(spec=OutlookClient)
    result.request.return_value = {"id": "message", "isDraft": True}
    return result


async def test_outlook_search_uses_graph_and_plain_text_headers(client):
    tool = OutlookMailTool(client)
    result = await tool.execute(accion="buscar", consulta="Informe", limite=10)
    assert result.success
    args = client.request.call_args
    assert args.args == ("GET", "/me/messages")
    assert args.kwargs["query"]["$search"] == '"Informe"'
    assert tool.risk_for({"accion": "buscar"}) == RiskLevel.SAFE


async def test_outlook_draft_create_does_not_send(client):
    result = await OutlookMailTool(client).execute(accion="crear_borrador", para=["example@example.com"], asunto="Informe", cuerpo="Review")
    assert result.success
    client.request.assert_awaited_once()
    args = client.request.call_args
    assert args.args == ("POST", "/me/messages")
    assert args.kwargs["body"]["body"] == {"contentType": "Text", "content": "Review"}


@pytest.mark.parametrize("action", ["actualizar_borrador", "borrar_borrador", "enviar_borrador"])
async def test_outlook_refuses_draft_actions_on_received_mail(client, action):
    client.request.return_value = {"isDraft": False}
    result = await OutlookMailTool(client).execute(accion=action, id_correo="received", para=["example@example.com"], asunto="New", cuerpo="New")
    assert not result.success and "borrador" in result.error
    client.request.assert_awaited_once()
    assert client.request.call_args.args[0] == "GET"


@pytest.mark.parametrize("action,folder", [("papelera", "deleteditems"), ("restaurar", "inbox"), ("archivar", "archive")])
async def test_outlook_moves_mail_without_permanent_delete(client, action, folder):
    tool = OutlookMailTool(client)
    assert (await tool.execute(accion=action, id_correo="ABC/+=")).success
    client.request.assert_awaited_once_with("POST", "/me/messages/ABC%2F%2B%3D/move", body={"destinationId": folder})
    assert tool.risk_for({"accion": action}) == RiskLevel.HIGH


async def test_outlook_invalid_parameters_do_not_call_provider(client):
    tool = OutlookMailTool(client)
    for parameters in ({"accion": "unknown"}, {"accion": "leer"}, {"accion": "buscar", "limite": 101},
                       {"accion": "crear_borrador", "para": "string", "asunto": "X", "cuerpo": "X"}):
        assert not (await tool.execute(**parameters)).success
    client.request.assert_not_awaited()


async def test_outlook_unconfigured_never_starts_oauth(tmp_path, monkeypatch):
    client = OutlookClient(tmp_path, client_id="")
    monkeypatch.setattr(client, "_http", lambda *args, **kw: pytest.fail("No OAuth without client ID"))
    with pytest.raises(OutlookError, match="OUTLOOK_CLIENT_ID"):
        await client.begin_login()


async def test_outlook_device_code_is_not_exposed_and_pending_is_honest(tmp_path, monkeypatch):
    client = OutlookClient(tmp_path, client_id="11111111-1111-1111-1111-111111111111")
    responses = [{"device_code": "private-device-code", "user_code": "USER-CODE", "verification_uri": "https://microsoft.com/devicelogin", "expires_in": 900, "interval": 5},
                 {"error": "authorization_pending"}]
    monkeypatch.setattr(client, "_http", lambda *args, **kw: responses.pop(0))
    result = await client.begin_login()
    assert "private-device-code" not in str(result)
    assert result["codigo"] == "USER-CODE"
    assert (await client.finish_login())["estado"] == "pendiente"
    assert not client.token_path.exists()


async def test_outlook_refreshes_token_without_revealing_it(tmp_path, monkeypatch):
    client = OutlookClient(tmp_path, client_id="11111111-1111-1111-1111-111111111111")
    client.token_path.parent.mkdir(parents=True)
    client.token_path.write_text(json.dumps({"access_token": "expired", "refresh_token": "private-refresh", "expires_at": 0}))
    seen = []
    def http(url, method="GET", **kwargs):
        seen.append((url, method, kwargs))
        if "oauth2" in url:
            return {"access_token": "new-access", "expires_in": 3600}
        return {"mail": "example@example.com"}
    monkeypatch.setattr(client, "_http", http)
    output = await client.request("GET", "/me")
    assert output == {"mail": "example@example.com"}
    assert "private-refresh" not in str(output)
    assert seen[-1][2]["token"] == "new-access"
    assert json.loads(client.token_path.read_text())["refresh_token"] == "private-refresh"
