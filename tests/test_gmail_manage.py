from __future__ import annotations

import base64
from email import policy as email_policy
from email.parser import BytesParser
from unittest.mock import MagicMock

import pytest

from app.integrations.google_auth import GoogleAuthError, load_credentials
from app.interfaces.tool import RiskLevel
from app.security.file_policy import FileAccessPolicy
from app.tools.gmail_manage import GmailDraftTool, GmailMailboxTool, MANAGE_SCOPES


@pytest.fixture
def gmail(tmp_path):
    service = MagicMock()
    drafts = service.users.return_value.drafts.return_value
    messages = service.users.return_value.messages.return_value
    for method in ("create", "update", "send"):
        getattr(drafts, method).return_value.execute.return_value = {"id": "d1", "message": {"id": "m1"}}
    for method in ("trash", "untrash", "modify"):
        getattr(messages, method).return_value.execute.return_value = {"id": "m1"}
    tool = GmailDraftTool(tmp_path / "client.json", tmp_path / "token.json", service,
                          policy=FileAccessPolicy((tmp_path,)))
    return service, drafts, messages, tool


async def test_draft_create_and_update_use_real_mime_with_attachments(tmp_path, gmail):
    service, drafts, messages, tool = gmail
    file = tmp_path / "report.txt"
    file.write_text("Report contents", encoding="utf-8")
    for action in ("crear", "actualizar"):
        result = await tool.execute(accion=action, id_borrador="d1", para="example@example.com",
                                    asunto="Informe", cuerpo="Adjunto el reporte", adjuntos=[str(file)])
        assert result.success
        method = drafts.create if action == "crear" else drafts.update
        body = method.call_args.kwargs["body"]
        mime = BytesParser(policy=email_policy.default).parsebytes(base64.urlsafe_b64decode(body["message"]["raw"]))
        assert mime["To"] == "example@example.com"
        assert mime["Subject"] == "Informe"
        assert next(mime.iter_attachments()).get_payload(decode=True) == file.read_bytes()
    drafts.send.assert_not_called()


async def test_draft_read_does_not_send(gmail):
    _, drafts, _, tool = gmail
    drafts.get.return_value.execute.return_value = {"id": "d1", "message": {"payload": {
        "mimeType": "text/plain", "headers": [{"name": "To", "value": "example@example.com"}],
        "body": {"data": base64.urlsafe_b64encode(b"Review first").decode()}}}}
    result = await tool.execute(accion="leer", id_borrador="d1")
    assert result.success and result.output["cuerpo"] == "Review first"
    drafts.send.assert_not_called()
    assert tool.risk_for({"accion": "leer"}) == RiskLevel.SAFE
    assert tool.risk_for({"accion": "enviar"}) == RiskLevel.HIGH


async def test_draft_delete_and_send_have_distinct_api_calls(gmail):
    _, drafts, _, tool = gmail
    assert (await tool.execute(accion="borrar", id_borrador="d1")).success
    drafts.delete.assert_called_once_with(userId="me", id="d1")
    assert (await tool.execute(accion="enviar", id_borrador="d1")).success
    drafts.send.assert_called_once_with(userId="me", body={"id": "d1"})


@pytest.mark.parametrize("parameters", [
    {"accion": "unknown"}, {"accion": "leer"}, {"accion": "crear"},
    {"accion": "crear", "para": "a@example.com\nBcc: b@example.com", "asunto": "Hi", "cuerpo": "Body"},
    {"accion": "listar", "limite": 101}])
async def test_invalid_drafts_never_contact_api(gmail, parameters):
    service, _, _, tool = gmail
    assert not (await tool.execute(**parameters)).success
    service.users.assert_not_called()


@pytest.mark.parametrize("action,method,body", [
    ("archivar", "modify", {"addLabelIds": [], "removeLabelIds": ["INBOX"]}),
    ("leido", "modify", {"addLabelIds": [], "removeLabelIds": ["UNREAD"]}),
    ("no_leido", "modify", {"addLabelIds": ["UNREAD"], "removeLabelIds": []}),
    ("papelera", "trash", None), ("restaurar", "untrash", None)])
async def test_mailbox_operations_are_reversible(tmp_path, gmail, action, method, body):
    service, _, messages, _ = gmail
    result = await GmailMailboxTool(tmp_path / "client.json", tmp_path / "token.json", service).execute(accion=action, id_correo="m1")
    assert result.success
    expected = {"userId": "me", "id": "m1"}
    if body is not None:
        expected["body"] = body
    getattr(messages, method).assert_called_once_with(**expected)
    messages.delete.assert_not_called()


def test_old_google_token_cannot_claim_ungranted_scopes(tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    old_token = '{"scopes": ["https://www.googleapis.com/auth/gmail.readonly"]}'
    token.write_text(old_token)
    from google_auth_oauthlib.flow import InstalledAppFlow
    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", lambda *args, **kw: pytest.fail("No implicit consent"))
    with pytest.raises(GoogleAuthError, match="autorizar_gmail"):
        load_credentials(tmp_path / "client.json", token, scopes=list(MANAGE_SCOPES))
    assert token.read_text() == old_token
