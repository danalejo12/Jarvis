"""Cobertura de `app.interfaces.telegram` con un `telegram.ext` falso.

Nunca se importa python-telegram-bot real ni se contacta la red: el módulo
`telegram.ext` se reemplaza en `sys.modules`, y los archivos temporales de
voz/foto se crean en `tmp_path`."""
from __future__ import annotations

import functools
import sys
import tempfile
import types
from pathlib import Path

import pytest

from app.interfaces import telegram as tg_module
from app.interfaces.telegram import TelegramInterface


# --- Fake telegram.ext --------------------------------------------------


class _Filter:
    def __init__(self, name: str) -> None:
        self.name = name

    def __or__(self, other):
        return _Filter(f"({self.name}|{other.name})")

    def __and__(self, other):
        return _Filter(f"({self.name}&{other.name})")

    def __invert__(self):
        return _Filter(f"~{self.name}")


class _CommandHandler:
    def __init__(self, command, callback) -> None:
        self.command = command
        self.callback = callback


class _MessageHandler:
    def __init__(self, filters, callback) -> None:
        self.filters = filters
        self.callback = callback


class _CallbackQueryHandler:
    def __init__(self, callback, pattern=None) -> None:
        self.callback = callback
        self.pattern = pattern


class _FakeApp:
    def __init__(self, token) -> None:
        self.token = token
        self.handlers: list = []
        self.polling_kwargs = None

    def add_handler(self, handler) -> None:
        self.handlers.append(handler)

    def run_polling(self, **kwargs) -> None:
        self.polling_kwargs = kwargs


class _FakeBuilder:
    built: list[_FakeApp] = []

    def __init__(self) -> None:
        self._token = None
        self._concurrent_updates = False

    def token(self, token):
        self._token = token
        return self

    def build(self):
        app = _FakeApp(self._token)
        app.concurrent_updates = self._concurrent_updates
        _FakeBuilder.built.append(app)
        return app

    def concurrent_updates(self, value):
        self._concurrent_updates = value
        return self


def _fake_ext_module() -> types.ModuleType:
    mod = types.ModuleType("telegram.ext")
    mod.ApplicationBuilder = _FakeBuilder
    mod.CommandHandler = _CommandHandler
    mod.MessageHandler = _MessageHandler
    mod.CallbackQueryHandler = _CallbackQueryHandler
    mod.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
    mod.filters = types.SimpleNamespace(
        VOICE=_Filter("VOICE"),
        AUDIO=_Filter("AUDIO"),
        PHOTO=_Filter("PHOTO"),
        Document=types.SimpleNamespace(ALL=_Filter("DOCUMENT")),
        TEXT=_Filter("TEXT"),
        COMMAND=_Filter("COMMAND"),
    )
    return mod


@pytest.fixture
def fake_ext(monkeypatch, tmp_path):
    mod = _fake_ext_module()
    pkg = types.ModuleType("telegram")
    pkg.ext = mod
    monkeypatch.setitem(sys.modules, "telegram", pkg)
    monkeypatch.setitem(sys.modules, "telegram.ext", mod)
    _FakeBuilder.built = []
    # Temporales dentro de tmp_path, nunca en el %TEMP% real.
    monkeypatch.setattr(
        tg_module.tempfile,
        "NamedTemporaryFile",
        functools.partial(tempfile.NamedTemporaryFile, dir=str(tmp_path)),
    )
    return mod


# --- Fakes de update/context --------------------------------------------


class _Chat:
    def __init__(self) -> None:
        self.actions: list[str] = []

    async def send_action(self, action):
        self.actions.append(action)


class _Msg:
    def __init__(self, text=None, caption=None, voice=None, photo=None) -> None:
        self.text = text
        self.caption = caption
        self.voice = voice
        self.photo = photo
        self.chat = _Chat()
        self.replies: list[tuple[str, dict]] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


def _update(user_id=1, **msg_kwargs):
    user = None if user_id is None else types.SimpleNamespace(id=user_id, first_name="Ana")
    return types.SimpleNamespace(effective_user=user, message=_Msg(**msg_kwargs))


