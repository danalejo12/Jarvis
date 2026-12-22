from app.tools.gmail import SearchEmailTool, ReadEmailTool, SendEmailTool
from app.tools.gmail_manage import MANAGE_SCOPES


def test_gmail_permissions_do_not_request_calendar():
    assert MANAGE_SCOPES
    assert all('/auth/gmail.' in scope for scope in MANAGE_SCOPES)


def test_gmail_clients_request_explicit_gmail_permissions():
    for cls in (SearchEmailTool, ReadEmailTool, SendEmailTool):
        assert cls._required_scopes
        assert all('/auth/gmail.' in scope for scope in cls._required_scopes)
