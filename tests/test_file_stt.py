from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from app.voice.file_stt import LazyFileSTT


async def test_stt_is_lazy_and_reuses_model():
    provider = Mock(transcribe_file=AsyncMock(return_value="hola"))
    factory = Mock(return_value=provider)
    stt = LazyFileSTT(factory)
    factory.assert_not_called()
    assert await stt.transcribe_file("audio.ogg") == "hola"
    assert await stt.transcribe_file("otro.ogg") == "hola"
    factory.assert_called_once()


async def test_stt_initialization_does_not_block_updates():
    import threading

    released = threading.Event()
    provider = Mock(transcribe_file=AsyncMock(return_value="hola"))

    def factory():
        released.wait(timeout=2)
        return provider

    stt = LazyFileSTT(factory)
    pending = asyncio.create_task(stt.transcribe_file("audio.ogg"))
    try:
        await asyncio.sleep(0.01)
        assert not pending.done()
    finally:
        released.set()
        assert await pending == "hola"


async def test_stt_can_retry_failed_initialization():
    provider = Mock(transcribe_file=AsyncMock(return_value="hola"))
    factory = Mock(side_effect=[RuntimeError("offline"), provider])
    stt = LazyFileSTT(factory)
    with pytest.raises(RuntimeError, match="offline"):
        await stt.transcribe_file("audio.ogg")
    assert await stt.transcribe_file("audio.ogg") == "hola"
