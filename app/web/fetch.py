"""Fetch de contenido web con httpx + extracción de texto plano.

Degradación graciosa: si `httpx` no está instalado, `fetch_url()` devuelve
un `FetchResult` con `available=False`. Si el sitio bloquea o falla, devuelve
un error claro. Nunca levanta excepción al caller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("web.fetch")

# Intento de import; si falla, available=False.
try:
    import httpx  # type: ignore[import-untyped]

    _HAS_HTTPX = True
except ImportError:
    _HAS_HTTPX = False


# ---------------------------------------------------------------------------
# HTML → texto plano (parser mínimo, sin dependencias externas)
# ---------------------------------------------------------------------------

_TAG_IGNORE = frozenset({
    "script", "style", "noscript", "head", "nav", "header", "footer", "aside",
})

_TAG_BLOCK = frozenset({
    "p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6",
    "li", "tr", "blockquote", "pre", "section", "article",
})


class _HTMLTextExtractor(HTMLParser):
    """Extrae texto plano de HTML, ignorando scripts y estilos."""

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip_depth = 0
        self._main_depth = 0
        self._main_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"main", "article"}:
            self._main_depth += 1
        if tag in _TAG_IGNORE:
            self._skip_depth += 1
        elif tag in _TAG_BLOCK:
            self._parts.append("\n")
            if self._main_depth:
                self._main_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"main", "article"}:
            self._main_depth = max(0, self._main_depth - 1)
        if tag in _TAG_IGNORE:
            self._skip_depth = max(0, self._skip_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)
            if self._main_depth:
                self._main_parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._main_parts).strip() or "".join(self._parts)
        # Colapsar espacios múltiples por línea
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        # Eliminar líneas vacías consecutivas
        cleaned: list[str] = []
        for line in lines:
            if line or (cleaned and cleaned[-1]):
                cleaned.append(line)
        return "\n".join(cleaned).strip()


def _html_to_text(html: str) -> str:
    extractor = _HTMLTextExtractor()
    try:
        extractor.feed(html)
    except Exception:
        pass
    return extractor.get_text()


# ---------------------------------------------------------------------------
# Fetch principal
# ---------------------------------------------------------------------------

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

# Límite de caracteres para el contenido extraído
_MAX_CHARS = 15_000


@dataclass(frozen=True)
class FetchResult:
    """Resultado de un fetch web."""

    url: str
    title: str
    text: str
    available: bool = True
    error: str | None = None
    status_code: int | None = None


def fetch_url(
    url: str,
    timeout: float = 10.0,
    max_chars: int = _MAX_CHARS,
) -> FetchResult:
    """Fetch de una URL y extracción de texto plano del HTML.

    Args:
        url: URL a fetchear.
        timeout: Timeout en segundos.
        max_chars: Máximo de caracteres a devolver.

    Returns:
        FetchResult con el texto extraído o degradación.
    """
    if not _HAS_HTTPX:
        return FetchResult(
            url=url,
            title="",
            text="",
            available=False,
            error="httpx no disponible. Instalar con: pip install httpx",
        )

    if not url or not url.strip():
        return FetchResult(url=url, title="", text="", available=False, error="URL vacía.")

    # Validar scheme
    if not url.startswith(("http://", "https://")):
        return FetchResult(
            url=url, title="", text="",
            available=False, error=f"URL inválida (solo http/https): {url}",
        )

    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT},
            verify=True,
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()

        content_type = resp.headers.get("content-type", "")

        # Si no es HTML, devolver tal cual (limitado)
        if "text/html" not in content_type:
            text = resp.text[:max_chars]
            return FetchResult(
                url=url, title=url, text=text,
                status_code=resp.status_code,
            )

        html = resp.text

        # Extraer título
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
        title = title_match.group(1).strip() if title_match else url

        # Extraer texto plano
        text = _html_to_text(html)

        if len(text) > max_chars:
            text = text[:max_chars] + "\n\n[...contenido truncado...]"

        log.info("Fetch %s → %d chars", url, len(text))
        return FetchResult(
            url=url,
            title=title,
            text=text,
            status_code=resp.status_code,
        )

    except httpx.TimeoutException:
        log.warning("Timeout fetchando %s", url)
        return FetchResult(
            url=url, title="", text="",
            available=False, error=f"Timeout al fetchear {url} ({timeout}s)",
        )
    except httpx.HTTPStatusError as exc:
        log.warning("HTTP %d fetchando %s", exc.response.status_code, url)
        return FetchResult(
            url=url, title="", text="",
            available=False,
            error=f"HTTP {exc.response.status_code} al fetchear {url}",
            status_code=exc.response.status_code,
        )
    except Exception as exc:
        log.warning("Error fetchando %s: %s", url, exc)
        return FetchResult(
            url=url, title="", text="",
            available=False, error=f"Error al fetchear {url}: {exc}",
        )
