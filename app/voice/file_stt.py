"""STT para archivos: la carga del modelo no bloquea el arranque del bot."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any


class LazyFileSTT:
    def __init__(self, factory: Callable[[], Any]) -> None:
        self._factory = factory
        self._provider: Any | None = None
        self._lock = asyncio.Lock()

    async def transcribe_file(self, path: str) -> str:
        async with self._lock:
            if self._provider is None:
                self._provider = await asyncio.to_thread(self._factory)
            # Un único modelo local; notas concurrentes no lo ejecutan a la vez.
            return await self._provider.transcribe_file(path)