class _TgFile:
    def __init__(self, payload: bytes, fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.downloaded_to: str | None = None

    async def download_to_drive(self, path):
        if self.fail:
            raise RuntimeError("descarga rota")
        self.downloaded_to = path
        Path(path).write_bytes(self.payload)


class _Bot:
    def __init__(self, tg_file: _TgFile) -> None:
        self.tg_file = tg_file
        self.requested: list[str] = []

    async def get_file(self, file_id):
        self.requested.append(file_id)
        return self.tg_file


def _context(payload=b"data", fail=False):
    return types.SimpleNamespace(bot=_Bot(_TgFile(payload, fail)))


class _Controller:
    def __init__(self, reply="respuesta", exc: Exception | None = None, provider=None) -> None:
        self.reply = reply
        self.exc = exc
        self.sent: list[str] = []
        self.images: list[tuple[str, bytes]] = []
        self.new_chats = 0
        self.core = types.SimpleNamespace(provider=provider)

    async def send_message(self, text):
        self.sent.append(text)
        if self.exc:
            raise self.exc
        return self.reply

    async def send_image_message(self, text, image):
        self.images.append((text, image))
        if self.exc:
            raise self.exc
        return self.reply

    def new_chat(self):
        self.new_chats += 1


class _STT:
    def __init__(self, text="hola jarvis", exc=None) -> None:
        self.text = text
        self.exc = exc
        self.paths: list[str] = []

    async def transcribe_file(self, path):
        self.paths.append(path)
        assert Path(path).exists()
        if self.exc:
            raise self.exc
        return self.text


class _Provider:
    def __init__(self, content="veo un gato", exc=None) -> None:
        self.content = content
        self.exc = exc
        self.calls: list = []

    async def generate(self, messages):
        self.calls.append(messages)
        if self.exc:
            raise self.exc
        return types.SimpleNamespace(content=self.content)


def _handlers(iface: TelegramInterface) -> dict:
    # Los flujos de handler que no prueban autorización usan el único usuario
    # de las actualizaciones falsas; producción nunca abre esta lista.
    if not iface._allowed_users:
        iface._allowed_users = {1}
    app = _FakeApp("t")
    iface._register_handlers(app)
    out = {}
    for h in app.handlers:
        if isinstance(h, _CommandHandler):
            out[h.command] = h.callback
        else:
            out[h.filters.name] = h.callback
    return out


# --- run / registro ----------------------------------------------------


def test_run_builds_app_registers_handlers_and_polls(fake_ext):
    iface = TelegramInterface("TOKEN123", _Controller())
    iface.run()

    assert len(_FakeBuilder.built) == 1
    app = _FakeBuilder.built[0]
    assert app.token == "TOKEN123"
    assert app.concurrent_updates is True  # El botón debe atenderse durante una tarea.
    assert app.polling_kwargs == {"drop_pending_updates": True}
    names = [getattr(h, "command", None) or h.filters.name for h in app.handlers]
    assert names == [
        "start", "new", "nuevo", "ayuda", "estado", "cancelar", "voz", "tarea",
        "(VOICE|AUDIO)", "PHOTO", "DOCUMENT", "(TEXT&~COMMAND)",
    ]


def test_run_logs_and_returns_when_library_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "telegram.ext", None)
    errors = []
    monkeypatch.setattr(tg_module.log, "error", lambda msg, *a: errors.append(msg))
    TelegramInterface("T", _Controller()).run()
    assert errors and "python-telegram-bot" in errors[0]


def test_init_converts_allowed_users_to_set():
    assert TelegramInterface("T", None, allowed_users=[1, 2, 2])._allowed_users == {1, 2}
    assert TelegramInterface("T", None)._allowed_users == set()


async def test_identification_mode_registers_only_safe_id_handlers(fake_ext):
    iface = TelegramInterface("T", None, identify_only=True)
    handlers = _handlers(iface)
    assert set(handlers) == {"start", "(TEXT&~COMMAND)"}

    update = _update(user_id=1234, text="id")
    await handlers["(TEXT&~COMMAND)"](update, None)
    assert "1234" in update.message.replies[0][0]


