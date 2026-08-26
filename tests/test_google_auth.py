from __future__ import annotations

from typing import Any

import pytest

from app.integrations.google_auth import GoogleAuthError, GoogleServiceMixin, load_credentials


class _FakeCreds:
    def __init__(self, valid: bool = True, expired: bool = False, refresh_token: str | None = "rt") -> None:
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token
        self.refreshed = False

    def refresh(self, request: Any) -> None:
        self.refreshed = True
        self.valid = True

    def to_json(self) -> str:
        return '{"token": "cached"}'


def test_load_credentials_raises_when_nothing_exists(tmp_path):
    with pytest.raises(GoogleAuthError, match="credentials.json"):
        load_credentials(tmp_path / "credentials.json", tmp_path / "token.json")


def test_load_credentials_returns_cached_valid_token_without_reauthenticating(tmp_path, monkeypatch):
    token_path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")
    fake_creds = _FakeCreds(valid=True)

    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.from_authorized_user_file",
        lambda *a, **kw: fake_creds,
    )

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no debería intentar el flujo interactivo con un token ya válido")

    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", _boom)

    result = load_credentials(tmp_path / "credentials.json", token_path)

    assert result is fake_creds


def test_load_credentials_refreshes_expired_token_and_caches_it(tmp_path, monkeypatch):
    token_path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")
    fake_creds = _FakeCreds(valid=False, expired=True, refresh_token="rt")

    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.from_authorized_user_file",
        lambda *a, **kw: fake_creds,
    )

    result = load_credentials(tmp_path / "credentials.json", token_path)

    assert result is fake_creds
    assert fake_creds.refreshed is True
    assert token_path.read_text(encoding="utf-8") == '{"token": "cached"}'


def test_load_credentials_runs_interactive_flow_when_no_cached_token(tmp_path, monkeypatch):
    creds_path = tmp_path / "credentials.json"
    creds_path.write_text("{}", encoding="utf-8")
    token_path = tmp_path / "token.json"
    fake_creds = _FakeCreds(valid=True)

    class _FakeFlow:
        def run_local_server(self, port: int = 0) -> Any:
            return fake_creds

    monkeypatch.setattr(
        "google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file",
        lambda *a, **kw: _FakeFlow(),
    )

    result = load_credentials(creds_path, token_path)

    assert result is fake_creds
    assert token_path.read_text(encoding="utf-8") == '{"token": "cached"}'


class _RecordingTool(GoogleServiceMixin):
    _api_name = "gmail"
    _api_version = "v1"


def test_google_service_mixin_uses_the_injected_service_without_authenticating(tmp_path, monkeypatch):
    sentinel = object()

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no debería intentar autenticar con un service ya inyectado")

    monkeypatch.setattr("app.integrations.google_auth.build_service", _boom)
    tool = _RecordingTool(tmp_path / "c.json", tmp_path / "t.json", service=sentinel)

    assert tool._get_service() is sentinel


def test_google_service_mixin_builds_and_caches_the_service_lazily(tmp_path, monkeypatch):
    sentinel = object()
    calls: list[tuple[str, str]] = []

    def fake_build_service(name: str, version: str, credentials_path: Any, token_path: Any) -> Any:
        calls.append((name, version))
        return sentinel

    monkeypatch.setattr("app.integrations.google_auth.build_service", fake_build_service)
    tool = _RecordingTool(tmp_path / "c.json", tmp_path / "t.json")

    assert tool._get_service() is sentinel
    assert tool._get_service() is sentinel  # segunda llamada: cacheado, no reconstruye
    assert calls == [("gmail", "v1")]
