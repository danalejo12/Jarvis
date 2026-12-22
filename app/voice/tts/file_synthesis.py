"""File-only speech for Telegram and the browser; local mode never uses a network."""
from __future__ import annotations

import asyncio
import io
import os
import tempfile
from pathlib import Path


async def synthesize_mp3(
    text: str, voice: str = "es-MX-JorgeNeural", *, provider: str | None = None,
    language: str = "es", rate: str = "+0%",
) -> bytes:
    text = text.strip()
    if not text:
        return b""
    if len(text) > 12000:
        raise ValueError("El texto de voz supera el límite de 12000 caracteres.")
    selected = provider or os.getenv("TTS_PROVIDER", "edge")
    if selected == "local":
        # SAPI itself has a bounded wait; cancelling this await does not leave
        # a worker speaking forever. COM objects never leave their own thread.
        return await asyncio.wait_for(asyncio.to_thread(_synthesize_local, text, language), timeout=40)
    if selected != "edge":
        raise ValueError(f"Proveedor TTS desconocido: {selected}")
    import edge_tts

    chunks = []
    async with asyncio.timeout(40):
        async for chunk in edge_tts.Communicate(text, voice, rate=rate).stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
    result = b"".join(chunks)
    if not result:
        raise RuntimeError("El sintetizador de voz no produjo audio.")
    return result


def _synthesize_local(text: str, language: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="jarvis_voice_") as directory:
        path = Path(directory) / "speech.wav"
        _sapi_to_wav(text, path, language)
        return _wav_to_mp3(path)


def _sapi_to_wav(text: str, path: Path, language: str) -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    speaker = stream = None
    opened = False
    try:
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        voices = list(speaker.GetVoices())
        voice = next((item for item in voices if _matches_language(item.GetAttribute("Language"), language)), None)
        if voice is None:
            raise RuntimeError(f"No hay una voz local de Windows instalada para el idioma {language}.")
        speaker.Voice = voice
        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        stream.Open(str(path), 3, False)  # SSFMCreateForWrite
        opened = True
        speaker.AudioOutputStream = stream  # never sends speech to the speakers
        speaker.Speak(text, 1 | 16)  # asynchronous, plain text (not XML)
        if not speaker.WaitUntilDone(30000):
            speaker.Speak("", 2)  # purge pending speech before closing the file
            raise TimeoutError("La síntesis local de voz superó los 30 segundos.")
    finally:
        try:
            if opened:
                stream.Close()
        finally:
            speaker = stream = None
            pythoncom.CoUninitialize()


def _matches_language(locales: str, language: str) -> bool:
    # SAPI exposes Windows LANGIDs in hexadecimal (e.g. C0A = Spanish Spain).
    primary = {"es": 0x0A, "en": 0x09, "pt": 0x16, "fr": 0x0C, "de": 0x07, "it": 0x10}.get(language.split("-")[0].lower())
    if primary is None:
        return False
    return any(int(value, 16) & 0x3FF == primary for value in locales.split(";") if value)


def _wav_to_mp3(path: Path) -> bytes:
    import av

    data = io.BytesIO()
    with av.open(str(path), mode="r") as source, av.open(data, mode="w", format="mp3") as output:
        stream = output.add_stream("libmp3lame", rate=24000)
        stream.layout = "mono"
        stream.bit_rate = 64000
        resampler = av.AudioResampler(format="s16p", layout="mono", rate=24000)
        for frame in source.decode(audio=0):
            for converted in resampler.resample(frame):
                for packet in stream.encode(converted):
                    output.mux(packet)
        for converted in resampler.resample(None):
            for packet in stream.encode(converted):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    result = data.getvalue()
    if len(result) < 100:
        raise RuntimeError("La síntesis local de voz no produjo audio válido.")
    return result