# --- _is_allowed -------------------------------------------------------


def test_is_allowed_everyone_when_no_whitelist():
    assert TelegramInterface("T", None)._is_allowed(_update(user_id=999)) is False


def test_is_allowed_rejects_missing_user_and_unknown_ids():
    iface = TelegramInterface("T", None, allowed_users=[7])
    assert iface._is_allowed(_update(user_id=None)) is False
    assert iface._is_allowed(_update(user_id=8)) is False
    assert iface._is_allowed(_update(user_id=7)) is True


# --- comandos ----------------------------------------------------------


async def test_cmd_start_greets_allowed_user(fake_ext):
    h = _handlers(TelegramInterface("T", _Controller()))
    upd = _update()
    await h["start"](upd, None)
    assert "Soy JARVIS" in upd.message.replies[0][0]


async def test_commands_ignore_unauthorized_users(fake_ext):
    ctrl = _Controller()
    h = _handlers(TelegramInterface("T", ctrl, stt=_STT(), allowed_users=[1]))
    for key in ("start", "new", "(TEXT&~COMMAND)", "(VOICE|AUDIO)", "PHOTO"):
        upd = _update(user_id=2, text="hola")
        await h[key](upd, _context())
        assert upd.message.replies == []
    assert ctrl.new_chats == 0 and ctrl.sent == []


async def test_cmd_new_resets_conversation(fake_ext):
    ctrl = _Controller()
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update()
    await h["new"](upd, None)
    assert ctrl.new_chats == 1
    assert upd.message.replies[0][0] == "Nueva conversación iniciada."


# --- texto -------------------------------------------------------------


async def test_handle_text_forwards_to_controller_and_replies(fake_ext):
    ctrl = _Controller(reply="42")
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update(text="cuánto es 6*7")
    await h["(TEXT&~COMMAND)"](upd, None)
    assert ctrl.sent == ["cuánto es 6*7"]
    assert upd.message.chat.actions == ["typing"]
    assert upd.message.replies == [("42", {})]


async def test_handle_text_ignores_empty_text(fake_ext):
    ctrl = _Controller()
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update(text="")
    await h["(TEXT&~COMMAND)"](upd, None)
    assert ctrl.sent == [] and upd.message.replies == []


async def test_handle_text_reports_controller_error(fake_ext):
    ctrl = _Controller(exc=RuntimeError("boom"))
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update(text="hola")
    await h["(TEXT&~COMMAND)"](upd, None)
    assert upd.message.replies == [("Error: boom", {})]


# --- voz ---------------------------------------------------------------

VOICE = "(VOICE|AUDIO)"


async def test_handle_voice_without_stt_explains(fake_ext):
    h = _handlers(TelegramInterface("T", _Controller()))
    upd = _update(voice=types.SimpleNamespace(file_id="v1"))
    await h[VOICE](upd, _context())
    assert "reconocimiento de voz" in upd.message.replies[0][0]


async def test_handle_voice_transcribes_then_replies_and_removes_temp(fake_ext, tmp_path):
    ctrl = _Controller(reply="listo")
    stt = _STT(text="prendé la luz")
    h = _handlers(TelegramInterface("T", ctrl, stt=stt))
    upd = _update(voice=types.SimpleNamespace(file_id="v1"))
    ctx = _context(b"OGG")
    await h[VOICE](upd, ctx)

    assert ctx.bot.requested == ["v1"]
    assert stt.paths[0].endswith(".ogg")
    assert Path(stt.paths[0]).parent == tmp_path
    assert not Path(stt.paths[0]).exists()  # temporal borrado
    assert ctrl.sent == ["prendé la luz"]
    assert upd.message.replies == [
        ("Transcripción: prendé la luz", {}),
        ("listo", {}),
    ]
    assert upd.message.chat.actions == ["record_voice", "typing"]


async def test_handle_voice_reports_transcription_error(fake_ext):
    ctrl = _Controller()
    h = _handlers(TelegramInterface("T", ctrl, stt=_STT(exc=RuntimeError("stt caído"))))
    upd = _update(voice=types.SimpleNamespace(file_id="v1"))
    await h[VOICE](upd, _context())
    assert upd.message.replies == [("Error transcribiendo: stt caído", {})]
    assert ctrl.sent == []


