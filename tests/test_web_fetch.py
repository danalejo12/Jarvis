"""Tests para app/web/fetch.py — fetch de contenido web.

Todos los tests usan mocks para no hacer llamadas reales a la red.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.web.fetch import FetchResult, _html_to_text, fetch_url


class TestHtmlToText:
    """Tests para el extractor HTML→texto."""

    def test_simple_paragraph(self):
        html = "<p>Hola mundo</p>"
        assert "Hola mundo" in _html_to_text(html)

    def test_strips_scripts(self):
        html = "<p>Visible</p><script>alert('x')</script><p>Also visible</p>"
        text = _html_to_text(html)
        assert "Visible" in text
        assert "alert" not in text

    def test_strips_styles(self):
        html = "<p>Content</p><style>.red{color:red}</style>"
        text = _html_to_text(html)
        assert "Content" in text
        assert "color:red" not in text

    def test_heading(self):
        html = "<h1>Title</h1><p>Body</p>"
        text = _html_to_text(html)
        assert "Title" in text
        assert "Body" in text

    def test_nested_tags(self):
        html = "<div><p>Hello <b>world</b></p></div>"
        text = _html_to_text(html)
        assert "Hello" in text
        assert "world" in text

    def test_empty_html(self):
        assert _html_to_text("") == ""

    def test_head_void_tags_do_not_hide_body(self):
        html = '<html><head><meta charset="utf-8"><link rel="stylesheet" href="a.css"><title>T</title></head><body><h1>Datos públicos</h1><p>Contenido útil</p></body></html>'
        assert "Contenido útil" in _html_to_text(html)
        assert "Datos públicos" in _html_to_text(html)

    def test_main_content_is_preferred_over_navigation(self):
        html = '<nav>Menu</nav><div>Advertisement</div><main><h1>Article</h1><p>Real information</p></main><footer>Links</footer>'
        text = _html_to_text(html)
        assert "Real information" in text
        assert "Menu" not in text and "Advertisement" not in text and "Links" not in text

    def test_plain_text_passthrough(self):
        assert _html_to_text("just text") == "just text"


class TestFetchUrl:
    """Tests para fetch_url() con mocks."""

    def test_empty_url(self):
        result = fetch_url("")
        assert not result.available
        assert "vacía" in result.error

    def test_invalid_scheme(self):
        result = fetch_url("ftp://example.com")
        assert not result.available
        assert "inválida" in result.error

    def test_fetch_html_success(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "text/html; charset=utf-8"}
        mock_response.text = "<html><head><title>Test Page</title></head><body><p>Hello</p></body></html>"

        with patch("app.web.fetch._HAS_HTTPX", True), \
             patch("app.web.fetch.httpx.Client") as MockClient:
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__enter__ = MagicMock(return_value=mock_client)
            mock_client.__exit__ = MagicMock(return_value=False)
            MockClient.return_value = mock_client

            result = fetch_url("https://example.com")

        assert result.available
        assert result.title == "Test Page"
        assert "Hello" in result.text
        assert result.status_code == 200

    def test_fetch_non_html(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "application/json"}
        mock_response.text = '{"key": "value"}'

        with patch("app.web.fetch._HAS_HTTPX", True), \
             patch("app.web.fetch.httpx.Client") as MockClient:
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__enter__ = MagicMock(return_value=mock_client)
            mock_client.__exit__ = MagicMock(return_value=False)
            MockClient.return_value = mock_client

            result = fetch_url("https://api.example.com/data.json")

        assert result.available
        assert '{"key": "value"}' in result.text

    def test_fetch_timeout(self):
        import httpx

        with patch("app.web.fetch._HAS_HTTPX", True), \
             patch("app.web.fetch.httpx.Client") as MockClient:
            mock_client = MagicMock()
            mock_client.get.side_effect = httpx.TimeoutException("timeout")
            mock_client.__enter__ = MagicMock(return_value=mock_client)
            mock_client.__exit__ = MagicMock(return_value=False)
            MockClient.return_value = mock_client

            result = fetch_url("https://slow.example.com")

        assert not result.available
        assert "Timeout" in result.error

    def test_fetch_http_error(self):
        import httpx

        mock_response = MagicMock()
        mock_response.status_code = 404

        with patch("app.web.fetch._HAS_HTTPX", True), \
             patch("app.web.fetch.httpx.Client") as MockClient:
            mock_client = MagicMock()
            exc = httpx.HTTPStatusError("Not Found", request=MagicMock(), response=mock_response)
            mock_client.get.side_effect = exc
            mock_client.__enter__ = MagicMock(return_value=mock_client)
            mock_client.__exit__ = MagicMock(return_value=False)
            MockClient.return_value = mock_client

            result = fetch_url("https://example.com/missing")

        assert not result.available
        assert "404" in result.error

    def test_fetch_without_httpx(self):
        with patch("app.web.fetch._HAS_HTTPX", False):
            result = fetch_url("https://example.com")
        assert not result.available
        assert "httpx no disponible" in result.error

    def test_fetch_truncates_long_content(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"content-type": "text/html"}
        mock_response.text = "<p>" + "x" * 20000 + "</p>"

        with patch("app.web.fetch._HAS_HTTPX", True), \
             patch("app.web.fetch.httpx.Client") as MockClient:
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client.__enter__ = MagicMock(return_value=mock_client)
            mock_client.__exit__ = MagicMock(return_value=False)
            MockClient.return_value = mock_client

            result = fetch_url("https://example.com/long", max_chars=1000)

        assert result.available
        assert len(result.text) <= 1100  # some tolerance for headers
        assert "truncado" in result.text
