"""Cobertura de ramas residuales de app/voice/* — micrófono, teclado y TTS
siempre falsos (nunca hardware real)."""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.voice import continuous_listener as cl_module
from app.voice import push_to_talk as ptt_module
from app.voice.continuous_listener import ContinuousListener
from app.voice.push_to_talk import PushToTalkRecorder
from app.voice.tts import edge_provider as edge_module
from app.voice.tts import sapi_provider as sapi_module
from app.voice.tts.edge_provider import EdgeTTSProvider
from app.voice.tts.sapi_provider import SapiTTSProvider
from app.voice.wake_word import extract_command

LOUD = np.array([[0.5]], dtype=np.float32)
SILENT = np.array([[0.0]], dtype=np.float32)


class _Stream:
    """InputStream falso: entrega `chunks` al callback al entrar."""

    def __init__(self, chunks: list[np.ndarray], **kwargs: Any) -> None:
        self._chunks = chunks
        self._cb = kwargs["callback"]

    def __enter__(self) -> "_Stream":
        for c in self._chunks:
            self._cb(c, len(c), None, None)
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False


class _StopSecuencia:
    """stop_event falso con una secuencia fija de respuestas de `is_set()` —
    modela otro hilo (la UI) activándolo y volviéndolo a limpiar."""

    def __init__(self, valores: list[bool]) -> None:
        self._valores = list(valores)

    def is_set(self) -> bool:
        return self._valores.pop(0)


def _clock(times: list[float]):
    it = iter(times)
    return lambda: next(it)


# ======================================================================= continuous_listener
def test_query_devices_falla_y_silencio_total(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**kw: Any) -> Any:
        raise RuntimeError("sin dispositivo")

    monkeypatch.setattr(cl_module.sd, "query_devices", _boom)
    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _Stream([SILENT, SILENT], **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _clock([0.0, 0.1]))
    monkeypatch.setattr(cl_module, "_POLL_INTERVAL", 0.0)
    levels: list[float] = []
    # Silencio sin voz previa: no se graba nada; el loop espera una vuelta,
    # sale cuando el stop se activa y (limpiado otra vez por la UI) se
    # informa como "sin voz detectada" en vez de "detenida por el usuario".
    stop = _StopSecuencia([False, True, False])
    audio = ContinuousListener().record_utterance(stop, on_level=levels.append)  # type: ignore[arg-type]
    assert stop._valores == []
    assert audio.size == 0
    assert levels == [0.0, 0.0]


def test_silencio_corto_no_corta_y_callbacks_tras_done_se_ignoran(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cl_module.sd, "query_devices", lambda **kw: {"name": "fake"})
    # LOUD, SILENT (inicia silencio), SILENT (0.1s < 0.5s: sigue), SILENT (corta), LOUD (ya done: ignorado)
    chunks = [LOUD, SILENT, SILENT, SILENT, LOUD]
    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _Stream(chunks, **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _clock([0.0, 0.1, 0.2, 0.7]))
    listener = ContinuousListener(silence_threshold=0.02, silence_duration=0.5)
    audio = listener.record_utterance(threading.Event())
    np.testing.assert_allclose(audio, [0.5, 0.0, 0.0, 0.0])


def test_stop_a_mitad_de_frase_conserva_lo_capturado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cl_module.sd, "query_devices", lambda **kw: {"name": "fake"})
    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _Stream([LOUD, LOUD], **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _clock([0.0, 0.1]))
    stop = threading.Event()
    stop.set()
    audio = ContinuousListener().record_utterance(stop)
    np.testing.assert_allclose(audio, [0.5, 0.5])


# ======================================================================= push_to_talk
class _OtraTecla:
    pass


def _listener_factory(target: Any) -> type:
    class _Listener:
        def __init__(self, on_press: Any = None, on_release: Any = None) -> None:
            self._on_press = on_press
            self._on_release = on_release
            self.respuestas: list[Any] = []

        def __enter__(self) -> "_Listener":
            cb = self._on_press or self._on_release
            self.respuestas.append(cb(_OtraTecla()))  # otra tecla: se ignora
            self.respuestas.append(cb(target))
            assert self.respuestas == [None, False]
            return self

        def __exit__(self, *exc: Any) -> bool:
            return False

        def join(self) -> None:
            pass

    return _Listener