async def test_handle_voice_rejects_blank_transcription(fake_ext):
    ctrl = _Controller()
    h = _handlers(TelegramInterface("T", ctrl, stt=_STT(text="   ")))
    upd = _update(voice=types.SimpleNamespace(file_id="v1"))
    await h[VOICE](upd, _context())
    assert upd.message.replies == [("No pude entender el audio. Intentá de nuevo.", {})]
    assert ctrl.sent == []


async def test_handle_voice_reports_controller_error(fake_ext):
    ctrl = _Controller(exc=ValueError("mal"))
    h = _handlers(TelegramInterface("T", ctrl, stt=_STT(text="hola")))
    upd = _update(voice=types.SimpleNamespace(file_id="v1"))
    await h[VOICE](upd, _context())
    assert upd.message.replies[-1] == ("Error: mal", {})


# --- foto --------------------------------------------------------------


async def test_handle_photo_uses_controller_secure_tool_flow(fake_ext):
    provider = _Provider(content="un gato")
    ctrl = _Controller(provider=provider)
    h = _handlers(TelegramInterface("T", ctrl))
    small = types.SimpleNamespace(file_id="small")
    big = types.SimpleNamespace(file_id="big")
    upd = _update(photo=[small, big], caption="qué es esto")
    ctx = _context(b"\x89PNG")
    await h["PHOTO"](upd, ctx)

    assert ctx.bot.requested == ["big"]
    assert provider.calls == []
    assert ctrl.images == [("qué es esto", b"\x89PNG")]
    assert upd.message.replies == [("respuesta", {})]


async def test_handle_photo_uses_default_caption(fake_ext):
    provider = _Provider()
    ctrl = _Controller(provider=provider)
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update(photo=[types.SimpleNamespace(file_id="p")], caption=None)
    await h["PHOTO"](upd, _context())
    assert provider.calls == []
    assert ctrl.images[0][0] == "Analizá esta imagen"


async def test_handle_photo_reports_download_error(fake_ext):
    provider = _Provider()
    h = _handlers(TelegramInterface("T", _Controller(provider=provider)))
    upd = _update(photo=[types.SimpleNamespace(file_id="p")])
    await h["PHOTO"](upd, _context(fail=True))
    assert "No pude descargar" in upd.message.replies[0][0]
    assert provider.calls == []


async def test_handle_photo_reports_provider_error(fake_ext):
    ctrl = _Controller(exc=RuntimeError("sin visión"))
    h = _handlers(TelegramInterface("T", ctrl))
    upd = _update(photo=[types.SimpleNamespace(file_id="p")])
    await h["PHOTO"](upd, _context())
    assert "No pude analizar" in upd.message.replies[0][0]


# --- _reply_long -------------------------------------------------------


async def test_reply_long_short_text_single_message():
    upd = _update()
    await TelegramInterface("T", None)._reply_long(upd, "corto")
    assert upd.message.replies == [("corto", {})]


async def test_reply_long_splits_on_newlines():
    upd = _update()
    text = "a" * 3000 + "\n" + "b" * 3000
    await TelegramInterface("T", None)._reply_long(upd, text)
    assert [r[0] for r in upd.message.replies] == ["a" * 3000, "b" * 3000]


async def test_reply_long_hard_cuts_without_newlines():
    upd = _update()
    await TelegramInterface("T", None)._reply_long(upd, "x" * 9000)
    chunks = [r[0] for r in upd.message.replies]
    assert [len(c) for c in chunks] == [4096, 4096, 808]
    assert "".join(chunks) == "x" * 9000


async def test_reply_long_drops_trailing_newlines():
    upd = _update()
    await TelegramInterface("T", None)._reply_long(upd, "a" * 4000 + "\n" * 200)
    # Corta en el último "\n" antes de 4096; el resto (solo "\n") se descarta
    # y el loop termina sin mandar un chunk vacío.
    assert [r[0] for r in upd.message.replies] == ["a" * 4000 + "\n" * 95]
