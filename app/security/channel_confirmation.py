"""Enruta permisos al canal que originó el turno, sin compartir aprobaciones."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any


class ChannelConfirmationProvider:
    def __init__(self, default: Any) -> None:
        self._default = default
        self._providers: dict[str, Any] = {}
        self._channel: ContextVar[str] = ContextVar("jarvis_permission_channel", default="web")

    def register(self, channel: str, provider: Any) -> None:
        self._providers[channel] = provider

    @contextmanager
    def bind(self, channel: str):
        token = self._channel.set(channel)
        try:
            yield
        finally:
            self._channel.reset(token)

    def _provider(self) -> Any:
        return self._default if self._channel.get() == "web" else self._providers.get(self._channel.get())

    async def confirm(self, message: str) -> bool:
        provider = self._provider()
        return await provider.confirm(message) if provider is not None else False

    async def confirm_tool(self, **kwargs: Any) -> bool:
        provider = self._provider()
        if provider is None:
            return False
        return await provider.confirm_tool(**kwargs)

    def resolve(self, request_id: str, answer: bool) -> None:
        # Esta entrada es únicamente del navegador. No puede resolver IDs
        # pendientes de Telegram ni autorizar desde un canal desconocido.
        self._default.resolve(request_id, answer)