def test_push_to_talk_ignora_otras_teclas_y_device_fallido(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PushToTalkRecorder(hotkey="f9")
    assert rec.hotkey_label == "f9"
    monkeypatch.setattr(ptt_module.keyboard, "Listener", _listener_factory(rec._hotkey))

    def _boom(**kw: Any) -> Any:
        raise RuntimeError("sin mic")

    monkeypatch.setattr(ptt_module.sd, "query_devices", _boom)
    monkeypatch.setattr(ptt_module.sd, "InputStream", lambda **kw: _Stream([LOUD], **kw))
    audio = rec.record()
    np.testing.assert_allclose(audio, [0.5])


# ======================================================================= wake_word
def test_wake_word_match_difuso() -> None:
    assert extract_command("yarbis, abre el navegador", "jarvis") == "abre el navegador"
    assert extract_command("nada que ver", "jarvis") is None


# ======================================================================= edge tts
class _Winmm:
    def __init__(self, falla: bool = False) -> None:
        self.cmds: list[str] = []
        self._falla = falla

    def mciSendStringW(self, cmd: str, *a: Any) -> int:
        if self._falla:
            raise OSError("mci")
        self.cmds.append(cmd)
        return 0


async def test_edge_stop_con_alias_activo(monkeypatch: pytest.MonkeyPatch) -> None:
    winmm = _Winmm()
    monkeypatch.setattr(edge_module.ctypes, "windll", type("W", (), {"winmm": winmm})())
    p = EdgeTTSProvider()
    monkeypatch.setattr(EdgeTTSProvider, "_active_aliases", {"jarvis_abc"})
    await p.stop()
    assert winmm.cmds == ["stop jarvis_abc", "close jarvis_abc"]
    assert p._stop_event.is_set()
    assert EdgeTTSProvider._active_aliases == set()

    monkeypatch.setattr(EdgeTTSProvider, "_active_aliases", {"jarvis_def"})

    monkeypatch.setattr(edge_module.ctypes, "windll", type("W", (), {"winmm": _Winmm(falla=True)})())
    await p.stop()  # el error de MCI no se propaga


async def test_edge_synthesize_ignora_chunks_desconocidos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class _Comm:
        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        async def stream(self):
            yield {"type": "SentenceBoundary", "offset": 0, "duration": 1}
            yield {"type": "audio", "data": b"mp3"}

    monkeypatch.setattr(edge_module.edge_tts, "Communicate", _Comm)
    ruta = tmp_path / "a.mp3"
    boundaries = await EdgeTTSProvider()._synthesize("hola", ruta)
    assert boundaries == []
    assert ruta.read_bytes() == b"mp3"


def test_edge_play_sin_espera_final_si_ya_paso_el_tiempo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    winmm = _Winmm()
    monkeypatch.setattr(edge_module.ctypes, "windll", type("W", (), {"winmm": winmm})())
    # start=0; delay de la palabra = 0 - 100 < 0; remaining = 0+0+0+0.4 - 100 < 0.
    monkeypatch.setattr(edge_module.time, "monotonic", _clock([0.0, 100.0, 100.0]))
    sleeps: list[float] = []
    monkeypatch.setattr(edge_module.time, "sleep", sleeps.append)
    palabras: list[str] = []
    EdgeTTSProvider._play(tmp_path / "a.mp3", [(0.0, 0.0, "hola")], palabras.append)
    assert palabras == ["hola"]
    assert sleeps == []
    assert winmm.cmds[-1].startswith("close ")


# ======================================================================= sapi
class _Engine:
    def __init__(self, provider_ref: dict[str, Any]) -> None:
        self._ref = provider_ref
        self.props: dict[str, Any] = {}
        self.listeners: dict[str, Any] = {}
        self.stop_calls = 0

    def getProperty(self, name: str) -> Any:
        return []  # sin voces -> voice_id None

    def setProperty(self, name: str, value: Any) -> None:
        self.props[name] = value

    def connect(self, topic: str, cb: Any) -> None:
        self.listeners[topic] = cb

    def say(self, text: str) -> None:
        self.text = text

    def runAndWait(self) -> None:
        cb = self.listeners["started-word"]
        cb("w", 0, 4)
        # El usuario pide detener a mitad de la frase.
        asyncio.run(self._ref["provider"].stop())
        cb("w", 5, 5)

    def stop(self) -> None:
        self.stop_calls += 1


def test_sapi_stop_a_mitad_suprime_palabras(monkeypatch: pytest.MonkeyPatch) -> None:
    ref: dict[str, Any] = {}
    engines: list[_Engine] = []

    def _init() -> _Engine:
        e = _Engine(ref)
        engines.append(e)
        return e

    monkeypatch.setattr(sapi_module.pyttsx3, "init", _init)
    p = SapiTTSProvider(language="xx", rate=180)
    ref["provider"] = p
    assert p._voice_id is None
    palabras: list[str] = []
    p._speak_sync("hola mundo", palabras.append)
    motor = engines[-1]
    assert palabras == ["hola"]
    assert motor.props == {"rate": 180}  # sin voz: solo rate
    assert motor.stop_calls == 2  # stop() a mitad + stop final
    assert p._current_engine is None


async def test_sapi_stop_tolera_error_del_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sapi_module.pyttsx3, "init", lambda: _Engine({}))
    p = SapiTTSProvider()

    class _Roto:
        def stop(self) -> None:
            raise RuntimeError("driver")

    p._current_engine = _Roto()  # type: ignore[assignment]
    await p.stop()
    assert p._stop_event.is_set()


def test_edge_stop_cuts_the_audio_opened_by_play_and_stops_the_word_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Bug real: `_play` guardaba el alias en una variable local y `stop()`
    # nunca lo encontraba. Ahora stop() (desde otro hilo) corta ese audio y
    # el loop de palabras deja de emitir.
    import asyncio

    winmm = _Winmm()
    monkeypatch.setattr(edge_module.ctypes, "windll", type("W", (), {"winmm": winmm})())
    monkeypatch.setattr(EdgeTTSProvider, "_active_aliases", set())
    provider = EdgeTTSProvider()
    palabras: list[str] = []

    def _on_word(palabra: str) -> None:
        palabras.append(palabra)
        asyncio.run(provider.stop())  # el usuario aprieta "parar" tras la primera palabra

    monkeypatch.setattr(edge_module.time, "sleep", lambda s: None)
    EdgeTTSProvider._play(tmp_path / "a.mp3", [(0.0, 0.1, "hola"), (0.2, 0.1, "mundo")], _on_word)

    alias = winmm.cmds[0].split("alias ")[1]
    assert palabras == ["hola"]
    assert f"stop {alias}" in winmm.cmds
    assert EdgeTTSProvider._active_aliases == set()
